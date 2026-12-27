"""The brand's replies in communities beyond its own accounts (backlog 6.8.4).

A person approves a draft that passed QA (never their own words: the writer is not the
final reviewer). Where the platform's API allows posting (Reddit once it approves the app,
Discord in servers that installed the brand's app), the reply goes out only as
``community.external_reply`` through the Action Gateway, asked as the person who approved
it; the connector worker posts it with a single-use token, and it counts as posted only once
the platform's read returns it. Every attempt is its own gateway request
(``external-reply:<id>:<n>``), and the twin finds a reply by its id, so one reply is posted
at most once. Elsewhere (Stack Exchange, Hacker News, Quora and blogs) a person posts it and
pastes the link, which is recorded ("post it yourself").

An agent (``d5.community_writer``, once active) may ask too: below L4 every reply needs an
approval; at L4 and L5 it runs without one only when routine (``routine``): the community is
marked "brand replies welcome", the draft passed QA, the source has had fewer than its daily
cap of replies today and the thread none. The community's rules a person entered refuse a
request in code, for a person and an agent alike (``refusals``): a community not marked
"brand replies welcome", one that already had its daily cap of the brand's replies today (the
brand's own day, in its time zone), and, for an agent's request or any request with words an
agent wrote, one marked "no AI-written replies". A thread is answered once (a partial unique
index). A reply stopped before it reached the platform gives its draft back, so a person can
approve the same words again.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import (
    EXTERNAL_FINAL,
    MAX_EXTERNAL_ATTEMPTS,
    CommunityDraft,
    CommunityExternalReply,
    CommunitySource,
    CommunityThread,
)
from mos.connectors.discovery import readers
from mos.connectors.ratelimit import RateLimiter
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.governance import approvals, execution
from mos.governance import service as gateway
from mos.governance.gateway import Reason, Requester
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations import worker
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.measurement import posts as post_numbers
from mos.tenancy.models import Brand

DEPARTMENT = "community"
ACTION = "community.external_reply"
WRITER = "d5.community_writer@1"
RATE_LIMIT_FLOOR = 60.0
# Where a person may say they posted a reply, by platform (the link they paste).
HOSTS: dict[str, tuple[str, ...]] = {
    "reddit": ("reddit.com",),
    "discord": ("discord.com",),
    "stackexchange": (
        "stackexchange.com",
        "stackoverflow.com",
        "superuser.com",
        "serverfault.com",
        "askubuntu.com",
        "mathoverflow.net",
    ),
    "hackernews": ("news.ycombinator.com",),
}


@dataclass(frozen=True)
class Attempt:
    status: str
    retry_after_seconds: float | None = None
    final: bool = False


def attempt_key(row: CommunityExternalReply, attempt: int) -> str:
    return f"external-reply:{row.id}:{attempt}"


def _data(row: CommunityExternalReply, **more: Any) -> dict[str, Any]:
    return {
        "thread_id": str(row.thread_id),
        "draft_id": str(row.draft_id),
        "mode": row.mode,
        "status": row.status,
        "reason": row.reason,
        "attempts": row.attempts,
        "routine": row.routine,
        **more,
    }


async def _set(
    session: AsyncSession,
    ctx: OrgContext,
    row: CommunityExternalReply,
    status: str,
    reason: str | None,
) -> None:
    row.status = status
    row.reason = reason[:1000] if reason else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"community.external_reply.{status}",
        "community_external_reply",
        row.id,
        _data(row, url=row.url),
    )
    if status == "posted":
        await _close_leftover_drafts(session, ctx, row)
    elif status == "failed":
        await _reopen_draft(session, ctx, row)


async def _reopen_draft(
    session: AsyncSession, ctx: OrgContext, row: CommunityExternalReply
) -> None:
    """The reply did not go out: its draft is open again, so a teammate can approve the same
    words once the cause is fixed (the thread is still unanswered)."""
    draft = await session.get(CommunityDraft, row.draft_id, with_for_update=True)
    if draft is None or draft.status != "used":
        return
    draft.status = "draft"
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community.draft.reopened",
        "community_draft",
        draft.id,
        {"thread_id": str(row.thread_id), "failed_reply": str(row.id)},
    )


async def _close_leftover_drafts(
    session: AsyncSession, ctx: OrgContext, row: CommunityExternalReply
) -> None:
    """The thread is answered: other drafts for it can never go out, so they are closed."""
    leftover = await session.scalars(
        select(CommunityDraft)
        .where(
            CommunityDraft.brand_id == row.brand_id,
            CommunityDraft.thread_id == row.thread_id,
            CommunityDraft.status == "draft",
        )
        .with_for_update()
    )
    for draft in leftover:
        draft.status = "discarded"
        await session.flush()
        data = {"thread_id": str(row.thread_id), "superseded_by": str(row.id)}
        await audit.record(
            session, ctx, "community.draft.discarded", "community_draft", draft.id, data
        )


async def refusals(
    session: AsyncSession,
    source: CommunitySource,
    written_by: str,
    requester_type: str,
    *,
    exclude: UUID | None = None,
    now: datetime | None = None,
) -> tuple[Reason, ...]:
    """The community's own rules, as a person entered them, that refuse the request. Checked
    in code for every requester, a person's approval included."""
    found: list[Reason] = []
    if not source.ai_replies_allowed and "agent" in (written_by, requester_type):
        found.append(
            Reason("rules", "ai_replies_not_allowed", f"{source.name} allows no AI-written replies")
        )
    if not source.replies_welcome:
        found.append(
            Reason(
                "rules",
                "brand_replies_not_welcome",
                f"{source.name} does not welcome replies from brands, so the brand does not "
                "reply there",
            )
        )
    elif await _today(session, source, now or datetime.now(UTC), exclude) >= (
        source.daily_reply_cap
    ):
        cap = source.daily_reply_cap
        found.append(
            Reason(
                "rules",
                "daily_reply_cap_reached",
                f"{source.name} takes at most {cap} {'reply' if cap == 1 else 'replies'} a day "
                "from the brand, and today has had them: try again tomorrow",
            )
        )
    return tuple(found)


