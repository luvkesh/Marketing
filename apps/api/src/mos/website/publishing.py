"""Publishing site changes, with verification and rollback (backlog 6.1.4).

A person with ``actions.execute`` asks to publish an approved change; the SiteChange
workflow sends it. Each attempt checks again, under a row lock, that no protected zone
covers the page (``mos.website.zones``: refused before the gateway), and before the first
send runs the change's checks again (stage ``pre_publish``: a claim may have expired since
it was approved), confirms that the links to the site's own pages answer, and that a new
page's address is still free. It goes out only as ``website.content_update`` or
``website.publish_new_page`` through the Action Gateway, asked as the person who asked to
publish it with their permissions as they are then, so a pause or a policy rule stops it and
a rule that needs an approval holds it. The connector worker sends it with a single-use
execution token, and staging and publishing happen inside that one execution.

It is ``published`` only once verified: the CMS's read returns the page as live with these
fields and its public address serves them. An update names the version it was drafted
against, so the CMS refuses it if someone edited the page since. Every attempt is its own
gateway request (``site-change:<id>:<n>``); after an attempt whose outcome is unknown, the
next one asks the CMS first (``find_made``), because a new page sent twice is two pages.

The CMS took a change but verification failed: the change is ``failed`` and a rollback is
queued at once. A person may also roll back a published change while the page still reads
as it was published. A rollback is a change of its own kind: it writes back the page as the
change found it (fields it added are emptied), or takes a new page off the site (kept in the
CMS as a draft), through the same gateway, and once published marks the change
``rolled_back``. A rollback is not rolled back: draft the page again.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import Account, Connector, PageRead, PublicPage, SiteConnector
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.gateway import Requester
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.tenancy.models import Brand
from mos.website import (
    changes,
    checks,
    indexing,
    links,
    page_numbers,
    sites,
    structured_data,
    zones,
)
from mos.website.models import IN_FLIGHT, MAX_PUBLISH_ATTEMPTS, Site, SiteChange

DEPARTMENT: Final = "website_seo"
CHANNEL: Final = "website"
ACTIONS: Final = {
    "new": "website.publish_new_page",
    "update": "website.content_update",
    "rollback": "website.content_update",
}
# Waits when the CMS or our limiter says so, and between unknown outcomes.
RATE_LIMIT_FLOOR: Final = 30.0
# Links to the site's own pages fetched before the first send, at most.
MAX_LINKS: Final = 20


@dataclass(frozen=True)
class Requested:
    change: SiteChange
    created: bool


@dataclass(frozen=True)
class SiteAttempt:
    status: str
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


def attempt_key(row: SiteChange, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"site-change:{row.id}:{attempt}"


def _live(fields: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in fields.items() if v}


async def _event(
    session: AsyncSession, ctx: OrgContext, row: SiteChange, event: str, **data: object
) -> None:
    body = {
        "site_id": str(row.site_id),
        "kind": row.kind,
        "path": row.path,
        "status": row.status,
        "reason": row.reason,
        "attempts": row.attempts,
        **data,
    }
    await audit.record(session, ctx, event, "site_change", row.id, body)
    await outbox.emit(session, ctx, event, "site_change", row.id, body, brand_id=row.brand_id)


async def _replayed(
    session: AsyncSession, key: str, change_id: UUID, *, rollback: bool
) -> SiteChange | None:
    existing = await session.scalar(select(SiteChange).where(SiteChange.idempotency_key == key))
    if existing is None:
        return None
    named = existing.rollback_of_id if rollback else existing.id
    if named != change_id or (existing.kind == "rollback") != rollback:
        raise ProblemError(409, "idempotency_conflict", "this key was used for another request")
    return existing


async def _queue(session: AsyncSession, row: SiteChange) -> None:
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "change_in_progress", "another change to this page is on its way to the site"
        ) from None


async def request_publish(
    session: AsyncSession, ctx: OrgContext, site: Site, change_id: UUID, idempotency_key: str
) -> Requested:
    """Queue an approved change; the SiteChange workflow sends it. The same key for the same
    change returns it again."""
    user = changes.person(ctx)
    existing = await _replayed(session, idempotency_key, change_id, rollback=False)
    if existing is not None:
        return Requested(existing, created=False)
    row = await changes.locked(session, site.brand_id, change_id)
    if row.site_id != site.id:
        raise not_found("site change")
    if row.status != "approved":
        raise ProblemError(
            409, "not_approved", f"only an approved change is published; this one is {row.status}"
        )
    await changes.cms(session, site)
    zones.refuse_if_protected(await sites.zones_of(session, site), row.page_kind, row.path)
    row.status = "queued"
    row.idempotency_key = idempotency_key
    row.requested_by = user
    row.requested_at = datetime.now(UTC)
    await _queue(session, row)
    await _event(session, ctx, row, "website.change.queued")
    return Requested(row, created=True)


def routine(row: SiteChange) -> bool:
    """``website.publish_new_page``'s routine rule (AUTONOMY_POLICY.md §3, backlog 6.9.3): a
    new blog post whose newest checks passed. The checks of a trend page include the site's
    daily quota of trend pages (``trend_quota@1``), so a page over the quota is not
    routine; they run again before the first send."""
    return (
        row.kind == "new"
        and row.page_kind == "post"
        and row.qa is not None
        and row.qa.get("outcome") == "passed"
    )


async def request_live(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    change_id: UUID,
    *,
    agent_ref: str,
    starter: UUID,
    idempotency_key: str,
) -> Requested:
    """Queues a trend page in review whose checks passed to go live under the brand's
    autonomy setting (backlog 6.9.3), without a person's approval of the change: the gateway
    is asked as ``agent_ref``, so at L4 a routine page goes out, at L2 and L3 it waits for a
    person's approval in the approvals queue, and a pause or a policy rule stops it.
    ``starter`` (the person who started the trend page) is kept as ``requested_by``: a
    rollback and the follow-ups after publishing are asked as that person."""
    existing = await _replayed(session, idempotency_key, change_id, rollback=False)
    if existing is not None:
        return Requested(existing, created=False)
    row = await changes.locked(session, site.brand_id, change_id)
    if row.site_id != site.id:
        raise not_found("site change")
    if row.status != "in_review":
        raise ProblemError(409, "not_in_review", f"the change is {row.status}")
    if not routine(row):
        raise ProblemError(409, "not_routine", "only a new blog post whose checks passed")
    await changes.cms(session, site)
    zones.refuse_if_protected(await sites.zones_of(session, site), row.page_kind, row.path)
    now = datetime.now(UTC)
    row.status = "queued"
    row.decided_at = now
    row.decision_note = "Sent under the brand's autonomy setting; the gateway decides."
    row.idempotency_key = idempotency_key
    row.requested_by = starter
    row.requested_by_agent = agent_ref
    row.requested_at = now
    await _queue(session, row)
    await _event(session, ctx, row, "website.change.queued", agent=agent_ref)
    return Requested(row, created=True)


async def _rollback_row(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    original: SiteChange,
    requester: UUID,
    key: str,
    credentials: CredentialAccess | None = None,
) -> SiteChange:
    """A rollback of ``original``, queued: the page as it is now is its ``before``."""
    if original.kind == "rollback":
        raise ProblemError(
            409, "not_rollbackable", "a rollback is not rolled back; draft the page again"
        )
    if original.published_ref is None:
        raise ProblemError(409, "not_published", "the CMS never took this change")
    account, _ = await changes.cms(session, site)
    zones.refuse_if_protected(
        await sites.zones_of(session, site), original.page_kind, original.path
    )
    page = await _read(session, ctx, account, original.published_ref, credentials)
    if page is None:
        raise ProblemError(404, "page_not_found", "the CMS no longer has the page")
    if page.status != "live" or _live(dict(page.fields)) != _live(original.fields):
        raise ProblemError(
            409,
            "page_changed",
            "the page no longer reads as this change left it; draft the page again instead",
        )
    if original.kind == "new":
        fields: dict[str, str] = {}
    else:
        assert original.before is not None  # noqa: S101 (kind_has_its_page)
        was = {str(k): str(v) for k, v in dict(original.before["fields"]).items()}
        fields = {k: was.get(k, "") for k in sorted(set(was) | set(original.fields))}
    now = datetime.now(UTC)
    row = SiteChange(
        id=uuid7(),
        organization_id=original.organization_id,
        brand_id=original.brand_id,
        site_id=original.site_id,
        kind="rollback",
        page_kind=original.page_kind,
        page_ref=page.ref,
        path=original.path,
        slug=None,
        fields=fields,
        claim_ids=[],
        before={
            "fields": dict(page.fields),
            "version": page.version,
            "url": page.url,
            "read_at": now.isoformat(),
        },
        before_version=page.version,
        before_hash=changes.fields_hash(dict(page.fields)),
        status="queued",
        created_by=requester,
        requested_by=requester,
        requested_at=now,
        idempotency_key=key,
        rollback_of_id=original.id,
        attempts=0,
        data_realm=original.data_realm,
    )
    session.add(row)
    await _queue(session, row)
    await _event(session, ctx, row, "website.change.queued", rollback_of=str(original.id))
    return row


async def request_rollback(
    session: AsyncSession, ctx: OrgContext, site: Site, change_id: UUID, idempotency_key: str
) -> Requested:
    """Queue the rollback of a published change while the page still reads as it was
    published. The same key for the same change returns the rollback again."""
    user = changes.person(ctx)
    existing = await _replayed(session, idempotency_key, change_id, rollback=True)
    if existing is not None:
        return Requested(existing, created=False)
    original = await changes.locked(session, site.brand_id, change_id)
    if original.site_id != site.id:
        raise not_found("site change")
    if original.kind != "rollback" and original.status != "published":
        raise ProblemError(
            409,
            "not_published",
            f"only a published change is rolled back; this one is {original.status}",
        )
    row = await _rollback_row(session, ctx, site, original, user, idempotency_key)
    return Requested(row, created=True)


async def rollback_of(session: AsyncSession, row: SiteChange) -> SiteChange | None:
    """The newest rollback of a change, if one was asked for."""
    return await session.scalar(
        select(SiteChange)
        .where(SiteChange.rollback_of_id == row.id)
        .order_by(SiteChange.created_at.desc(), SiteChange.id.desc())
        .limit(1)
    )


# --- sending (the SiteChange workflow) -------------------------------------------------------


async def _read(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    ref: str,
    credentials: CredentialAccess | None,
) -> PageRead | None:
    async def reading(connector: Connector, acct: Account) -> PageRead | None:
        return await cast("SiteConnector", connector).read_page(acct, ref)

    return await integrations.read(session, ctx, account, reading, credentials=credentials)


async def _fetch(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    path: str,
    credentials: CredentialAccess | None,
) -> PublicPage:
    async def fetching(connector: Connector, acct: Account) -> PublicPage:
        return await cast("SiteConnector", connector).fetch_public(acct, path)

    return await integrations.read(session, ctx, account, fetching, credentials=credentials)


def _final(row: SiteChange) -> SiteAttempt:
    return SiteAttempt(row.status, final=True)


async def _set(
    session: AsyncSession,
    ctx: OrgContext,
    row: SiteChange,
    status: str,
    reason: str | None,
    **data: object,
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await _event(session, ctx, row, f"website.change.{status}", **data)


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    """ready (with the approval, if one was needed), waiting, or the approval's status."""
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


