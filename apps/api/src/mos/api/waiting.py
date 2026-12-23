"""What waits for a person on a brand, as one count for the top bar (W-perf: one request per
brand page in place of eight or more).

It counts what the web's ``readWaiting`` + ``waitingBadge`` (apps/web/lib/waiting.ts) count
from the list endpoints, with the same services and the same rules, so the badge and Home
say the same:

- requests waiting for approval (the newest ``WAITING_LIMIT``, as ``GET /approvals?status=
  pending&limit=100`` reads them) whose permission the person holds, not their own unless
  they may approve it themselves as the only approver (ADR-030; lib/approvals ``decidableBy``);
- statements sent for approval they may decide or self-approve (lib/home ``waitingStatements``);
- Studio drafts whose checks passed and that they may decide, strategies and month plans they
  may decide (``/waiting-decisions``), and posts waiting to be put up by hand for someone who
  may post them (lib/studio-review);
- website changes in review whose checks passed, not written by them, for someone who may
  approve content (lib/sites ``reviewsWaiting``).

Someone who may decide nothing (no ``approvals.decide``, ``claims.approve`` or
``content.approve``) and has no planning item or hand post waiting gets ``decides`` false:
no badge. Read only: nothing is written, so nothing is audited.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.brand import service as brand_svc
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext
from mos.governance import approvals
from mos.governance.models import ActionRequest, Approval
from mos.publishing import service as publications
from mos.website import changes as site_changes

# The most waiting requests read; more shows "99+" (``full``). The web's WAITING_LIMIT.
WAITING_LIMIT = 100

# Whoever holds one of these may decide something that waits (lib/approvals decidesAnything).
DECIDES = ("approvals.decide", "claims.approve", "content.approve")
STUDIO_KINDS = frozenset({"brief", "master_content", "channel_adaptation"})
PLANNING_KINDS = frozenset({"strategy", "month_kit"})


@dataclass(frozen=True)
class Decision:
    """A row of ``/waiting-decisions`` as far as counting goes."""

    kind: str
    you_may_decide: bool


@dataclass(frozen=True)
class WaitingCount:
    decides: bool
    approvals: int
    statements: int
    drafts: int
    changes: int
    full: bool

    @property
    def total(self) -> int:
        return self.approvals + self.statements + self.drafts + self.changes


NOTHING = WaitingCount(False, 0, 0, 0, 0, False)


async def count(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, decisions: Iterable[Decision]
) -> WaitingCount:
    """What waits for the caller on the brand; ``decisions`` is ``/waiting-decisions``."""
    perms = ctx.permissions
    rows = list(decisions)
    approver = any(p in perms for p in DECIDES)
    planning = sum(1 for d in rows if d.kind in PLANNING_KINDS and d.you_may_decide)
    hand_posts = await _hand_posts(session, ctx, brand_id)
    if not approver and planning == 0 and hand_posts == 0:
        return NOTHING
    decidable, full = await _approvals(session, ctx, brand_id)
    studio = sum(1 for d in rows if d.kind in STUDIO_KINDS and d.you_may_decide) if approver else 0
    return WaitingCount(
        decides=True,
        approvals=decidable,
        statements=await _statements(session, ctx, brand_id) if approver else 0,
        drafts=studio + planning + hand_posts,
        changes=await _changes(session, ctx, brand_id) if approver else 0,
        full=full,
    )


async def _approvals(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> tuple[int, bool]:
    """The waiting requests the caller may decide among the newest ``WAITING_LIMIT``, and
    whether the limit was reached (there may be more)."""
    now = datetime.now(UTC)
    pending = (
        (
            await session.execute(
                select(Approval, ActionRequest)
                .join(ActionRequest, ActionRequest.id == Approval.action_request_id)
                .where(Approval.brand_id == brand_id, approvals.with_status("pending", now))
                .order_by(Approval.created_at.desc(), Approval.id.desc())
                .limit(WAITING_LIMIT)
            )
        )
        .tuples()
        .all()
    )
    decidable = 0
    for row, request in pending:
        if approvals.is_own(request, ctx.user_id):
            decidable += await approvals.may_self_approve(session, ctx, row, request)
        else:
            decidable += row.required_permission in ctx.permissions
    return decidable, len(pending) >= WAITING_LIMIT


async def _statements(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> int:
    """Statements sent for approval the caller may decide, or approve as their own (ADR-030).
    The statement list needs ``company.read``; without it there is nothing to count."""
    if "company.read" not in ctx.permissions:
        return 0
    claims = list(
        await session.scalars(
            select(ApprovedClaim).where(
                ApprovedClaim.brand_id == brand_id, ApprovedClaim.status == "pending_approval"
            )
        )
    )
    rules = await brand_svc.claim_decisions(session, ctx, brand_id, claims)
    return sum(1 for c in claims if rules[c.id][0] or rules[c.id][1])


async def _hand_posts(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> int:
    """Posts waiting for a person to put them up by hand, for someone who may post them;
    among the posts the publication list shows (its newest 200)."""
    if "actions.execute" not in ctx.permissions:
        return 0
    rows = await publications.listed(session, brand_id)
    return sum(1 for p in rows if p.status == "awaiting_person")


async def _changes(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> int:
    """Website changes in review whose checks passed and that the caller did not write, for
    someone who may approve content."""
    if "content.approve" not in ctx.permissions:
        return 0
    me = ctx.user_id
    return sum(
        1
        for c in await site_changes.in_review(session, brand_id)
        if (c.qa or {}).get("outcome") == "passed" and (me is None or c.created_by != me)
    )
