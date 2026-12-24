"""Marketing strategy versions: write, review, approve, supersede (backlog 3.4.1).

Who may do what is decided here, in code (CLAUDE.md constraint 3):

- ``planning.write`` writes drafts, edits them and sends them for review (draft → in_review),
  and may take a version back from review (in_review → draft).
- ``strategy.approve`` approves (in_review → approved), or sends a version back to draft with
  a note. Only a person approves, and never the person who wrote the version (constraint 12),
  with the one exception of ADR-030: when no other active member who can see the brand may
  approve strategies, the writer may approve their own version with an explicit tick
  (``self_approve``), and the approval is recorded as self-approved. Agents never get it.
- Approving supersedes the brand's approved version for the same period. Approved and
  superseded versions never change; the database refuses it (migration 0041).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.iam import service as iam
from mos.objectives.models import BusinessObjective
from mos.planning.models import MarketingStrategy
from mos.research.service import org_realm

MAX_PILLARS = 8
MAX_OBJECTIVES = 20
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
# (from, to) → the permission it needs.
# The permission that approves a strategy.
APPROVE = "strategy.approve"
MOVES: dict[tuple[str, str], str] = {
    ("draft", "in_review"): "planning.write",
    ("in_review", "draft"): "planning.write|strategy.approve",
    ("in_review", "approved"): "strategy.approve",
}


@dataclass(frozen=True)
class Pillar:
    key: str
    name: str
    description: str | None = None
    mix_target_pct: int | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "description": self.description,
            "mix_target_pct": self.mix_target_pct,
        }


def check_pillars(pillars: Sequence[Pillar]) -> list[dict[str, Any]]:
    """Content pillars: unique keys; a mix target on every pillar or none, totalling 100%."""
    if len(pillars) > MAX_PILLARS:
        raise ProblemError(422, "too_many_pillars", f"at most {MAX_PILLARS} pillars")
    keys = [p.key for p in pillars]
    if len(set(keys)) != len(keys):
        raise ProblemError(422, "duplicate_pillar", "each pillar key may be used once")
    bad = [k for k in keys if not KEY.match(k)]
    if bad:
        raise ProblemError(
            422,
            "invalid_pillar_key",
            "pillar keys are lower_snake_case, for example travel_tips",
            bad,
        )
    targets = [p.mix_target_pct for p in pillars]
    given = [t for t in targets if t is not None]
    if given and len(given) != len(targets):
        raise ProblemError(
            422, "pillar_mix_incomplete", "give a mix target for every pillar, or for none"
        )
    if given and sum(given) != 100:
        raise ProblemError(
            422,
            "pillar_mix_total",
            "the pillars' mix targets must add up to 100%",
            {"total": sum(given)},
        )
    return [p.as_json() for p in pillars]


async def _check_objectives(
    session: AsyncSession, brand_id: UUID, objective_ids: Sequence[UUID]
) -> list[UUID]:
    if len(set(objective_ids)) != len(objective_ids):
        raise ProblemError(422, "duplicate_link", "each objective may be linked once")
    if len(objective_ids) > MAX_OBJECTIVES:
        raise ProblemError(422, "too_many_links", f"at most {MAX_OBJECTIVES} objectives")
    if not objective_ids:
        return []
    found = set(
        await session.scalars(
            select(BusinessObjective.id).where(
                BusinessObjective.id.in_(objective_ids), BusinessObjective.brand_id == brand_id
            )
        )
    )
    missing = [str(i) for i in objective_ids if i not in found]
    if missing:
        raise ProblemError(422, "objective_not_found", "unknown objective for this brand", missing)
    return list(objective_ids)


def _check_period(start: date, end: date) -> None:
    # One day (start == end) is a period too, as for every other dated record.
    if end < start:
        raise ProblemError(422, "invalid_period", "the period cannot end before it starts")


async def get(session: AsyncSession, brand_id: UUID, strategy_id: UUID) -> MarketingStrategy:
    strategy = await session.get(MarketingStrategy, strategy_id)
    if strategy is None or strategy.brand_id != brand_id:
        raise not_found("strategy")
    return strategy


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    period_start: date,
    period_end: date,
    title: str,
    summary: str,
    pillars: Sequence[Pillar],
    objective_ids: Sequence[UUID],
    based_on_id: UUID | None,
) -> MarketingStrategy:
    """A new draft version for the period. Refused while another version of the same period
    is being written or reviewed."""
    _check_period(period_start, period_end)
    pillar_json = check_pillars(pillars)
    objectives = await _check_objectives(session, brand_id, objective_ids)
    if based_on_id is not None:
        await get(session, brand_id, based_on_id)
    # Serialize version numbers per brand.
    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(str(brand_id), 0)))
    )
    open_version = await session.scalar(
        select(MarketingStrategy.id).where(
            MarketingStrategy.brand_id == brand_id,
            MarketingStrategy.period_start == period_start,
            MarketingStrategy.period_end == period_end,
            MarketingStrategy.status.in_(("draft", "in_review")),
        )
    )
    if open_version is not None:
        raise ProblemError(
            409,
            "strategy_in_progress",
            "a version of this period is already being written or reviewed",
            {"strategy_id": str(open_version)},
        )
    latest = await session.scalar(
        select(func.max(MarketingStrategy.version)).where(
            MarketingStrategy.brand_id == brand_id,
            MarketingStrategy.period_start == period_start,
            MarketingStrategy.period_end == period_end,
        )
    )
    strategy = MarketingStrategy(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        period_start=period_start,
        period_end=period_end,
        version=(latest or 0) + 1,
        title=title,
        summary=summary,
        pillars=pillar_json,
        objective_ids=objectives,
        status="draft",
        data_realm=await org_realm(session, ctx),
        based_on_id=based_on_id,
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
    )
    session.add(strategy)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "strategy.drafted",
        "marketing_strategy",
        strategy.id,
        {
            "brand_id": str(brand_id),
            "period": [str(period_start), str(period_end)],
            "version": strategy.version,
            "based_on_id": str(based_on_id) if based_on_id else None,
        },
    )
    return strategy


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    strategy_id: UUID,
    *,
    title: str | None,
    summary: str | None,
    pillars: Sequence[Pillar] | None,
    objective_ids: Sequence[UUID] | None,
) -> MarketingStrategy:
    strategy = await session.get(MarketingStrategy, strategy_id, with_for_update=True)
    if strategy is None or strategy.brand_id != brand_id:
        raise not_found("strategy")
    if strategy.status != "draft":
        raise ProblemError(
            409,
            "strategy_not_draft",
            f"a version {strategy.status.replace('_', ' ')} cannot be edited",
        )
    changed: list[str] = []
    if title is not None:
        strategy.title = title
        changed.append("title")
    if summary is not None:
        strategy.summary = summary
        changed.append("summary")
    if pillars is not None:
        strategy.pillars = check_pillars(pillars)
        changed.append("pillars")
    if objective_ids is not None:
        strategy.objective_ids = await _check_objectives(session, brand_id, objective_ids)
        changed.append("objective_ids")
    await session.flush()
    await audit.record(
        session,
        ctx,
        "strategy.edited",
        "marketing_strategy",
        strategy.id,
        {"brand_id": str(brand_id), "version": strategy.version, "fields": changed},
    )
    return strategy


async def open_version(
    session: AsyncSession, brand_id: UUID, period_start: date, period_end: date
) -> MarketingStrategy | None:
    """The version of the period being written or reviewed, if any."""
    found: MarketingStrategy | None = await session.scalar(
        select(MarketingStrategy).where(
            MarketingStrategy.brand_id == brand_id,
            MarketingStrategy.period_start == period_start,
            MarketingStrategy.period_end == period_end,
            MarketingStrategy.status.in_(("draft", "in_review")),
        )
    )
    return found


async def submit_agent_draft(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    period_start: date,
    period_end: date,
    title: str,
    summary: str,
    pillars: Sequence[Pillar],
    objective_ids: Sequence[UUID],
    now: datetime,
) -> MarketingStrategy:
    """An agent run's draft for the period, sent for review at once (the strategist of a
    month kit, backlog 3.4.4). ``ctx`` is the run. A draft an agent left for the same period
    (sent back by a person) is rewritten; a version a person is writing, or one in review,
    refuses it (409 ``strategy_in_progress``). Only a person approves (``move``)."""
    if ctx.actor_type != "agent" or ctx.actor_id is None:
        raise ProblemError(403, "agent_required", "an agent run submits its own draft")
    existing = await open_version(session, brand_id, period_start, period_end)
    if existing is not None and existing.status == "draft" and existing.created_by_type == "agent":
        strategy = await update(
            session,
            ctx,
            brand_id,
            existing.id,
            title=title,
            summary=summary,
            pillars=pillars,
            objective_ids=objective_ids,
        )
        strategy.created_by_id = ctx.actor_id
    else:
        strategy = await create(
            session,
            ctx,
            brand_id,
            period_start=period_start,
            period_end=period_end,
            title=title,
            summary=summary,
            pillars=pillars,
            objective_ids=objective_ids,
            based_on_id=None,
        )
    strategy.status = "in_review"
    strategy.submitted_at, strategy.submitted_by_id = now, ctx.actor_id
    strategy.review_note = None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "strategy.submitted",
        "marketing_strategy",
        strategy.id,
        {"brand_id": str(brand_id), "version": strategy.version, "from": "draft", "note": None},
    )
    return strategy


def _may(ctx: OrgContext, needed: str) -> bool:
    return any(p in ctx.permissions for p in needed.split("|"))


async def nobody_else(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> bool:
    """Whether no other active member who can see the brand may approve strategies (the
    one-person-team exception, ADR-030; ``iam.someone_else_holds``, plain code)."""
    return ctx.user_id is not None and not await iam.someone_else_holds(
        session, ctx.org_id, brand_id, APPROVE, besides=ctx.user_id
    )


def self_approved(strategy: MarketingStrategy) -> bool:
    """Approved by the person who wrote it, which only the exception allows."""
    return (
        strategy.status in ("approved", "superseded")
        and strategy.approved_by_id is not None
        and strategy.approved_by_id == strategy.created_by_id
    )


def may_self_approve(ctx: OrgContext, strategy: MarketingStrategy, *, alone: bool) -> bool:
    """Whether the caller may approve this version of their own in review (ADR-030);
    ``alone`` is ``nobody_else`` for the brand, read once per request."""
    return (
        alone
        and ctx.actor_type == "user"
        and strategy.status == "in_review"
        and APPROVE in ctx.permissions
        and ctx.actor_id is not None
        and ctx.actor_id == strategy.created_by_id
    )


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    strategy_id: UUID,
    *,
    target: str,
    note: str | None,
    now: datetime,
    self_approve: bool = False,
) -> MarketingStrategy:
    strategy = await session.get(MarketingStrategy, strategy_id, with_for_update=True)
    if strategy is None or strategy.brand_id != brand_id:
        raise not_found("strategy")
    current = strategy.status
    needed = MOVES.get((current, target))
    if needed is None:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a version {current.replace('_', ' ')} cannot become {target.replace('_', ' ')}",
        )
    if not _may(ctx, needed):
        raise ProblemError(403, "forbidden", f"needs {needed.replace('|', ' or ')}")
    author = ctx.actor_id is not None and ctx.actor_id == strategy.created_by_id
    own_approval = False
    if target == "approved":
        if ctx.actor_type != "user":
            raise ProblemError(403, "person_required", "only a person can approve a strategy")
        if author:
            alone = await nobody_else(session, ctx, brand_id)
            if not self_approve:
                raise ProblemError(
                    403,
                    "creator_cannot_approve",
                    "the person who wrote this version cannot approve it",
                    {"only_approver": alone},
                )
            if not alone:
                raise ProblemError(
                    403,
                    "other_approver_exists",
                    "someone else on the team can approve this, so they decide it",
                )
            own_approval = True
    if target == "draft" and not author and not (note and note.strip()):
        raise ProblemError(422, "note_required", "say why the version goes back to draft")

    if target == "in_review":
        strategy.submitted_at, strategy.submitted_by_id = now, ctx.actor_id
        strategy.review_note = None
    elif target == "draft":
        strategy.review_note = note
    else:
        previous = await session.scalar(
            select(MarketingStrategy)
            .where(
                MarketingStrategy.brand_id == brand_id,
                MarketingStrategy.period_start == strategy.period_start,
                MarketingStrategy.period_end == strategy.period_end,
                MarketingStrategy.status == "approved",
            )
            .with_for_update()
        )
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_at, previous.superseded_by_id = now, strategy.id
            await session.flush()
            await audit.record(
                session,
                ctx,
                "strategy.superseded",
                "marketing_strategy",
                previous.id,
                {"version": previous.version, "by_version": strategy.version},
            )
        strategy.approved_at, strategy.approved_by_id = now, ctx.actor_id
        strategy.review_note = note
    strategy.status = target
    await session.flush()
    await audit.record(
        session,
        ctx,
        {
            "in_review": "strategy.submitted",
            "draft": "strategy.returned",
            "approved": "strategy.approved",
        }[target],
        "marketing_strategy",
        strategy.id,
        {
            "brand_id": str(brand_id),
            "version": strategy.version,
            "from": current,
            "note": note,
            **({"self_approved": True} if own_approval else {}),
        },
    )
    return strategy


async def covering(session: AsyncSession, brand_id: UUID, day: date) -> list[MarketingStrategy]:
    """The approved strategies whose period (both ends included) covers the day, shortest
    period first."""
    rows = await session.scalars(
        select(MarketingStrategy)
        .where(
            MarketingStrategy.brand_id == brand_id,
            MarketingStrategy.status == "approved",
            MarketingStrategy.period_start <= day,
            MarketingStrategy.period_end >= day,
        )
        .order_by(
            MarketingStrategy.period_end - MarketingStrategy.period_start,
            MarketingStrategy.period_start,
        )
    )
    return list(rows)
