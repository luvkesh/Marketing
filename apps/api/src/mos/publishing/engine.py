"""One attempt to publish (backlog 5.3.2, 5.3.3, 5.3.4), run by the publish workflow.

At its time a publication passes the pre-publish QA (claims, licences and prohibited terms
as they are that day), its account must still be connected, and the Action Gateway must
allow ``content.publish`` (a pause or suspension stops it even when it was allowed at
scheduling). The connector worker then sends it with a single-use execution token, and it
counts as published only once the platform's own read returns the post.

Every attempt is its own gateway request (``publication:<id>:<n>``) with its own execution
record. An outcome nobody knows (a timeout after sending) is never retried blindly: before
anything else the next attempt reads the account (a read has no side effect, so it needs no
gateway request and no new approval) and settles the lost execution from what it finds
(``execution.settle``). Found, the publication is published on that first send; not there,
a new request is asked (with an approval if a rule says so) and the worker reads once more
before it sends. So one publication makes at most one post (constraint 10), and a refused
re-ask never hides a post that may be live. A refused or expired request is never reused:
"Try again" asks again under a new key (``publication:<id>:<n>:<k>``).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.connectors.ratelimit import RateLimiter
from mos.connectors.sdk import (
    Account,
    Connector,
    ExecutionResult,
    Publisher,
    Verification,
)
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.creative import assets
from mos.creative import qa as creative_qa
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.outbox import service as outbox
from mos.publishing.models import MAX_ATTEMPTS, Publication
from mos.publishing.service import DEPARTMENT, attempt_key
from mos.tenancy.models import Brand

# Statuses after which the workflow stops (a person can reschedule a held one).
FINAL = (
    "published",
    "failed",
    "held",
    "cancelled",
    "deleted",
    "awaiting_person",
    "posted_by_person",
)
# How early a publication may go out (clock skew between the API and the workers).
LEEWAY = timedelta(seconds=5)
# Waits when the platform or our limiter says so, and between unknown outcomes.
RATE_LIMIT_FLOOR = 30.0
# A platform that keeps asking us to wait is given this many waits, and this long after it
# first asked, before the post is held with the reason (bug t4-4: it stayed "scheduled"
# forever, saying nothing). A person reschedules a held post when they are ready.
MAX_RATE_LIMIT_WAITS = 60
RATE_LIMIT_PATIENCE = timedelta(hours=6)
RATE_LIMITED_EVENT = "publishing.publication.rate_limited"
# How long the links to a post's files work, for a platform that fetches them itself
# (Meta reads them when the post is made; a video may take minutes to be taken in).
MEDIA_LINK_SECONDS = 2 * 60 * 60


@dataclass(frozen=True)
class Attempt:
    status: str
    scheduled_at: datetime | None = None
    # Set when the workflow should try again after this long.
    retry_after_seconds: float | None = None
    final: bool = False


def _final(row: Publication) -> Attempt:
    return Attempt(row.status, row.scheduled_at, final=True)


# What people read when a platform refuses a post or does not answer; the platform's own
# words (often written for developers) go to the audit log with the event.
REFUSED = "The platform refused it. Check the post and the account, then schedule it again."
NO_ANSWER = "The platform did not answer in time. We check whether it went out before trying again."
# A post found by that check: it went out on the send whose answer was lost.
FOUND = "The platform's answer was lost; our check found the post, so it was not sent again."
# A request asked again after a lost answer that the account's read did not find (r2-N3): on
# the request (target_ref "resend"), and on the post while it waits for the approval.
RESEND_LOST = "lost_answer_not_found"
RESEND_WAITING = (
    "Asked again: the first try's answer was lost and our check did not find the post on the "
    "account, so it goes out only once this new request is approved."
)


async def _set(
    session: AsyncSession,
    ctx: OrgContext,
    row: Publication,
    status: str,
    reason: str | None = None,
    **data: object,
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    event = f"publishing.publication.{status}"
    body = {"status": status, "reason": row.reason, "attempts": row.attempts, **data}
    await audit.record(session, ctx, event, "publication", row.id, body)
    # On the brand's event stream, so people see a hold or a failure (and its reason).
    await outbox.emit(session, ctx, event, "publication", row.id, body, brand_id=row.brand_id)


def _local(brand: Brand | None, when: datetime) -> str:
    """A time as the brand's people read it: "22 Dec 2026, 23:21 IST"."""
    try:
        zone = ZoneInfo(brand.timezone) if brand is not None else UTC
    except (ZoneInfoNotFoundError, ValueError):
        zone = UTC
    local = when.astimezone(zone)
    return f"{local.day} {local:%b %Y, %H:%M} {local.tzname() or 'UTC'}"