async def _day_start(session: AsyncSession, brand_id: UUID, now: datetime) -> datetime:
    """The start of the brand's day (in its own time zone) that ``now`` falls in."""
    brand = await session.get(Brand, brand_id)
    try:
        tz = ZoneInfo(brand.timezone) if brand is not None else UTC
    except (ZoneInfoNotFoundError, ValueError):
        tz = UTC
    local = now.astimezone(tz)
    return datetime.combine(local.date(), time.min, tz)


async def _today(
    session: AsyncSession, source: CommunitySource, now: datetime, exclude: UUID | None
) -> int:
    start = await _day_start(session, source.brand_id, now)
    found = await session.scalar(
        select(func.count())
        .select_from(CommunityExternalReply)
        .where(
            CommunityExternalReply.source_id == source.id,
            CommunityExternalReply.status != "failed",
            CommunityExternalReply.created_at >= start,
            CommunityExternalReply.created_at < start + timedelta(days=1),
            *([CommunityExternalReply.id != exclude] if exclude is not None else []),
        )
    )
    return int(found or 0)


async def routine(
    session: AsyncSession,
    source: CommunitySource,
    draft: CommunityDraft,
    *,
    exclude: UUID | None = None,
    now: datetime | None = None,
) -> bool:
    """The routine rule for L4 (AUTONOMY_POLICY.md section 3): replies welcome, QA passed,
    under the source's daily cap today and the thread not answered."""
    if not (source.replies_welcome and draft.qa_passed and source.status == "active"):
        return False
    answered = await session.scalar(
        select(CommunityExternalReply.id).where(
            CommunityExternalReply.thread_id == draft.thread_id,
            CommunityExternalReply.status != "failed",
            *([CommunityExternalReply.id != exclude] if exclude is not None else []),
        )
    )
    if answered is not None:
        return False
    count = await _today(session, source, now or datetime.now(UTC), exclude)
    return count < source.daily_reply_cap


async def _account(session: AsyncSession, source: CommunitySource) -> IntegrationAccount | None:
    for account in await session.scalars(
        select(IntegrationAccount)
        .where(
            IntegrationAccount.brand_id == source.brand_id,
            IntegrationAccount.channel == source.platform,
            IntegrationAccount.status == "connected",
            IntegrationAccount.data_realm == source.data_realm,
        )
        .order_by(IntegrationAccount.connected_at, IntegrationAccount.id)
    ):
        if ACTION in integrations.connector_for(account.platform).profile.actions:
            return account
    return None


