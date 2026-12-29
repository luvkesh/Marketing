"""Approvals (ORCHESTRATION_DESIGN.md §7, backlog 2.2.4).

A ``needs_approval`` decision opens one approval, bound to the request's payload hash. A
person with the required permission who did not make the request approves or rejects it
before it expires (48 hours). The request may then execute only the content that was
approved: a caller that holds different content when it asks to execute voids the approval,
and the action needs a new request.

The gateway's decision stays as recorded in ``action_request`` (append-only); execution
tokens check the approval as well when they are issued and when they are redeemed.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts import service as alerts
from mos.audit import service as audit
from mos.budget import ledger
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, forbidden, not_found
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionExecution, ActionRequest, Approval
from mos.iam import service as iam
from mos.outbox import service as outbox

APPROVAL_TTL = timedelta(hours=48)
# Policy rules (2.4.4) may ask for a stricter permission per rule; v1 has one.
REQUIRED_PERMISSION = "approvals.decide"
# What the API shows: a pending approval past its expiry can no longer be decided.
VIEW_STATUSES = ("pending", "approved", "rejected", "expired", "void")
# How many low-risk approvals one person may approve in one go.
BULK_MAX = 20


def _now() -> datetime:
    return datetime.now(UTC)


def effective_status(row: Approval, now: datetime | None = None) -> str:
    if row.status == "pending" and row.expires_at <= (now or _now()):
        return "expired"
    return row.status


def with_status(status: str, now: datetime) -> ColumnElement[bool]:
    """A filter on the status the API shows (see ``effective_status``)."""
    overdue = and_(Approval.status == "pending", Approval.expires_at <= now)
    if status == "pending":
        return and_(Approval.status == "pending", Approval.expires_at > now)
    if status == "expired":
        return or_(Approval.status == "expired", overdue)
    return Approval.status == status


@dataclass(frozen=True)
class Waiting:
    """Approvals of a brand still open now: how many, and the first ``limit`` by expiry."""

    total: int
    first: list[tuple[Approval, ActionRequest]]


async def waiting(
    session: AsyncSession, brand_id: UUID, now: datetime, *, limit: int = 20
) -> Waiting:
    open_now = with_status("pending", now)
    total = await session.scalar(
        select(func.count()).select_from(Approval).where(Approval.brand_id == brand_id, open_now)
    )
    rows = await session.execute(
        select(Approval, ActionRequest)
        .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
        .where(Approval.brand_id == brand_id, open_now)
        .order_by(Approval.expires_at, Approval.id)
        .limit(limit)
    )
    return Waiting(total or 0, [(a, r) for a, r in rows.all()])


def _instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def deadline(request: ActionRequest, now: datetime) -> datetime:
    """When the approval for this request expires: 48 hours after it is asked, but

    - one for something scheduled (a post, whose time is in the target's ``scheduled_at``)
      stays open until that time when it is further away, so it is not held days early
      (finding t1-04); an action that spends keeps the 48 hours its budget hold lasts;
    - one that must be sent by a time (a WhatsApp reply, ``send_by``: the 24-hour window
      after the customer's last message) closes then if that comes first (finding t3-02)."""
    target = request.target_ref or {}
    expires = now + APPROVAL_TTL
    action = ACTION_TYPES.get(request.action_type)
    scheduled = _instant(target.get("scheduled_at"))
    if scheduled is not None and not (action is not None and action.spends):
        expires = max(expires, scheduled)
    send_by = _instant(target.get("send_by"))
    if send_by is not None:
        expires = min(expires, send_by)
    return expires


async def open_for(
    session: AsyncSession, ctx: OrgContext, request: ActionRequest, *, now: datetime | None = None
) -> Approval:
    """Open the approval for a ``needs_approval`` decision, in the decision's transaction."""
    if request.decision != "needs_approval":
        raise ValueError("only needs_approval decisions open approvals")
    row = Approval(
        organization_id=ctx.org_id,
        brand_id=request.brand_id,
        action_request_id=request.id,
        required_permission=REQUIRED_PERMISSION,
        payload_hash=request.payload_hash,
        status="pending",
        expires_at=deadline(request, now or _now()),
    )
    session.add(row)
    await session.flush()
    data = {
        "action_request_id": str(request.id),
        "action_type": request.action_type,
        "expires_at": row.expires_at.isoformat(),
    }
    await audit.record(session, ctx, "governance.approval.requested", "approval", row.id, data)
    await outbox.emit(
        session,
        ctx,
        "governance.approval.requested",
        "approval",
        row.id,
        {**data, "workflow_id": request.workflow_id},
        brand_id=request.brand_id,
    )
    # Everyone who may decide it, but not whoever asked (creator is not reviewer).
    page = f"/o/{ctx.org_id}/b/{request.brand_id}/approvals" if request.brand_id else "/"
    await alerts.notify_permission(
        session,
        ctx,
        REQUIRED_PERMISSION,
        kind="approval_waiting",
        title="An approval is waiting for you",
        body=f"Waiting for your decision: {action_label(request.action_type)}.",
        link_path=page,
        source_key=f"approval:{row.id}",
        brand_id=request.brand_id,
    )
    return row


# What each action does, verb first, as the web names them (apps/web/lib/names.ts
# ACTION_NAMES, kept equal by tests/test_action_names_match_web.py): an alert or a digest a
# person reads names the kind in these words.
ACTION_NAMES: dict[str, str] = {
    "content.publish": "Publish content",
    "content.edit_published": "Edit published content",
    "content.delete": "Delete published content",
    "content.listing_post": "Post an offer or update on Google",
    "content.listing_hours": "Change opening hours on Google",
    "content.listing_photo": "Add a photo on Google",
    "community.reply": "Reply to a comment",
    "community.message_reply": "Reply to a private message",
    "community.hide_comment": "Hide a comment",
    "community.review_reply": "Reply to a review",
    "community.external_reply": "Reply in an outside community",
    "email.send": "Send an email campaign",
    "email.test_send": "Send a test email to yourself",
    "email.approval_digest": "Email the list of approvals waiting",
    "whatsapp.approval_digest": "Send the list of approvals waiting on WhatsApp",
    "email.daily_grow": "Email The Daily Grow, the morning page",
    "whatsapp.broadcast": "Send a WhatsApp broadcast",
    "whatsapp.template_submit": "Submit a WhatsApp template for Meta's review",
    "whatsapp.reply": "Reply on WhatsApp",
    "website.content_update": "Change a website page",
    "website.publish_new_page": "Publish a new website page",
    "website.sitemap_submit": "Send your sitemap to search engines",
    "website.indexnow_notify": "Tell search engines about a page",
    "ads.create_campaign": "Launch an ad campaign",
    "ads.pause": "Pause ads",
    "ads.resume": "Restart paused ads",
    "ads.budget_change": "Change an ad budget",
    "ads.creative_swap": "Change an ad's picture or words",
    "ads.audience_change": "Change who an ad reaches",
    "experiment.start": "Start a test",
    "strategy.revise": "Revise the strategy",
    "calendar.revise_future": "Change planned calendar entries",
    "calendar.plan_month": "Plan a month of content",
    "integration.connect": "Connect an account",
    "integration.revoke": "Disconnect an account",
    "integration.crm_sync": "Sync contacts with your CRM",
}


def action_label(action_type: str) -> str:
    """The action type in words ("Publish content"); an alert names only the kind. One not
    named above reads as its key in words ("Content publish")."""
    named = ACTION_NAMES.get(action_type)
    if named is not None:
        return named
    words = action_type.replace(".", " ").replace("_", " ")
    return words[:1].upper() + words[1:]


async def for_request(
    session: AsyncSession, request_id: UUID, *, lock: bool = False
) -> Approval | None:
    query = select(Approval).where(Approval.action_request_id == request_id)
    if lock:
        # Read again under the lock, so an approval already in the session is not stale.
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


def refusal(
    request: ActionRequest, approval: Approval | None, now: datetime | None = None
) -> ProblemError | None:
    """Why the decided request may not execute now, or None when it may.

    ``allow`` may execute. ``needs_approval`` may execute once a person approved exactly
    this payload. ``deny`` never executes.
    """
    if request.decision == "allow":
        return None
    if request.decision != "needs_approval" or approval is None:
        return ProblemError(409, "not_allowed", f"the gateway decided {request.decision}")
    if approval.action_request_id != request.id or approval.payload_hash != request.payload_hash:
        return ProblemError(409, "not_allowed", "the approval is for another action")
    status = effective_status(approval, now)
    if status == "pending":
        return ProblemError(409, "approval_pending", "waiting for a person to approve it")
    if status != "approved":
        return ProblemError(409, f"approval_{status}", f"the approval is {status}")
    return None


@dataclass(frozen=True)
class Authorized:
    request: ActionRequest
    approval: Approval | None


async def authorize(
    session: AsyncSession,
    ctx: OrgContext,
    request_id: UUID,
    current_hash: str,
    *,
    now: datetime | None = None,
) -> Authorized | ProblemError:
    """Whether a decided request may execute the content the caller holds now.

    ``current_hash`` is ``service.payload_hash`` of that content, computed from the caller's
    own copy. Content that differs from the decision is refused, and an open or approved
    approval for it is voided. The error is returned rather than raised so the caller can
    commit the void before raising it.
    """
    request = await session.get(ActionRequest, request_id)
    if request is None:
        return not_found("action request")
    approval = await for_request(session, request.id, lock=True)
    if current_hash != request.payload_hash:
        if approval is not None and effective_status(approval, now) in ("pending", "approved"):
            await _close(
                session,
                ctx,
                approval,
                "void",
                comment="The content changed after the request; a new request is needed.",
                now=now,
            )
        return ProblemError(
            409,
            "payload_changed",
            "the content differs from what the gateway decided; submit a new request",
            {"action_request_id": str(request.id)},
        )
    return refusal(request, approval, now) or Authorized(request, approval)


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    approval_id: UUID,
    *,
    approve: bool,
    comment: str | None = None,
    brand_id: UUID | None = None,
    self_approve: bool = False,
    now: datetime | None = None,
) -> Approval:
    """A person approves or rejects. Repeating the same decision returns it unchanged.

    The person who asked for the action may not approve it (CLAUDE.md constraint 12), except
    with ``self_approve`` when no other active member who can see the brand holds the
    required permission (ADR-030): a one-person team can then approve its own work, and the
    decision is recorded as self-approved. Turning down one's own request is always allowed:
    it withdraws the request (status ``rejected``, decided by the asker, audited with
    ``withdrawn``), so nothing goes ahead.

    A request that is no longer waiting answers ``approval_expired`` or ``approval_void``
    when it closed by itself, and ``already_decided`` only when a person decided it."""
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "forbidden", "only people decide approvals")
    row = await _locked(session, approval_id)
    hidden = row is not None and (
        (brand_id is not None and row.brand_id != brand_id)
        or (ctx.brand_ids is not None and row.brand_id not in ctx.brand_ids)
    )
    if row is None or hidden:
        raise not_found("approval")
    request = await session.get(ActionRequest, row.action_request_id)
    assert request is not None  # noqa: S101 (foreign key)
    own = is_own(request, ctx.user_id)
    # The asker may always withdraw their own request, even without the permission to
    # decide others' (a marketer's); anything else needs the request's permission.
    if not (own and not approve) and row.required_permission not in ctx.permissions:
        raise forbidden(row.required_permission)
    # Creator is not the final reviewer (CLAUDE.md constraint 12), unless nobody else can be.
    if own and approve and not self_approve:
        raise ProblemError(
            403,
            "requester_cannot_approve",
            "you asked for this action",
            {"only_approver": not await _someone_else_decides(session, row, ctx.user_id)},
        )
    if own and approve and await _someone_else_decides(session, row, ctx.user_id):
        raise ProblemError(
            403,
            "other_approver_exists",
            "someone else on the team can approve this, so they decide it",
        )
    wanted = "approved" if approve else "rejected"
    if row.status != "pending":
        if row.status == wanted and row.decided_by == ctx.user_id:
            return row
        if row.status == "expired":
            raise ProblemError(
                409, "approval_expired", "this approval expired; it needs a new request"
            )
        if row.status == "void":
            raise ProblemError(
                409,
                "approval_void",
                "this approval is no longer valid because the content changed; it needs a new"
                " request",
            )
        raise ProblemError(409, "already_decided", f"this approval is {row.status}")
    if effective_status(row, now) == "expired":
        raise ProblemError(409, "approval_expired", "this approval expired; it needs a new request")
    if not approve and not (comment and comment.strip()):
        raise ProblemError(422, "validation_failed", "a rejection needs a reason")
    await _close(
        session, ctx, row, wanted, comment=comment, decided_by=ctx.user_id, own=own, now=now
    )
    return row