async def _rate_limited(
    session: AsyncSession,
    ctx: OrgContext,
    row: Publication,
    account: IntegrationAccount,
    wait: float,
    now: datetime,
) -> Attempt:
    """The platform (or our limiter for it) asked us to wait. Each wait is counted and
    recorded, and the post says why it is late; after :data:`MAX_RATE_LIMIT_WAITS` waits,
    :data:`MAX_ATTEMPTS` sends or :data:`RATE_LIMIT_PATIENCE` of waiting it is held, so it
    never waits silently forever."""
    # The last wait for this time slot (a reschedule starts the count again).
    last = await session.scalar(
        select(AuditEvent.data)
        .where(
            AuditEvent.entity_type == "publication",
            AuditEvent.entity_id == row.id,
            AuditEvent.action == RATE_LIMITED_EVENT,
        )
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    )
    slot = row.scheduled_at.isoformat()
    waits, since = 0, now
    if last is not None and last.get("scheduled_at") == slot:
        waits = int(last.get("waits", 0))
        since = datetime.fromisoformat(str(last.get("since", now.isoformat())))
    brand = await session.get(Brand, row.brand_id)
    name = account.display_name
    # A refusal after sending counts as an attempt (each needs a new gateway request), so
    # the attempts cap ends those waits too.
    if (
        waits >= MAX_RATE_LIMIT_WAITS
        or row.attempts >= MAX_ATTEMPTS
        or now - since >= RATE_LIMIT_PATIENCE
    ):
        await _set(
            session,
            ctx,
            row,
            "held",
            f"{name} kept asking us to wait, so it was not posted: we tried {waits + 1} times "
            f"from {_local(brand, since)}. Schedule it again when you are ready.",
            rate_limit_waits=waits,
        )
        return _final(row)
    wait = max(wait, 1.0)
    again = now + timedelta(seconds=wait)
    row.reason = f"{name} asked us to wait; trying again at {_local(brand, again)}."
    await session.flush()
    await audit.record(
        session,
        ctx,
        RATE_LIMITED_EVENT,
        "publication",
        row.id,
        {
            "waits": waits + 1,
            "since": since.isoformat(),
            "scheduled_at": slot,
            "retry_after_seconds": wait,
            "reason": row.reason,
        },
    )
    return Attempt(row.status, row.scheduled_at, retry_after_seconds=wait)


def _qa_reason(review_checks: list[dict[str, object]]) -> str:
    found = []
    for check in review_checks:
        if check.get("outcome") != "failed":
            continue
        findings = check.get("findings")
        if isinstance(findings, list) and findings:
            first = findings[0]
            if isinstance(first, dict):
                found.append(f"{first.get('field')}: {first.get('rule')}")
                continue
        found.append(str(check.get("check")))
    return "Pre-publish QA failed: " + "; ".join(found)


@dataclass(frozen=True)
class _Cleared:
    # ready: issue the token (with the approval, if one was needed); waiting; refused.
    state: str
    approval: Approval | None = None
    status: str = ""