async def _open(
    session: AsyncSession,
    ctx: OrgContext,
    draft: CommunityDraft,
    source: CommunitySource,
    *,
    requester_type: str,
    requested_by: UUID | None,
    key: str,
    is_routine: bool,
) -> CommunityExternalReply:
    existing = await session.scalar(
        select(CommunityExternalReply).where(CommunityExternalReply.idempotency_key == key)
    )
    if existing is not None:
        if existing.draft_id != draft.id:
            raise ProblemError(409, "idempotency_conflict", "this key was used for another reply")
        return existing
    if draft.status != "draft":
        raise ProblemError(409, "draft_closed", f"the draft is {draft.status}")
    if not draft.qa_passed:
        raise ProblemError(409, "qa_failed", "the draft did not pass its checks: fix it first")
    reader = readers().get(source.reader)
    mode = reader.profile.posting if reader is not None else "person"
    account = await _account(session, source) if mode == "api" else None
    if mode == "api" and account is None:
        raise ProblemError(
            409,
            "integration_not_connected",
            f"connect the brand's {source.platform} account before posting there",
        )
    thread = await session.get(CommunityThread, draft.thread_id)
    assert thread is not None  # noqa: S101 (composite FK)
    row = CommunityExternalReply(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=draft.brand_id,
        draft_id=draft.id,
        thread_id=draft.thread_id,
        source_id=source.id,
        mode=mode,
        text=draft.text,
        written_by=draft.written_by,
        requester_type=requester_type,
        requested_by=requested_by,
        approved_by=requested_by,
        routine=is_routine,
        status="queued" if mode == "api" else "awaiting_person",
        idempotency_key=key,
        attempts=0,
        integration_account_id=account.id if account is not None else None,
        data_realm=thread.data_realm,
    )
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "thread_answered", "the brand already replied (or is replying) to this thread"
        ) from None
    draft.status = "used"
    await session.flush()
    await audit.record(
        session,
        ctx,
        "community.external_reply.approved",
        "community_external_reply",
        row.id,
        _data(row, requester=f"{requester_type}:{requested_by or WRITER}"),
    )
    return row


async def by_key(session: AsyncSession, key: str) -> CommunityExternalReply | None:
    """The reply an approval with this key made, if one did."""
    return await session.scalar(
        select(CommunityExternalReply).where(CommunityExternalReply.idempotency_key == key)
    )