def is_own(request: ActionRequest, user_id: UUID | None) -> bool:
    """Whether ``user_id`` is the person who asked for the action."""
    return (
        user_id is not None
        and request.requester_type == "user"
        and request.requester_ref == str(user_id)
    )


def closed_text(request: ActionRequest, row: Approval | None) -> str:
    """Why an action that waited for an approval will not go ahead, in plain words: a
    withdrawal by the person who asked is not called a rejection."""
    status = effective_status(row) if row is not None else "missing"
    if row is not None and status == "rejected":
        if is_own(request, row.decided_by):
            return "Withdrawn by the person who asked, so it was not sent."
        note = f": {row.comment.strip()}" if row.comment and row.comment.strip() else ""
        return f"Rejected in Approvals{note}. It was not sent."
    if status == "expired":
        return "The approval expired before anyone decided, so it was not sent."
    if status == "void":
        return "The approval no longer applies because what it would send changed. It was not sent."
    return f"The approval was {status}, so it was not sent."


def self_approved(row: Approval, request: ActionRequest) -> bool:
    """Approved by the person who asked for it, which only the one-person exception allows."""
    return row.status == "approved" and is_own(request, row.decided_by)


async def _someone_else_decides(session: AsyncSession, row: Approval, user_id: UUID) -> bool:
    return await iam.someone_else_holds(
        session, row.organization_id, row.brand_id, row.required_permission, besides=user_id
    )


