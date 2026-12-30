"""Deciding on content you wrote yourself (CLAUDE.md constraint 12, ADR-030, ADR-047).

Who may approve their own brief, main version or post follows their role (owner
2026-12-30: "A super Admin can do anything. However if a sub user/ team member has rights
only to ask, or the organisation has been set up in a way, then they need another
approver"):

- a Super Admin may;
- a member whose role holds the approve right may, unless the business asks for a second
  person (``Organization.second_approver``);
- with that set, only when no other active member who can see the brand may approve
  content (ADR-030's one-person team);
- a role without the approve right never approves, and agents never approve their own work.

Approving your own always takes a tick that says so, and is recorded as self-approved.
Rejecting stays with someone else; the writer can take their version back to draft instead.
Plain code over memberships and roles, never a model.
"""

from collections.abc import Iterable
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.iam import service as iam
from mos.tenancy.models import Organization

# The permission that approves content (MOVES in briefs, master and adaptations).
APPROVE = "content.approve"
DECIDED = frozenset({"approved", "superseded"})
# The Super Admin role (``iam.permissions``), who may approve their own work everywhere.
SUPER_ADMIN = "owner"
SECOND_APPROVER: Final = "your business asks for a second person to approve this, so they decide it"


def involved(ctx: OrgContext, people: Iterable[UUID | None]) -> bool:
    """Whether the caller wrote the version or sent it on."""
    return ctx.actor_id is not None and ctx.actor_id in set(people)


async def nobody_else(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    """Whether no other active member who can see the brand may approve content."""
    return ctx.user_id is not None and not await iam.someone_else_holds(
        session, ctx.org_id, brand_id, APPROVE, besides=ctx.user_id
    )


async def second_approver(session: AsyncSession, org_id: UUID) -> bool:
    """Whether the business asks for someone other than the writer to approve content."""
    return bool(
        await session.scalar(select(Organization.second_approver).where(Organization.id == org_id))
    )


async def may_approve_own(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    """Whether the caller may approve content of their own for the brand (see the module
    docstring), read once per request."""
    if ctx.actor_type != "user" or ctx.user_id is None or APPROVE not in ctx.permissions:
        return False
    if ctx.role == SUPER_ADMIN or not await second_approver(session, ctx.org_id):
        return True
    return await nobody_else(session, ctx, brand_id)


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
    """Refuses the writer's own decision unless their role allows it (see the module
    docstring); True when the decision is a self-approval (to be recorded as one)."""
    if not own:
        return False
    allowed = await may_approve_own(session, ctx, brand_id)
    if target != "approved" or not self_approve:
        raise ProblemError(403, "creator_cannot_approve", refusal, {"only_approver": allowed})
    if not allowed:
        raise ProblemError(403, "other_approver_exists", SECOND_APPROVER)
    return True


def self_approved(status: str, decided_by: UUID | None, people: Iterable[UUID | None]) -> bool:
    """Decided by one of the people who wrote or sent it, which only the exception allows."""
    return status in DECIDED and decided_by is not None and decided_by in set(people)


def may_self_approve(
    ctx: OrgContext, *, alone: bool, status: str, waiting: str, people: Iterable[UUID | None]
) -> bool:
    """Whether the caller may approve this waiting version of their own (ADR-030, ADR-047);
    ``alone`` is ``may_approve_own`` for the brand, read once per request."""
    return (
        alone
        and ctx.actor_type == "user"
        and status == waiting
        and APPROVE in ctx.permissions
        and involved(ctx, people)
    )
