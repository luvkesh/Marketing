"""Deciding on content you wrote yourself (CLAUDE.md constraint 12, ADR-030).

The person who wrote a version, or sent it on, does not approve or reject it. The one
exception is a one-person team: when no other active member who can see the brand may
approve content, the writer may approve their own version with a tick that says so, and the
decision is recorded as self-approved. Rejecting stays with someone else; the writer can
take their version back to draft instead. Plain code over memberships and roles, never a
model.
"""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.iam import service as iam

# The permission that approves content (MOVES in briefs, master and adaptations).
APPROVE = "content.approve"
DECIDED = frozenset({"approved", "superseded"})


def involved(ctx: OrgContext, people: Iterable[UUID | None]) -> bool:
    """Whether the caller wrote the version or sent it on."""
    return ctx.actor_id is not None and ctx.actor_id in set(people)


async def nobody_else(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    """Whether no other active member who can see the brand may approve content."""
    return ctx.user_id is not None and not await iam.someone_else_holds(
        session, ctx.org_id, brand_id, APPROVE, besides=ctx.user_id
    )


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    own: bool,
    target: str,
    self_approve: bool,
    refusal: str,
) -> bool:
    """Refuses the writer's own decision unless it is the one-person exception; True when
    the decision is a self-approval (to be recorded as one)."""
    if not own:
        return False
    alone = await nobody_else(session, ctx, brand_id)
    if target != "approved" or not self_approve:
        raise ProblemError(403, "creator_cannot_approve", refusal, {"only_approver": alone})
    if not alone:
        raise ProblemError(
            403,
            "other_approver_exists",
            "someone else on the team can approve this, so they decide it",
        )
    return True


def self_approved(status: str, decided_by: UUID | None, people: Iterable[UUID | None]) -> bool:
    """Decided by one of the people who wrote or sent it, which only the exception allows."""
    return status in DECIDED and decided_by is not None and decided_by in set(people)


def may_self_approve(
    ctx: OrgContext, *, alone: bool, status: str, waiting: str, people: Iterable[UUID | None]
) -> bool:
    """Whether the caller may approve this waiting version of their own (ADR-030); ``alone``
    is ``nobody_else`` for the brand, read once per request."""
    return (
        alone
        and ctx.actor_type == "user"
        and status == waiting
        and APPROVE in ctx.permissions
        and involved(ctx, people)
    )