async def structured_data_for(
    session: AsyncSession, site: Site, row: SiteChange, account: IntegrationAccount
) -> str | None:
    """A new page's JSON-LD (6.10.4), built from the page and the brand and checked, where
    the CMS serves it; ``StructuredDataError`` blocks the page. The same change always
    gives the same block: it is dated when a person asked to publish it."""
    website = integrations.connector_for(account.platform).profile.website
    if row.kind != "new" or website is None or not website.structured_data:
        return None
    brand = await session.get(Brand, row.brand_id)
    assert brand is not None  # noqa: S101 (composite FK)
    assert row.requested_at is not None  # noqa: S101 (queued)
    site_url = site.base_url.rstrip("/") + "/"
    facts = structured_data.PageFacts(
        kind=row.page_kind,
        url=site.base_url.rstrip("/") + row.path,
        title=row.fields.get("title", ""),
        description=row.fields.get("meta_description") or row.fields.get("excerpt", ""),
        published_at=row.requested_at,
        site_url=site_url,
        brand_name=brand.name,
    )
    blocks = structured_data.build(facts)
    structured_data.validate(blocks, site_url)
    return structured_data.serialize(blocks)


def _payload(
    row: SiteChange, original: SiteChange | None, llms_txt: bool, structured: str | None
) -> dict[str, Any]:
    if row.kind == "new":
        payload: dict[str, Any] = {
            "change_id": str(row.id),
            "kind": row.page_kind,
            "slug": row.slug,
            "fields": dict(row.fields),
        }
        if llms_txt:
            # The CMS adds the page to its llms.txt in the same execution.
            payload["llms_txt"] = True
        if structured is not None:
            payload["structured_data"] = structured
        return payload
    payload = {
        "change_id": str(row.id),
        "ref": row.page_ref,
        "base_version": row.before_version,
    }
    if original is not None and original.kind == "new":
        payload["unpublish"] = True
    else:
        payload["fields"] = dict(row.fields)
    return payload