async def _approval(session: AsyncSession, request: ActionRequest) -> _Cleared:
    if request.decision == "allow":
        return _Cleared("ready")
    found = await approvals.for_request(session, request.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return _Cleared("ready", found)
    if status == "pending":
        return _Cleared("waiting")
    return _Cleared("refused", status=status)


async def _request(
    session: AsyncSession, row: Publication, account: IntegrationAccount, *, resend: bool = False
) -> ActionRequest | ProblemError:
    """The gateway request for this attempt: the newest one while it has not been executed
    or refused (a rate limit before sending leaves it usable), otherwise a new one asked as
    the person
    who scheduled the publication, with their permissions as they are now. The new one names
    the time it is asked for, and, when it follows a send whose answer was lost and that the
    account's read did not find (``resend``), says so (r2-N2, r2-N3)."""
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        # A refused one (denied, rejected, expired) is never reused: "Try again" asks again.
        if (
            current is not None
            and used is None
            and current.decision != "deny"
            and (await _approval(session, current)).state != "refused"
        ):
            return current
    try:
        person = await iam.context_for(session, row.organization_id, row.scheduled_by)
    except ProblemError:
        return ProblemError(
            409, "scheduler_gone", "the person who scheduled it is no longer a member"
        )
    submitted = await gateway.submit(
        session,
        person,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type="content.publish",
            department=DEPARTMENT,
            idempotency_key=await _ask_key(session, row),
            payload=row.content,
            channel=row.channel,
            target_ref={
                "publication_id": str(row.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
                "scheduled_at": row.scheduled_at.astimezone(UTC).isoformat(),
                **({"resend": RESEND_LOST} if resend else {}),
            },
        ),
        gateway.user_requester(person),
        integrations=integrations.AccountIntegrations(),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def _ask_key(session: AsyncSession, row: Publication) -> str:
    """The key of a new request for the next send: ``publication:<id>:<n>`` the first time,
    with ``:<k>`` after it when the same send is asked again (a refused request keeps its
    key, and the gateway answers a used key with its first decision)."""
    base = attempt_key(row, row.attempts + 1)
    asked = await session.scalar(
        select(func.count())
        .select_from(ActionRequest)
        .where(
            ActionRequest.organization_id == row.organization_id,
            (ActionRequest.idempotency_key == base)
            | ActionRequest.idempotency_key.startswith(f"{base}:", autoescape=True),
        )
    )
    return base if not asked else f"{base}:{asked + 1}"


async def _lost(session: AsyncSession, row: Publication) -> ActionExecution | None:
    """The newest send of this publication whose outcome is not known: no answer, or an
    answer the platform's read did not confirm. Found from the executions themselves, so a
    status written later (awaiting approval, held) cannot hide it."""
    return await session.scalar(
        select(ActionExecution)
        .join(ActionRequest, ActionRequest.id == ActionExecution.action_request_id)
        .where(
            ActionRequest.organization_id == row.organization_id,
            ActionRequest.action_type == "content.publish",
            ActionRequest.target_ref["publication_id"].astext == str(row.id),
            (ActionExecution.status == "unknown")
            | ((ActionExecution.status == "succeeded") & ActionExecution.verified.is_(False)),
        )
        .order_by(ActionExecution.started_at.desc())
        .limit(1)
    )


async def _look(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    row: Publication,
    account: IntegrationAccount,
    lost: ActionExecution,
    limiter: RateLimiter | None,
    credentials: CredentialAccess | None = None,
) -> Attempt | None:
    """Read the account for what the lost send made, before anything is asked or sent
    again. None: it is not there, so the next send may go (asked through the gateway)."""
    sent = await session.get(ActionRequest, lost.action_request_id)
    assert sent is not None  # noqa: S101 (FK)
    action = execution.sent_action(sent, lost)

    async def call(
        connector: Connector, platform: Account
    ) -> tuple[str, ExecutionResult | None, Verification | None]:
        publisher = cast("Publisher", connector)
        found = await publisher.find_published(platform, action)
        resend = connector.profile.publishing.resend if connector.profile.publishing else "find"
        if found is None or found.status != "succeeded":
            return resend, found, None
        return resend, found, await connector.verify_execution(platform, action, found)

    try:
        resend, found, verification = await integrations.read(
            session, ctx, account, call, limiter=limiter, credentials=credentials
        )
    except ProblemError as problem:
        if problem.status in (429, 503):
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return Attempt(row.status, row.scheduled_at, retry_after_seconds=max(wait, 1.0))
        await _set(
            session,
            ctx,
            row,
            "held",
            f"It may already be out, and the {account.display_name} account could not be "
            f"read ({problem.title}). Look there first; trying again reads it before sending.",
        )
        return _final(row)
    if found is not None and found.status == "unknown":
        # The platform can't be searched (a Discord webhook): a person looks.
        await _set(
            session,
            ctx,
            row,
            "unknown",
            f"The platform's answer was lost and {account.display_name} cannot be read back: "
            "look for the post there before doing anything else.",
        )
        return Attempt(row.status, row.scheduled_at, final=True)
    if found is None:
        if resend != "same_key" and lost.status == "unknown":
            # Nothing there: the lost send made nothing (a same-key platform may still
            # answer a resend with the first post, so its outcome stays open).
            await execution.settle(
                session,
                ctx,
                store,
                lost.id,
                ExecutionResult("failed", None, b"", "not made: the platform has no such post"),
                None,
            )
        return None
    verified = verification is not None and verification.verified
    if lost.status == "unknown":
        await execution.settle(session, ctx, store, lost.id, found, verification)
    if not verified:
        await _set(
            session,
            ctx,
            row,
            "unknown",
            "The platform has a post for it, but its read does not confirm it: check the "
            "account before doing anything else.",
            external_id=found.platform_ref,
        )
        return Attempt(row.status, row.scheduled_at, final=True)
    assert verification is not None  # noqa: S101 (verified)
    row.external_id = found.platform_ref
    row.url = verification.url
    row.verified_at = row.published_at = datetime.now(UTC)
    await _set(session, ctx, row, "published", FOUND, external_id=row.external_id, url=row.url)
    return _final(row)


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    publication_id: UUID,
    limiter: RateLimiter | None = None,
    *,
    now: datetime | None = None,
    credentials: CredentialAccess | None = None,
) -> Attempt:
    """One attempt. ``credentials`` (the connector worker's) open the account's sign-in for
    a platform reached with one (Meta, a pasted token)."""
    row = await session.get(Publication, publication_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.mode != "api" or row.status in FINAL:
        return _final(row)
    if row.status == "unknown" and row.attempts >= MAX_ATTEMPTS:
        return _final(row)
    now = now or datetime.now(UTC)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert account is not None  # noqa: S101 (composite FK; api mode has an account)

    if row.status == "awaiting_approval":
        assert row.action_request_id is not None  # noqa: S101 (set when it was asked)
        asked = await session.get(ActionRequest, row.action_request_id)
        assert asked is not None  # noqa: S101 (FK)
        cleared = await _approval(session, asked)
        if cleared.state == "waiting":
            return Attempt(row.status, row.scheduled_at)
        if cleared.state == "refused":
            await _set(session, ctx, row, "held", f"The approval was {cleared.status}.")
            return _final(row)
        await _set(session, ctx, row, "scheduled")
    if row.scheduled_at > now + LEEWAY:
        return Attempt(row.status, row.scheduled_at)

    if account.status != "connected":
        lost = await _lost(session, row)
        maybe = "It may already be out. " if lost is not None else ""
        await _set(
            session,
            ctx,
            row,
            "held",
            f"{maybe}The {account.display_name} account is {account.status}: reconnect it, "
            "then reschedule.",
        )
        return _final(row)
    # A send whose outcome is not known is looked for first, with no new request.
    lost = await _lost(session, row)
    if lost is not None:
        looked = await _look(session, ctx, store, row, account, lost, limiter, credentials)
        if looked is not None:
            return looked
    # After any send the worker reads again before sending; QA ran before the first send.
    reconcile = row.attempts > 0
    if not reconcile:
        review = await creative_qa.review(
            session, ctx, row.brand_id, "channel_adaptation", row.adaptation_id, pre_publish=True
        )
        if review.outcome == "failed":
            await _set(
                session, ctx, row, "held", _qa_reason(review.checks), qa_review_id=str(review.id)
            )
            return _final(row)

    request = await _request(session, row, account, resend=lost is not None)
    if isinstance(request, ProblemError):
        await _set(session, ctx, row, "held", request.title)
        return _final(row)
    if request.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in request.reasons)
        await _set(session, ctx, row, "held", f"Your controls stopped it: {reasons}")
        return _final(row)
    cleared = await _approval(session, request)
    if cleared.state == "waiting":
        resent = request.target_ref.get("resend") == RESEND_LOST
        await _set(session, ctx, row, "awaiting_approval", RESEND_WAITING if resent else None)
        return Attempt(row.status, row.scheduled_at)
    if cleared.state == "refused":
        await _set(session, ctx, row, "held", f"The approval was {cleared.status}.")
        return _final(row)

    try:
        media_urls = await _media_urls(session, store, row, account)
    except ProblemError as problem:
        await _set(session, ctx, row, "held", f"A file of the post can't be sent: {problem.title}")
        return _final(row)
    token = execution.issue(tokens.key, ctx, request, tokens.ttl_seconds, cleared.approval)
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
            credentials=credentials,
            media_urls=media_urls,
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return await _rate_limited(session, ctx, row, account, wait, now)
        await _set(session, ctx, row, "held", problem.title)
        return _final(row)

    executed = done.execution
    row.attempts += 1
    if executed.status == "succeeded" and executed.verified:
        row.external_id = executed.platform_ref
        row.url = done.url
        row.verified_at = row.published_at = datetime.now(UTC)
        await _set(session, ctx, row, "published", external_id=row.external_id, url=row.url)
        return _final(row)
    if executed.status == "failed":
        error = executed.error or "the platform refused it"
        if error == "credential expired":
            await _set(
                session,
                ctx,
                row,
                "held",
                f"The {account.display_name} sign-in expired: reconnect it, then reschedule.",
            )
            return _final(row)
        if error.startswith("rate limited"):
            # Refused before posting: try again with a new request once the wait is over.
            await session.flush()
            return await _rate_limited(session, ctx, row, account, RATE_LIMIT_FLOOR, now)
        # The platform's own words go to the audit log; people read a plain sentence.
        await _set(session, ctx, row, "failed", REFUSED, error=error)
        return _final(row)
    reason = (
        "Sent, but the platform's read did not return the post."
        if executed.status == "succeeded"
        else NO_ANSWER
    )
    if row.attempts >= MAX_ATTEMPTS:
        await _set(
            session,
            ctx,
            row,
            "unknown",
            f"{reason} Stopped after {MAX_ATTEMPTS} attempts: check the account before "
            "doing anything else.",
            error=executed.error,
        )
        return Attempt(row.status, row.scheduled_at, final=True)
    await _set(session, ctx, row, "unknown", reason, error=executed.error)
    return Attempt(row.status, row.scheduled_at, retry_after_seconds=RATE_LIMIT_FLOOR)


async def _media_urls(
    session: AsyncSession, store: ObjectStore, row: Publication, account: IntegrationAccount
) -> tuple[str, ...]:
    """Short-lived download links to the post's files, in order, for a platform that fetches
    them itself (``Publishing.fetches_media``); none for any other."""
    publishing = integrations.connector_for(account.platform).profile.publishing
    media = row.content.get("media") or []
    if publishing is None or not publishing.fetches_media or not media:
        return ()
    return tuple(
        [
            await assets.download_url(
                session, store, row.brand_id, UUID(str(m["asset_version_id"])), MEDIA_LINK_SECONDS
            )
            for m in media
        ]
    )


async def check(session: AsyncSession, publication_id: UUID) -> Attempt:
    """Where a publication stands, for the workflow's waits."""
    row = await session.get(Publication, publication_id)
    if row is None:
        return Attempt("missing", final=True)
    final = (
        row.mode != "api"
        or row.status in FINAL
        or (row.status == "unknown" and row.attempts >= MAX_ATTEMPTS)
    )
    return Attempt(row.status, row.scheduled_at, final=final)