async def approve(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, draft_id: UUID, key: str
) -> CommunityExternalReply:
    """A person approves a draft someone else wrote (or an agent did) for posting."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person approves a reply")
    draft = await session.get(CommunityDraft, draft_id, with_for_update=True)
    if draft is None or draft.brand_id != brand_id:
        raise not_found("draft")
    if ctx.user_id in (draft.created_by, draft.edited_by):
        raise ProblemError(
            403, "own_draft", "someone other than its writer approves a reply: ask a teammate"
        )
    source = await session.get(CommunitySource, draft.source_id)
    assert source is not None  # noqa: S101 (composite FK)
    refused = await refusals(session, source, draft.written_by, "user")
    if refused:
        raise ProblemError(422, refused[0].code, refused[0].message)
    return await _open(
        session,
        ctx,
        draft,
        source,
        requester_type="user",
        requested_by=ctx.user_id,
        key=key,
        is_routine=await routine(session, source, draft),
    )


async def ask_as_agent(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    draft_id: UUID,
    delegations: gateway.Delegations | None = None,
) -> CommunityExternalReply:
    """The community writer asks to post its own draft (once it is active). The gateway
    decides each attempt: approval below L4, alone only when routine."""
    draft = await session.get(CommunityDraft, draft_id, with_for_update=True)
    if draft is None or draft.brand_id != brand_id:
        raise not_found("draft")
    source = await session.get(CommunitySource, draft.source_id)
    assert source is not None  # noqa: S101 (composite FK)
    return await _open(
        session,
        ctx,
        draft,
        source,
        requester_type="agent",
        requested_by=None,
        key=f"external-reply:agent:{draft.id}",
        is_routine=await routine(session, source, draft),
    )


async def get(session: AsyncSession, brand_id: UUID, reply_id: UUID) -> CommunityExternalReply:
    row = await session.get(CommunityExternalReply, reply_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("reply")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, thread_id: UUID | None = None
) -> list[CommunityExternalReply]:
    query = select(CommunityExternalReply).where(CommunityExternalReply.brand_id == brand_id)
    if thread_id is not None:
        query = query.where(CommunityExternalReply.thread_id == thread_id)
    query = query.order_by(
        CommunityExternalReply.created_at.desc(), CommunityExternalReply.id
    ).limit(200)
    return list(await session.scalars(query))


def _host_ok(url: str, source: CommunitySource) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        return False
    allowed = HOSTS.get(source.platform)
    if allowed is None:  # the web: the site searched, when one was named
        allowed = (source.place,) if source.place else ()
        if not allowed:
            return True
    return any(host == h or host.endswith("." + h) for h in allowed)


async def record_posted(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, reply_id: UUID, url: str
) -> CommunityExternalReply:
    """A person posted the reply themselves and pastes where (post it yourself)."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person says where they posted it")
    row = await session.get(CommunityExternalReply, reply_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("reply")
    if row.mode != "person" or row.status != "awaiting_person":
        raise ProblemError(409, "not_awaiting_person", f"the reply is {row.status} ({row.mode})")
    source = await session.get(CommunitySource, row.source_id)
    assert source is not None  # noqa: S101 (composite FK)
    link = url.strip()
    if not _host_ok(link, source):
        raise ProblemError(
            422, "link_not_on_platform", f"paste the https link of the reply on {source.platform}"
        )
    row.url = link[:1000]
    row.posted_by = ctx.user_id
    row.posted_at = datetime.now(UTC)
    await _set(session, ctx, row, "posted", None)
    return row


async def _approval(session: AsyncSession, asked: ActionRequest) -> tuple[str, Approval | None]:
    if asked.decision == "allow":
        return "ready", None
    found = await approvals.for_request(session, asked.id)
    status = approvals.effective_status(found) if found is not None else "missing"
    if status == "approved":
        return "ready", found
    if status == "pending":
        return "waiting", None
    return status, None


async def _gateway_request(
    session: AsyncSession,
    row: CommunityExternalReply,
    source: CommunitySource,
    thread: CommunityThread,
    account: IntegrationAccount,
    delegations: gateway.Delegations | None,
) -> ActionRequest | ProblemError:
    """The newest request while it has not been executed, otherwise a new one."""
    if row.action_request_id is not None:
        current = await session.get(ActionRequest, row.action_request_id)
        used = await session.scalar(
            select(ActionExecution.id).where(
                ActionExecution.action_request_id == row.action_request_id
            )
        )
        if current is not None and used is None:
            return current
    if row.requester_type == "user":
        assert row.requested_by is not None  # noqa: S101 (a person approved it)
        try:
            who = await iam.context_for(session, row.organization_id, row.requested_by)
        except ProblemError:
            return ProblemError(409, "requester_gone", "the approver is no longer a member")
        requester = gateway.user_requester(who)
    else:
        who = OrgContext(org_id=row.organization_id, actor_type="agent", actor_id=row.id)
        requester = Requester("agent", WRITER)
    draft = await session.get(CommunityDraft, row.draft_id)
    assert draft is not None  # noqa: S101 (composite FK)
    submitted = await gateway.submit(
        session,
        who,
        gateway.ActionRequestIn(
            brand_id=row.brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=attempt_key(row, row.attempts + 1),
            payload={
                "reply_id": str(row.id),
                "thread_ref": thread.platform_ref,
                "place": source.place or "",
                "text": row.text,
            },
            channel=source.platform,
            target_ref={
                "thread_id": str(thread.id),
                "source_id": str(source.id),
                "integration_account_id": str(account.id),
                "platform": account.platform,
            },
        ),
        requester,
        integrations=integrations.AccountIntegrations(),
        delegations=delegations,
        routine=await routine(session, source, draft, exclude=row.id),
        refusals=await refusals(
            session, source, row.written_by, row.requester_type, exclude=row.id
        ),
    )
    row.action_request_id = submitted.request.id
    return submitted.request


async def attempt(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    tokens: TokenConfig,
    reply_id: UUID,
    limiter: RateLimiter | None = None,
    delegations: gateway.Delegations | None = None,
    *,
    steps: bool = False,
) -> Attempt:
    """Post an approved API reply now, or say why not yet. With ``steps`` (a
    ``stepped_session``) the post is committed as begun before the platform is called, so
    a process that dies mid-call is never taken for one that never tried (t5-02)."""
    row = await session.get(CommunityExternalReply, reply_id, with_for_update=True)
    if row is None:
        return Attempt("missing", final=True)
    if row.status in EXTERNAL_FINAL or row.mode != "api":
        return Attempt(row.status, final=row.status in EXTERNAL_FINAL)
    if row.status == "unknown" and row.attempts >= MAX_EXTERNAL_ATTEMPTS:
        return Attempt(row.status, final=True)
    source = await session.get(CommunitySource, row.source_id)
    thread = await session.get(CommunityThread, row.thread_id)
    account = await session.get(IntegrationAccount, row.integration_account_id)
    assert source is not None  # noqa: S101 (composite FKs)
    assert thread is not None  # noqa: S101
    assert account is not None  # noqa: S101
    if account.status != "connected":
        await _set(
            session,
            ctx,
            row,
            "failed",
            f"The {account.display_name} account is not connected any more: reconnect it "
            "under Connected accounts, then approve the reply again.",
        )
        return Attempt(row.status, final=True)
    asked = await _gateway_request(session, row, source, thread, account, delegations)
    if isinstance(asked, ProblemError):
        await _set(session, ctx, row, "failed", asked.title)
        return Attempt(row.status, final=True)
    if asked.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
        await _set(session, ctx, row, "failed", f"Your controls stopped it: {reasons}")
        return Attempt(row.status, final=True)
    state, approval = await _approval(session, asked)
    if state == "waiting":
        if row.status != "awaiting_approval":
            await _set(session, ctx, row, "awaiting_approval", None)
        return Attempt(row.status)
    if state != "ready":
        await _set(session, ctx, row, "failed", f"The approval was {state}.")
        return Attempt(row.status, final=True)
    token = execution.issue(tokens.key, ctx, asked, tokens.ttl_seconds, approval)
    try:
        done = await worker.execute(
            session, ctx, store, tokens, token, limiter, account_id=account.id, steps=steps
        )
    except ProblemError as problem:
        if problem.status == 429:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            wait = float(detail.get("retry_after_seconds", RATE_LIMIT_FLOOR))
            return Attempt(row.status, retry_after_seconds=max(wait, 1.0))
        await _set(session, ctx, row, "failed", problem.title)
        return Attempt(row.status, final=True)
    executed = done.execution
    row.attempts += 1
    if executed.error == worker.STOPPED:
        # Never posted again by itself (it is not read back first): a person checks.
        row.attempts = max(row.attempts, MAX_EXTERNAL_ATTEMPTS)
        await _set(session, ctx, row, "unknown", worker.UNCHECKED)
        return Attempt(row.status, final=True)
    if executed.status == "succeeded" and executed.verified:
        now = datetime.now(UTC)
        row.external_id = executed.platform_ref
        row.url = done.url
        row.verified_at = now
        row.posted_at = now
        await _set(session, ctx, row, "posted", None)
        return Attempt(row.status, final=True)
    if executed.status == "failed":
        error = executed.error or "the platform refused it"
        await _set(session, ctx, row, "failed", f"The platform refused it: {error}")
        return Attempt(row.status, final=True)
    reason = (
        "Posted, but the platform's read did not return the reply."
        if executed.status == "succeeded"
        else f"Outcome unknown: {executed.error or 'no answer'}."
    )
    await _set(session, ctx, row, "unknown", reason)
    final = row.attempts >= MAX_EXTERNAL_ATTEMPTS
    return Attempt(row.status, None if final else RATE_LIMIT_FLOOR, final)


async def numbers(
    session: AsyncSession, brand_id: UUID, reply_id: UUID, today: date
) -> post_numbers.PostMetrics:
    """A posted reply's numbers (backlog 6.8.5), as measurement stored them from the
    account's ``reply_metrics`` reads: each names its data source and the platform
    responses it came from. What the platform does not report is unavailable, never 0."""
    kpis = post_numbers.REPLY_KPIS
    row = await get(session, brand_id, reply_id)
    if row.mode == "person":
        return post_numbers.none_read(
            "A person posted it, so no connected account reads its numbers.", kpis
        )
    if row.status != "posted" or row.external_id is None:
        return post_numbers.none_read("Numbers are read once the reply is posted.", kpis)
    account = (
        await session.get(IntegrationAccount, row.integration_account_id)
        if row.integration_account_id is not None
        else None
    )
    if account is None or account.data_source_id is None:
        return post_numbers.none_read("This account does not report reply numbers.", kpis)
    return await post_numbers.post_metrics(
        session,
        brand_id,
        data_source_id=account.data_source_id,
        post_ref=row.external_id,
        today=today,
        entity=post_numbers.REPLY_ENTITY,
        kpis=kpis,
    )