async def _gateway_request(
    session: AsyncSession,
    site: Site,
    row: SiteChange,
    original: SiteChange | None,
    account: IntegrationAccount,
) -> ActionRequest | ProblemError:
    """The newest request while it has not been executed, otherwise a new one asked as the
    person who asked to publish, with their permissions as they are now; a trend page sent
    under the brand's autonomy setting is asked as its agent (``requested_by_agent``), with
    the routine rule checked here in code (``routine``)."""
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    assert row.requested_by is not None  # noqa: S101 (sent_has_requester)
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        return ProblemError(
            409, "requester_gone", "the person who asked to publish it is no longer a member"
        )
    try:
        structured = await structured_data_for(session, site, row, account)
    except structured_data.StructuredDataError as exc:
        return ProblemError(
            422, "invalid_structured_data", f"Its structured data is not valid: {exc}."
        )
    agent = row.requested_by_agent
    submitted = await gateway.submit(
        session,
        OrgContext(row.organization_id, "system", None) if agent else person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTIONS[row.kind],
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload=_payload(
                row,
                original,
                row.kind == "new" and await indexing.llms_txt_writable(session, site, account),
                structured,
            ),
            channel=CHANNEL,
            target_ref={
                "site_id": str(row.site_id),
                "site_change_id": str(row.id),
                "path": row.path,
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        Requester("agent", agent) if agent else gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        delegations=agent_registry() if agent else None,
        routine=agent is not None and routine(row),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _before_first_send(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    site: Site,
    row: SiteChange,
    account: IntegrationAccount,
    credentials: CredentialAccess | None,
) -> str | None:
    """Why it may not go out now, if so: its checks, its links, a new page's address."""
    result = await changes.check(session, ctx, store, site, row, stage="pre_publish")
    if result["outcome"] == "failed":
        failed = ", ".join(c["check"] for c in result["checks"] if c["outcome"] == "failed")
        return f"Its checks failed before publishing ({failed}): draft it again."
    try:
        await structured_data_for(session, site, row, account)
    except structured_data.StructuredDataError as exc:
        # Invalid structured data blocks the page (6.10.4).
        return f"Its structured data is not valid ({exc}): draft it again."
    own = row.path
    for path in checks.site_links(row.fields.get("body", ""), site.domain)[:MAX_LINKS]:
        if path == own:
            continue
        try:
            normal = zones.normalized(path)
        except ProblemError:
            return f"It links to {path[:200]}, which is not an address on the site."
        answer = await _fetch(session, ctx, account, normal, credentials)
        if answer.status_code >= 400:
            return f"It links to {normal}, which answers {answer.status_code}: fix the link."
    if row.kind == "new" and await changes.page_at(session, ctx, account, row.path) is not None:
        return f"The site has a page at {row.path} now: draft a change to that page instead."
    return None


async def _published(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    row: SiteChange,
    original: SiteChange | None,
    account: IntegrationAccount,
    executed: ActionExecution,
    url: str | None,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    row.published_ref = executed.platform_ref
    row.verified_at = datetime.now(UTC)
    page: PageRead | None = None
    if executed.platform_ref is not None:
        try:
            page = await _read(session, ctx, account, executed.platform_ref, credentials)
        except ProblemError:
            page = None  # verified already; the version marker is only kept for reference
    row.published_version = page.version if page is not None else None
    row.url = url or (page.url if page is not None and page.status == "live" else None)
    await _set(session, ctx, row, "published", None)
    site = await session.get(Site, row.site_id)
    if site is not None and row.kind == "new":
        # Found at once (6.9.4): its sitemap listing, llms.txt, Search Console, IndexNow.
        await indexing.after_publish(
            session,
            ctx,
            store,
            tokens,
            site,
            row,
            account,
            executed.verification_detail,
            limiter,
            credentials,
        )
        # Internal links to it from related pages, proposed for a person (6.10.1).
        await links.after_publish(session, ctx, site, row, credentials)
    if site is not None:
        # Its page is read from now on, and the days before it are asked for (6.3.2).
        await page_numbers.track_change(session, ctx, site, row)
    if original is not None:
        original.status = "rolled_back"
        if original.reason is None:
            original.reason = f"Rolled back by site change {row.id}."
        await session.flush()
        await _event(session, ctx, original, "website.change.rolled_back", rollback=str(row.id))


async def _not_verified(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    row: SiteChange,
    executed: ActionExecution,
    credentials: CredentialAccess | None,
) -> None:
    """The CMS took it but it does not show as asked: failed, and rolled back at once (a
    rollback that does not verify is left for a person)."""
    row.published_ref = executed.platform_ref
    detail = executed.verification_detail or "it was not verified"
    if row.kind == "rollback":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The CMS took the rollback, but {detail}. Check the page in the CMS.",
        )
        return
    reason = f"The CMS took it, but {detail}."
    await _set(session, ctx, row, "failed", f"{reason} Rolling it back.")
    assert row.requested_by is not None  # noqa: S101 (sent_has_requester)
    try:
        await _rollback_row(
            session,
            ctx,
            site,
            row,
            row.requested_by,
            f"site-change:{row.id}:rollback",
            credentials,
        )
    except ProblemError as problem:
        row.reason = f"{reason} It could not be rolled back: {problem.title}."[:1000]
        await session.flush()
        await _event(session, ctx, row, "website.change.rollback_failed")


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    change_id: UUID,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> SiteAttempt:
    row = await session.get(SiteChange, change_id, with_for_update=True)
    if row is None:
        return SiteAttempt("missing", final=True)
    if row.status not in IN_FLIGHT:
        return _final(row)
    site = await session.get(Site, row.site_id)
    assert site is not None  # noqa: S101 (composite FK)
    original = (
        await session.get(SiteChange, row.rollback_of_id, with_for_update=True)
        if row.rollback_of_id is not None
        else None
    )
    try:
        account, _ = await changes.cms(session, site)
    except ProblemError as problem:
        await _set(session, ctx, row, "failed", f"{problem.title}.")
        return _final(row)
    covering = zones.protecting(await sites.zones_of(session, site), row.page_kind, row.path)
    if covering is not None:
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"A protected zone covers {row.path} now ({covering.pattern}): change the page in "
            "the CMS itself.",
        )
        return _final(row)
    if row.status == "awaiting_approval" and row.action_request_id is not None:
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        state, _ = await _approval(session, asked)
        if state == "waiting":
            return SiteAttempt(row.status)
        if state != "ready":
            await _set(session, ctx, row, "failed", f"The approval was {state}.")
            return _final(row)
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is {account.status}: reconnect it, then ask "
            "again.",
        )
        return _final(row)
    # After any send, read before sending again: a CMS takes no idempotency key.
    reconcile = row.attempts > 0
    try:
        if row.kind != "rollback" and row.status == "queued" and not reconcile:
            why = await _before_first_send(session, ctx, store, site, row, account, credentials)
            if why is not None:
                await _set(session, ctx, row, "failed", why)
                return _final(row)
    except ProblemError as problem:
        if problem.status in (429, 503):
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return SiteAttempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", f"Reading the site failed: {problem.title}.")
        return _final(row)

    asked_now = await _gateway_request(session, site, row, original, account)
    if isinstance(asked_now, ProblemError):
        await _set(session, ctx, row, "failed", asked_now.title)
        return _final(row)
    if asked_now.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked_now.reasons)
        await _set(session, ctx, row, "failed", f"The Action Gateway refused it: {reasons}")
        return _final(row)
    state, approval = await _approval(session, asked_now)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return SiteAttempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return _final(row)

    token = execution.issue(tokens.key, ctx, asked_now, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session,
            ctx,
            store,
            tokens,
            token,
            limiter,
            account_id=account.id,
            reconcile=reconcile,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return SiteAttempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return _final(row)

    executed = done.execution
    row.attempts += 1
    if executed.status == "succeeded" and executed.verified:
        await _published(
            session,
            ctx,
            store,
            tokens,
            row,
            original,
            account,
            executed,
            done.url,
            limiter,
            credentials,
        )
        return _final(row)
    if executed.status == "succeeded":
        await _not_verified(session, ctx, site, row, executed, credentials)
        return _final(row)
    if executed.status == "failed":
        error = executed.error or "the CMS refused it"
        if error == "credential expired":
            await _set(
                session,
                ctx,
                row,
                "failed",
                f"The {account.display_name} sign-in expired: reconnect it, then ask again.",
            )
            return _final(row)
        if error.startswith("rate limited") and row.attempts < MAX_PUBLISH_ATTEMPTS:
            await session.flush()
            return SiteAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)
        await _set(session, ctx, row, "failed", f"The CMS refused it: {error}")
        return _final(row)
    reason = f"Outcome unknown: {executed.error or 'no answer'}."
    if row.attempts >= MAX_PUBLISH_ATTEMPTS:
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"{reason} Stopped after {MAX_PUBLISH_ATTEMPTS} attempts: check the page in the CMS.",
        )
        return _final(row)
    await _set(session, ctx, row, "unknown", reason)
    return SiteAttempt(row.status, retry_after_seconds=RATE_LIMIT_FLOOR)


async def check(session: AsyncSession, change_id: UUID) -> SiteAttempt:
    """Where a change stands, for the workflow's waits."""
    row = await session.get(SiteChange, change_id)
    if row is None:
        return SiteAttempt("missing", final=True)
    return SiteAttempt(row.status, final=row.status not in IN_FLIGHT)
