"""Found at once (backlog 6.9.4): what follows a new page published and verified.

Inside the attempt that published the page, once the CMS's read, the public address and the
sitemap read back (in the connector worker) all show it, each step below is recorded once
as a ``SiteChangeFollowUp`` with its outcome and reason:

- ``sitemap``: done, with what the sitemap read back showed (a page it did not list was
  never published, so this step only records it).
- ``llms_txt``: where the CMS serves ``/llms.txt`` and no zone covers it, the publish itself
  asked for the page in it; done when the file lists it now, failed when not, skipped where
  the CMS cannot serve it or a zone covers it.
- ``search_console``: for each Search Console account linked to the site's pages that can
  resubmit a sitemap, a ``website.sitemap_submit`` through the Action Gateway, as the person
  who asked to publish (key ``site-change:<id>:sitemap:<account>``), sent once by the
  connector worker and verified by Search Console listing the sitemap as submitted.
- ``indexnow``: where the CMS can serve the key file and no zone covers it, a
  ``website.indexnow_notify`` through the gateway on the CMS account, as that person (key
  ``site-change:<id>:indexnow``): the CMS puts the site's key file at ``/<key>.txt`` and
  tells IndexNow the page's address, verified by IndexNow's answer.

A step that fails, or that the gateway refuses or holds for an approval, never undoes the
page: the page is live and verified, so the step is recorded as failed or held with the
reason and not tried again (Google reads sitemaps on its own; IndexNow is a hint). A held
step opens no approval: nothing would send it after a person decided. The keys make a
repeat of the same attempt (after a crash before commit) the same decision, and both
notifications are harmless when sent twice.
"""

import secrets
from typing import Final, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors import indexnow
from mos.connectors import search_console as search_console_api
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import Account, Connector, PublicPage, SiteConnector
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.website import page_numbers, sites, zones
from mos.website.models import Site, SiteChange, SiteChangeFollowUp

DEPARTMENT: Final = "website_seo"
LLMS_TXT: Final = "/llms.txt"
# Site files are checked against the zones as this kind of resource.
SITE_FILE: Final = "site_file"
SUBMIT: Final = search_console_api.SUBMIT
NOTIFY: Final = "website.indexnow_notify"
MAX_DETAIL: Final = 1000


async def llms_txt_writable(session: AsyncSession, site: Site, account: IntegrationAccount) -> bool:
    """The CMS serves ``/llms.txt`` and no protected zone covers it."""
    website = integrations.connector_for(account.platform).profile.website
    if website is None or not website.llms_txt:
        return False
    return zones.protecting(await sites.zones_of(session, site), SITE_FILE, LLMS_TXT) is None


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


async def _record(
    session: AsyncSession,
    ctx: OrgContext,
    row: SiteChange,
    step: str,
    outcome: str,
    detail: str,
    *,
    account: IntegrationAccount | None = None,
    action_request_id: UUID | None = None,
) -> SiteChangeFollowUp:
    done = SiteChangeFollowUp(
        id=uuid7(),
        organization_id=row.organization_id,
        brand_id=row.brand_id,
        site_change_id=row.id,
        step=step,
        integration_account_id=account.id if account is not None else None,
        outcome=outcome,
        detail=detail[:MAX_DETAIL],
        action_request_id=action_request_id,
    )
    session.add(done)
    await session.flush()
    body = {
        "site_change_id": str(row.id),
        "step": step,
        "outcome": outcome,
        "integration_account_id": str(account.id) if account is not None else None,
        "action_request_id": str(action_request_id) if action_request_id else None,
    }
    await audit.record(session, ctx, "website.change.follow_up", "site_change", row.id, body)
    await outbox.emit(
        session, ctx, "website.change.follow_up", "site_change", row.id, body, brand_id=row.brand_id
    )
    return done


