"""The campaign tree (backlog 3.4.1; PRD PLN-01): programmes, campaigns and flights.

Rules, in code:

- A campaign's parent is a campaign of the same brand that is still running or planned, at
  most ``MAX_DEPTH`` levels, and never one of its own descendants.
- A child runs inside its parent's dates.
- Objectives must be the brand's; KPIs must be in the KPI registry; a linked strategy must be
  an approved version of the brand.
- Status: planned → active | cancelled; active → on_hold | completed | cancelled;
  on_hold → active | cancelled. Holding or cancelling needs a reason. A campaign with
  running children cannot be completed or cancelled until they are finished.
- New dates must still hold every post of the campaign that is not cancelled: an edit that
  would leave posts outside is refused and names them, so the person moves or cancels them
  first (posts are never moved silently, and a cancelled campaign's posts are all found).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement.registry import registry
from mos.objectives.models import BusinessObjective
from mos.planning.models import CalendarEntry, Campaign, MarketingStrategy
from mos.research.service import org_realm

MAX_DEPTH = 4
MAX_ENTRIES = 1000
MAX_OBJECTIVES = 10
MAX_KPIS = 10
FINISHED = frozenset({"completed", "cancelled"})
TRANSITIONS: dict[str, frozenset[str]] = {
    "planned": frozenset({"active", "cancelled"}),
    "active": frozenset({"on_hold", "completed", "cancelled"}),
    "on_hold": frozenset({"active", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}
NEEDS_REASON = frozenset({"on_hold", "cancelled"})


@dataclass
class Fields:
    name: str
    campaign_type: str
    description: str | None
    start_date: date
    end_date: date | None
    parent_id: UUID | None
    objective_ids: list[UUID]
    kpi_keys: list[str]
    strategy_id: UUID | None


async def get(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> Campaign:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    return campaign


async def _ancestors(session: AsyncSession, campaign: Campaign) -> list[Campaign]:
    """Parent first, up to the root."""
    chain: list[Campaign] = []
    seen = {campaign.id}
    parent_id = campaign.parent_id
    while parent_id is not None:
        parent = await session.get(Campaign, parent_id)
        if parent is None or parent.id in seen:  # a cycle cannot be stored; defensive
            break
        chain.append(parent)
        seen.add(parent.id)
        parent_id = parent.parent_id
    return chain


async def _height(session: AsyncSession, campaign_id: UUID) -> int:
    """Levels below and including this campaign (a leaf is 1)."""
    children = list(
        await session.scalars(select(Campaign.id).where(Campaign.parent_id == campaign_id))
    )
    if not children:
        return 1
    return 1 + max([await _height(session, c) for c in children])


async def _check(
    session: AsyncSession, brand_id: UUID, fields: Fields, campaign: Campaign | None
) -> None:
    if fields.end_date is not None and fields.end_date < fields.start_date:
        raise ProblemError(422, "invalid_period", "the campaign must end on or after its start")
    if len(set(fields.objective_ids)) != len(fields.objective_ids) or len(
        set(fields.kpi_keys)
    ) != len(fields.kpi_keys):
        raise ProblemError(422, "duplicate_link", "each objective and KPI may be linked once")
    if len(fields.objective_ids) > MAX_OBJECTIVES or len(fields.kpi_keys) > MAX_KPIS:
        raise ProblemError(
            422,
            "too_many_links",
            f"at most {MAX_OBJECTIVES} objectives and {MAX_KPIS} KPIs",
        )
    if fields.objective_ids:
        found = set(
            await session.scalars(
                select(BusinessObjective.id).where(
                    BusinessObjective.id.in_(fields.objective_ids),
                    BusinessObjective.brand_id == brand_id,
                )
            )
        )
        missing = [str(i) for i in fields.objective_ids if i not in found]
        if missing:
            raise ProblemError(
                422, "objective_not_found", "unknown objective for this brand", missing
            )
    unknown = [k for k in fields.kpi_keys if registry().get(k) is None]
    if unknown:
        raise ProblemError(422, "unknown_kpi", "KPIs must be in the registry", unknown)
    if fields.strategy_id is not None:
        strategy = await session.get(MarketingStrategy, fields.strategy_id)
        if strategy is None or strategy.brand_id != brand_id:
            raise ProblemError(422, "strategy_not_found", "unknown strategy for this brand")
        if strategy.status != "approved" and (
            campaign is None or campaign.strategy_id != fields.strategy_id
        ):
            raise ProblemError(
                422, "strategy_not_approved", "link a campaign to an approved strategy version"
            )
    if fields.parent_id is None:
        return
    parent = await session.get(Campaign, fields.parent_id)
    if parent is None or parent.brand_id != brand_id:
        raise ProblemError(422, "parent_not_found", "unknown parent campaign for this brand")
    if parent.status in FINISHED:
        raise ProblemError(
            422, "parent_finished", f"the parent campaign is {parent.status}", parent.status
        )
    lineage = [parent, *await _ancestors(session, parent)]
    if campaign is not None and any(c.id == campaign.id for c in lineage):
        raise ProblemError(422, "campaign_cycle", "a campaign cannot sit under its own descendant")
    below = 1 if campaign is None else await _height(session, campaign.id)
    if len(lineage) + below > MAX_DEPTH:
        raise ProblemError(422, "too_deep", f"the campaign tree is at most {MAX_DEPTH} levels deep")
    if fields.start_date < parent.start_date or (
        parent.end_date is not None
        and (fields.end_date is None or fields.end_date > parent.end_date)
    ):
        raise ProblemError(
            422,
            "outside_parent_dates",
            "a campaign runs inside its parent's dates",
            {
                "start_date": str(parent.start_date),
                "end_date": str(parent.end_date) if parent.end_date else None,
                "name": parent.name,
            },
        )


async def _children_outside(session: AsyncSession, campaign: Campaign, fields: Fields) -> list[str]:
    rows = await session.scalars(select(Campaign).where(Campaign.parent_id == campaign.id))
    return [
        str(c.id)
        for c in rows
        if c.start_date < fields.start_date
        or (fields.end_date is not None and (c.end_date is None or c.end_date > fields.end_date))
    ]


async def entries(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> list[CalendarEntry]:
    """Every calendar entry linked to the campaign, whatever its day or status, in time order
    (at most ``MAX_ENTRIES``)."""
    await get(session, brand_id, campaign_id)
    return list(
        await session.scalars(
            select(CalendarEntry)
            .where(CalendarEntry.brand_id == brand_id, CalendarEntry.campaign_id == campaign_id)
            .order_by(CalendarEntry.planned_at, CalendarEntry.id)
            .limit(MAX_ENTRIES)
        )
    )


def _local_day(entry: CalendarEntry) -> date:
    return entry.planned_at.astimezone(ZoneInfo(entry.timezone)).date()


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


async def _posts_outside(
    session: AsyncSession, campaign: Campaign, fields: Fields
) -> list[CalendarEntry]:
    rows = await session.scalars(
        select(CalendarEntry)
        .where(
            CalendarEntry.brand_id == campaign.brand_id,
            CalendarEntry.campaign_id == campaign.id,
            CalendarEntry.status != "cancelled",
        )
        .order_by(CalendarEntry.planned_at, CalendarEntry.id)
    )
    return [
        e
        for e in rows
        if _local_day(e) < fields.start_date
        or (fields.end_date is not None and _local_day(e) > fields.end_date)
    ]


def _audit_fields(brand_id: UUID, fields: Fields) -> dict[str, Any]:
    return {
        "brand_id": str(brand_id),
        "name": fields.name,
        "type": fields.campaign_type,
        "parent_id": str(fields.parent_id) if fields.parent_id else None,
        "start_date": str(fields.start_date),
        "end_date": str(fields.end_date) if fields.end_date else None,
        "objectives": len(fields.objective_ids),
        "kpis": fields.kpi_keys,
        "strategy_id": str(fields.strategy_id) if fields.strategy_id else None,
    }


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, fields: Fields
) -> Campaign:
    await _check(session, brand_id, fields, None)
    campaign = Campaign(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        parent_id=fields.parent_id,
        name=fields.name,
        campaign_type=fields.campaign_type,
        description=fields.description,
        start_date=fields.start_date,
        end_date=fields.end_date,
        status="planned",
        objective_ids=fields.objective_ids,
        kpi_keys=fields.kpi_keys,
        strategy_id=fields.strategy_id,
        data_realm=await org_realm(session, ctx),
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
    )
    session.add(campaign)
    await session.flush()
    await audit.record(
        session, ctx, "campaign.created", "campaign", campaign.id, _audit_fields(brand_id, fields)
    )
    return campaign


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    changes: dict[str, Any],
) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    if campaign.status in FINISHED:
        raise ProblemError(409, "campaign_finished", f"a {campaign.status} campaign cannot change")
    fields = Fields(
        name=changes.get("name", campaign.name),
        campaign_type=changes.get("campaign_type", campaign.campaign_type),
        description=changes.get("description", campaign.description),
        start_date=changes.get("start_date", campaign.start_date),
        end_date=changes.get("end_date", campaign.end_date),
        parent_id=changes.get("parent_id", campaign.parent_id),
        objective_ids=changes.get("objective_ids", list(campaign.objective_ids)),
        kpi_keys=changes.get("kpi_keys", list(campaign.kpi_keys)),
        strategy_id=changes.get("strategy_id", campaign.strategy_id),
    )
    await _check(session, brand_id, fields, campaign)
    outside = await _children_outside(session, campaign, fields)
    if outside:
        raise ProblemError(
            422,
            "children_outside_dates",
            "some sub-campaigns would run outside these dates; change them first",
            outside,
        )
    if "start_date" in changes or "end_date" in changes:
        posts = await _posts_outside(session, campaign, fields)
        if posts:
            first, last = _local_day(posts[0]), _local_day(posts[-1])
            when = _day(first) if first == last else f"{_day(first)} to {_day(last)}"
            raise ProblemError(
                422,
                "posts_outside_dates",
                f"{'1 post is' if len(posts) == 1 else f'{len(posts)} posts are'} planned "
                f"outside these dates ({when}): move or cancel "
                f"{'it' if len(posts) == 1 else 'them'} on the Calendar first, or choose "
                "dates that hold every post",
                [
                    {"id": str(e.id), "topic": e.topic, "day": str(_local_day(e))}
                    for e in posts[:20]
                ],
            )
    for key, value in changes.items():
        setattr(campaign, key, value)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "campaign.updated",
        "campaign",
        campaign.id,
        {"fields": sorted(changes), **_audit_fields(brand_id, fields)},
    )
    return campaign


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    *,
    target: str,
    reason: str | None,
) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    current = campaign.status
    if target not in TRANSITIONS[current]:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a {current.replace('_', ' ')} campaign cannot become {target.replace('_', ' ')}",
            {"allowed": sorted(TRANSITIONS[current])},
        )
    if target in NEEDS_REASON and not (reason and reason.strip()):
        raise ProblemError(422, "reason_required", f"say why the campaign is {target}")
    if target in FINISHED:
        running = [
            str(c)
            for c in await session.scalars(
                select(Campaign.id).where(
                    Campaign.parent_id == campaign.id, Campaign.status.not_in(FINISHED)
                )
            )
        ]
        if running:
            raise ProblemError(
                409,
                "children_running",
                "finish or cancel its sub-campaigns first",
                running,
            )
    if target == "active" and campaign.parent_id is not None:
        parent = await session.get(Campaign, campaign.parent_id)
        if parent is not None and parent.status != "active":
            raise ProblemError(
                409,
                "parent_not_active",
                f"its parent campaign is {parent.status.replace('_', ' ')}",
            )
    campaign.status = target
    campaign.status_reason = reason if target in NEEDS_REASON else None
    await session.flush()
    await audit.record(
        session,
        ctx,
        "campaign.status_changed",
        "campaign",
        campaign.id,
        {"from": current, "to": target, "reason": reason},
    )
    return campaign


async def tree(
    session: AsyncSession, brand_id: UUID, statuses: Sequence[str] | None
) -> list[tuple[Campaign, int]]:
    """The brand's campaigns in tree order with their depth (0 = top level): each campaign,
    then its sub-campaigns, by start date."""
    query = select(Campaign).where(Campaign.brand_id == brand_id)
    if statuses:
        query = query.where(Campaign.status.in_(statuses))
    rows = list(
        await session.scalars(query.order_by(Campaign.start_date, Campaign.name, Campaign.id))
    )
    present = {c.id for c in rows}
    children: dict[UUID | None, list[Campaign]] = {}
    for c in rows:
        # A campaign whose parent is filtered out is shown at the top level.
        key = c.parent_id if c.parent_id in present else None
        children.setdefault(key, []).append(c)
    ordered: list[tuple[Campaign, int]] = []

    def walk(parent: UUID | None, depth: int) -> None:
        for c in children.get(parent, []):
            ordered.append((c, depth))
            walk(c.id, depth + 1)

    walk(None, 0)
    return ordered