async def may_self_approve(
    session: AsyncSession, ctx: OrgContext, row: Approval, request: ActionRequest
) -> bool:
    """Whether the caller may approve this waiting request of their own (ADR-030)."""
    return (
        ctx.actor_type == "user"
        and ctx.user_id is not None
        and row.status == "pending"
        and row.required_permission in ctx.permissions
        and is_own(request, ctx.user_id)
        and not await _someone_else_decides(session, row, ctx.user_id)
    )


def low_risk(request: ActionRequest) -> bool:
    """Whether the request may be approved together with others (AUTONOMY_POLICY.md §9).

    A rule in code, from the catalogue and the gateway's own reasons: the action moves no
    money (not financial, no spend, no estimated cost), is not one the catalogue keeps from
    ever being routine, and waits only because of the autonomy level, so no policy rule and
    no budget asked for a person. Anything else is decided one at a time.
    """
    action = ACTION_TYPES.get(request.action_type)
    if action is None or action.financial or action.spends:
        return False
    if action.never_routine or action.always_human:
        return False
    if request.estimated_cost_minor:
        return False
    return bool(request.reasons) and all(r.get("step") == "autonomy" for r in request.reasons)


async def approve_many(
    session: AsyncSession,
    ctx: OrgContext,
    approval_ids: list[UUID],
    *,
    brand_id: UUID,
    now: datetime | None = None,
) -> list[Approval]:
    """A person approves several low-risk approvals of one brand, all or none.

    Each is decided by ``decide``, so every rule of a single decision holds (permission,
    creator is not reviewer, expiry, the brand), and each leaves its own audit and outbox
    events. One that is not low-risk, or that fails any of those rules, refuses the whole
    call and names it.

    Every row is locked, in id order, before the first decision writes anything. The audit
    chain takes one lock per organization (``audit.record``) that is held to commit; were a
    row locked after it, a person deciding that row on its own (row lock, then the audit
    lock) would deadlock with this call. Locked up front, the two wait for each other in one
    order: whoever is second sees the first one's decision and is told ``already_decided``.
    """
    ids = sorted(set(approval_ids))
    if not ids or len(ids) != len(approval_ids):
        raise ProblemError(422, "validation_failed", "name each approval once, at least one")
    if len(ids) > BULK_MAX:
        raise ProblemError(422, "validation_failed", f"at most {BULK_MAX} approvals at once")
    (
        await session.scalars(
            select(Approval)
            .where(Approval.id.in_(ids))
            .order_by(Approval.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    decided: list[Approval] = []
    for approval_id in ids:
        row = await session.get(Approval, approval_id)
        request = await session.get(ActionRequest, row.action_request_id) if row else None
        # One this person cannot see is "not found" in ``decide``, before any other answer.
        seen = row is not None and row.brand_id == brand_id and request is not None
        if seen and request is not None and not low_risk(request):
            raise ProblemError(
                422,
                "not_low_risk",
                "this request is decided on its own, not with others",
                {"approval_id": str(approval_id)},
            )
        try:
            decided.append(
                await decide(session, ctx, approval_id, approve=True, brand_id=brand_id, now=now)
            )
        except ProblemError as problem:
            detail = problem.detail if isinstance(problem.detail, dict) else {}
            raise ProblemError(
                problem.status,
                problem.code,
                problem.title,
                {**detail, "approval_id": str(approval_id)},
            ) from problem
    await audit.record(
        session,
        ctx,
        "governance.approval.approved_together",
        "brand",
        brand_id,
        {"approval_ids": [str(i) for i in ids]},
    )
    return decided


async def expire(
    session: AsyncSession, ctx: OrgContext, approval_id: UUID, *, now: datetime | None = None
) -> Approval | None:
    """Mark an overdue pending approval expired (the approval timer calls this). Returns the
    approval, unchanged when it was decided first; None when it does not exist."""
    row = await _locked(session, approval_id)
    if row is None:
        return None
    if row.status == "pending" and effective_status(row, now) == "expired":
        await _close(session, ctx, row, "expired", comment=None, now=now)
    return row


async def _locked(session: AsyncSession, approval_id: UUID) -> Approval | None:
    """The approval, locked and read again from the database once the lock is held.

    ``populate_existing`` matters: an approval this session already loaded (approving
    several at once reads each one first) would otherwise keep the status it had before
    the lock, and a decision another person committed meanwhile would be overwritten."""
    return await session.get(Approval, approval_id, with_for_update=True, populate_existing=True)


async def _close(
    session: AsyncSession,
    ctx: OrgContext,
    row: Approval,
    status: str,
    *,
    comment: str | None,
    decided_by: UUID | None = None,
    own: bool = False,
    now: datetime | None = None,
) -> None:
    row.status = status
    row.decided_by = decided_by
    row.decided_at = now or _now()
    row.comment = comment
    await session.flush()
    if status in ("rejected", "expired"):
        # What a spend held while it waited is free again (backlog 7.1.2).
        # The asker turning their own request down is a withdrawal, said so on the hold.
        reason = "withdrawn" if own and status == "rejected" else status
        await ledger.release(session, row.action_request_id, reason, row.decided_at)
    data: dict[str, str | bool] = {
        "action_request_id": str(row.action_request_id),
        "status": status,
    }
    if own and status == "approved":
        # The one-person exception to constraint 12 (ADR-030): kept visible in the history.
        data["self_approved"] = True
    elif own:
        # The asker turned their own request down: a withdrawal, not a review.
        data["withdrawn"] = True
    await audit.record(session, ctx, f"governance.approval.{status}", "approval", row.id, data)
    # Nobody is waiting for a decision any more: the approvers' "waiting" alerts are cleared
    # (finding t3-05), and, when it ran out, the person who asked is told.
    await alerts.clear(session, ctx, f"approval:{row.id}")
    # The relay also tells the workflow that waits on this request to read it now, so an
    # approved reply, broadcast, paid campaign launch or ad decision goes at once instead of
    # at its next poll: the action type, the payload's record ids and the request's target
    # name that workflow (no content, no addresses).
    event: dict[str, object] = dict(data)
    asked = await session.get(ActionRequest, row.action_request_id)
    if asked is not None:
        event["action_type"] = asked.action_type
        refs = {
            k: v
            for k, v in (asked.payload or {}).items()
            if k.endswith("_id") and isinstance(v, str)
        }
        event["target_ref"] = dict(asked.target_ref or {})
        # A post names its publication in the request's target, not its payload.
        publication = (asked.target_ref or {}).get("publication_id")
        if isinstance(publication, str):
            refs["publication_id"] = publication
        event["refs"] = refs
    await outbox.emit(
        session,
        ctx,
        "governance.approval.decided",
        "approval",
        row.id,
        event,
        brand_id=row.brand_id,
    )
    if status == "expired" and asked is not None:
        await _tell_expired(session, ctx, row, asked)


async def _tell_expired(
    session: AsyncSession, ctx: OrgContext, row: Approval, request: ActionRequest
) -> None:
    """The person who asked learns that nobody approved it in time, so it was held."""
    if request.requester_type != "user":
        return
    try:
        asker = UUID(request.requester_ref)
    except ValueError:
        return
    base = f"/o/{row.organization_id}/b/{row.brand_id}" if row.brand_id else ""
    await alerts.notify(
        session,
        ctx,
        users=[asker],
        kind="approval_waiting",
        title="Nobody approved it in time",
        body=(
            "Your post was held: nobody approved it before the approval ran out. Pick a new "
            "time to ask again."
            if request.action_type == "content.publish"
            else f"{action_label(request.action_type)}: nobody approved it before it ran out, "
            "so it was not sent. Ask again when you are ready."
        ),
        link_path=f"{base}/approvals?status=expired" if base else "/",
        source_key=f"approval:{row.id}:expired",
        brand_id=row.brand_id,
    )


# --- what became of an approved request ------------------------------------------------

OUTCOME_STATES = ("waiting", "running", "done", "done_unverified", "failed", "unknown")


@dataclass(frozen=True)
class Outcome:
    """What became of an approved request, from its executions (one, or one per batch).

    ``done`` only when every execution succeeded and the platform confirmed each one
    (published means verified); a success the platform has not confirmed is
    ``done_unverified``. No execution yet is ``waiting``, never a success.
    """

    state: str
    finished_at: datetime | None
    platform_ref: str | None
    detail: str | None


def outcome_of(executions: list[ActionExecution]) -> Outcome:
    if not executions:
        return Outcome("waiting", None, None, None)
    rows = sorted(executions, key=lambda e: (e.batch, e.started_at))
    last = rows[-1]
    finished = max((e.finished_at for e in rows if e.finished_at is not None), default=None)
    by_status = {
        status: [e for e in rows if e.status == status] for status in ("failed", "unknown")
    }
    if any(e.status == "executing" for e in rows):
        return Outcome("running", None, last.platform_ref, None)
    if by_status["failed"]:
        return Outcome("failed", finished, last.platform_ref, by_status["failed"][-1].error)
    if by_status["unknown"]:
        return Outcome("unknown", finished, last.platform_ref, by_status["unknown"][-1].error)
    if all(e.verified for e in rows):
        return Outcome("done", finished, last.platform_ref, last.verification_detail)
    unverified = next(e for e in rows if not e.verified)
    return Outcome("done_unverified", finished, last.platform_ref, unverified.verification_detail)


async def outcomes(session: AsyncSession, request_ids: list[UUID]) -> dict[UUID, Outcome]:
    """The outcome of each request, in one read (the session is already tenant-scoped)."""
    found: dict[UUID, list[ActionExecution]] = {request_id: [] for request_id in request_ids}
    if request_ids:
        rows = await session.scalars(
            select(ActionExecution)
            .where(ActionExecution.action_request_id.in_(request_ids))
            .order_by(ActionExecution.batch, ActionExecution.started_at, ActionExecution.id)
        )
        for row in rows:
            found[row.action_request_id].append(row)
    return {request_id: outcome_of(rows) for request_id, rows in found.items()}


def picture_of(payload: dict[str, Any]) -> UUID | None:
    """The first picture of what a request would post (``payload.media``, as publishing
    asks it: asset version ids with their file type), for a thumbnail. None when it has no
    picture: a video, a text, or a request that posts nothing."""
    media = payload.get("media")
    if not isinstance(media, list):
        return None
    for item in media:
        if not isinstance(item, dict):
            continue
        mime, version = item.get("mime"), item.get("asset_version_id")
        if isinstance(mime, str) and mime.startswith("image/") and isinstance(version, str):
            try:
                return UUID(version)
            except ValueError:
                continue
    return None