async def _llms_txt(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    row: SiteChange,
    account: IntegrationAccount,
    credentials: CredentialAccess | None,
) -> None:
    if not await llms_txt_writable(session, site, account):
        await _record(
            session,
            ctx,
            row,
            "llms_txt",
            "skipped",
            "The CMS cannot serve llms.txt, or a protected zone covers it.",
            account=account,
        )
        return
    try:
        served = await _fetch(session, ctx, account, LLMS_TXT, credentials)
    except ProblemError as problem:
        await _record(
            session,
            ctx,
            row,
            "llms_txt",
            "failed",
            f"It was not read: {problem.title}.",
            account=account,
        )
        return
    if served.status_code == 200 and row.url is not None and f"]({row.url})" in served.body:
        await _record(
            session, ctx, row, "llms_txt", "done", f"{LLMS_TXT} lists the page.", account=account
        )
        return
    why = f"answered {served.status_code}" if served.status_code != 200 else "does not list it"
    await _record(session, ctx, row, "llms_txt", "failed", f"{LLMS_TXT} {why}.", account=account)


async def _send(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    row: SiteChange,
    step: str,
    account: IntegrationAccount,
    request: gateway.ActionRequestIn,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    """One notification through the gateway as the person who asked to publish, sent once."""
    assert row.requested_by is not None  # noqa: S101 (sent_has_requester)
    try:
        person = await iam.context_for(session, row.organization_id, row.requested_by)
    except ProblemError:
        await _record(
            session,
            ctx,
            row,
            step,
            "skipped",
            "The person who asked to publish it is no longer a member.",
            account=account,
        )
        return
    submitted = await gateway.submit(
        session,
        person,
        request,
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
        open_approval=False,
    )
    asked = submitted.request
    if asked.decision != "allow":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons) or asked.decision
        what = "refused it" if asked.decision == "deny" else "wants an approval for it"
        await _record(
            session,
            ctx,
            row,
            step,
            "held",
            f"The Action Gateway {what}, so it was not sent: {reasons}",
            account=account,
            action_request_id=asked.id,
        )
        return
    used = await session.scalar(
        select(ActionExecution).where(ActionExecution.action_request_id == asked.id)
    )
    executed = used
    if executed is None:
        token = execution.issue(tokens.key, ctx, asked, tokens.ttl_seconds, None)
        try:
            done = await worker.execute(
                session,
                ctx,
                store,
                tokens,
                token,
                limiter,
                account_id=account.id,
                credentials=credentials,
            )
        except ProblemError as problem:
            await _record(
                session,
                ctx,
                row,
                step,
                "failed",
                f"It was not sent: {problem.title}.",
                account=account,
                action_request_id=asked.id,
            )
            return
        executed = done.execution
    if executed.status == "succeeded" and executed.verified:
        detail = executed.verification_detail or "sent and verified"
        outcome = "done"
    elif executed.status == "succeeded":
        detail = f"It was sent, but {executed.verification_detail or 'not verified'}."
        outcome = "failed"
    else:
        detail = f"It was not done ({executed.status}): {executed.error or 'no answer'}."
        outcome = "failed"
    await _record(
        session, ctx, row, step, outcome, detail, account=account, action_request_id=asked.id
    )


async def _search_console(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    site: Site,
    row: SiteChange,
    cms: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    website = integrations.connector_for(cms.platform).profile.website
    assert website is not None  # noqa: S101 (a CMS account)
    able = [
        a
        for a in await page_numbers.accounts(session, site)
        if SUBMIT in integrations.connector_for(a.platform).profile.actions
    ]
    if not able:
        await _record(
            session,
            ctx,
            row,
            "search_console",
            "skipped",
            "No Search Console account is linked to this site's pages.",
        )
        return
    sitemap = site.base_url.rstrip("/") + website.sitemap_path
    for account in able:
        assert row.verified_at is not None  # noqa: S101 (published)
        request = gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=SUBMIT,
            department=DEPARTMENT,
            idempotency_key=f"site-change:{row.id}:sitemap:{account.id}",
            payload={
                "change_id": str(row.id),
                "sitemap_url": sitemap,
                "submitted_after": row.verified_at.isoformat(),
            },
            channel=account.channel,
            target_ref={
                "site_id": str(site.id),
                "site_change_id": str(row.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        )
        if account.status != "connected":
            await _record(
                session,
                ctx,
                row,
                "search_console",
                "skipped",
                f"The {account.display_name} account is {account.status}: reconnect it.",
                account=account,
            )
            continue
        await _send(
            session,
            ctx,
            store,
            tokens,
            row,
            "search_console",
            account,
            request,
            limiter,
            credentials,
        )


async def _key(session: AsyncSession, ctx: OrgContext, site: Site) -> str:
    """The site's IndexNow key, made the first time it is needed."""
    if site.indexnow_key is None:
        site.indexnow_key = secrets.token_hex(16)
        await session.flush()
        await audit.record(
            session,
            ctx,
            "website.site.indexnow_key_made",
            "site",
            site.id,
            {"site_id": str(site.id)},
        )
    return site.indexnow_key


async def _indexnow(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    site: Site,
    row: SiteChange,
    cms: IntegrationAccount,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None,
) -> None:
    profile = integrations.connector_for(cms.platform).profile
    if profile.website is None or not profile.website.key_files or NOTIFY not in profile.actions:
        await _record(
            session,
            ctx,
            row,
            "indexnow",
            "skipped",
            "The CMS cannot serve an IndexNow key file.",
            account=cms,
        )
        return
    key = await _key(session, ctx, site)
    covering = zones.protecting(
        await sites.zones_of(session, site), SITE_FILE, indexnow.key_file_path(key)
    )
    if covering is not None or row.url is None:
        await _record(
            session,
            ctx,
            row,
            "indexnow",
            "skipped",
            f"A protected zone covers the key file ({covering.pattern})."
            if covering is not None
            else "The page's address is not known.",
            account=cms,
        )
        return
    request = gateway.ActionRequestIn(
        brand_id=row.brand_id,
        action_type=NOTIFY,
        department=DEPARTMENT,
        idempotency_key=f"site-change:{row.id}:indexnow",
        payload={"change_id": str(row.id), "key": key, "urls": [row.url]},
        channel=cms.channel,
        target_ref={
            "site_id": str(site.id),
            "site_change_id": str(row.id),
            "path": row.path,
            "integration_account_id": str(cms.id),
            "platform": cms.platform,
        },
    )
    await _send(session, ctx, store, tokens, row, "indexnow", cms, request, limiter, credentials)


async def after_publish(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    site: Site,
    row: SiteChange,
    cms: IntegrationAccount,
    sitemap_detail: str | None,
    limiter: RateLimiter | None = None,
    credentials: CredentialAccess | None = None,
) -> None:
    """Every step for a new page just published and verified, each recorded once."""
    if row.kind != "new":
        return
    await _record(
        session,
        ctx,
        row,
        "sitemap",
        "done",
        sitemap_detail or "The sitemap read back lists the page.",
        account=cms,
    )
    await _llms_txt(session, ctx, site, row, cms, credentials)
    await _search_console(session, ctx, store, tokens, site, row, cms, limiter, credentials)
    await _indexnow(session, ctx, store, tokens, site, row, cms, limiter, credentials)


async def follow_ups(
    session: AsyncSession, change_ids: list[UUID]
) -> dict[UUID, list[SiteChangeFollowUp]]:
    """The recorded steps of these changes, oldest first."""
    found: dict[UUID, list[SiteChangeFollowUp]] = {}
    if not change_ids:
        return found
    rows = await session.scalars(
        select(SiteChangeFollowUp)
        .where(SiteChangeFollowUp.site_change_id.in_(change_ids))
        .order_by(SiteChangeFollowUp.created_at, SiteChangeFollowUp.id)
    )
    for r in rows:
        found.setdefault(r.site_change_id, []).append(r)
    return found
