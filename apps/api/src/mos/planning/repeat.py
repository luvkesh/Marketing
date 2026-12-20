"""Reuse what worked: a past campaign made again on new dates, with its posts planned again.

Nothing is published or sent, and no content is copied: the new campaign is ``planned`` and
its calendar entries are ``planned`` entries without briefs, so everything on the way to a
post (brief, content, checks, approval by someone else, the gateway) happens again.

Rules, in code:

- A person asks (never an agent), with ``planning.write``. Any campaign of the brand can be
  repeated, whatever its status.
- The new campaign has the old one's type, description and length, starting on the day
  asked for; with no day, on the old dates moved forward by whole years until they start
  after today (the brand's time zone). It is a top-level campaign.
- Kept: goals still active, KPIs still in the registry, the strategy when still approved.
  What is not kept is left out and named, as are its sub-campaigns (not repeated).
- Its posts (when asked for): every calendar entry of the old campaign that was not
  cancelled is planned again the same number of days after the new start, at the same time
  of day, with its topic, notes, goal, KPI, channel and format. An entry whose goal is no
  longer active is not planned again, and is counted. A content pillar no approved strategy
  covers on the new day and an archived audience are dropped from the entry.
- The same campaign is not repeated twice on the same start day.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.measurement.registry import registry
from mos.objectives.models import BusinessObjective
from mos.planning import calendar, campaigns
from mos.planning import strategy as strategies
from mos.planning.models import CalendarEntry, Campaign, MarketingStrategy
from mos.tenancy.models import Brand

MAX_POSTS = 200
MAX_DAYS_AHEAD = 730
REASON = "Planned again with its campaign"
_SUFFIX = re.compile(r" \((\d{4}|again)\)$")


@dataclass(frozen=True)
class Repeated:
    campaign: Campaign
    posts_planned: int
    left_out: list[str]


def _plural(n: int, one: str, many: str) -> str:
    return f"1 {one}" if n == 1 else f"{n} {many}"


def next_start(old_start: date, today: date) -> date:
    """The old start moved forward by whole years until it is after today (29 February
    becomes 28 February in a year without one)."""
    year = old_start.year
    while True:
        year += 1
        try:
            moved = old_start.replace(year=year)
        except ValueError:
            moved = old_start.replace(year=year, day=28)
        if moved > today:
            return moved


def new_name(old: Campaign, start: date) -> str:
    base = _SUFFIX.sub("", old.name)
    suffix = f" ({start.year})" if start.year != old.start_date.year else " (again)"
    return base[: 200 - len(suffix)] + suffix


async def _kept_links(
    session: AsyncSession, brand_id: UUID, old: Campaign, left_out: list[str]
) -> tuple[list[UUID], list[str], UUID | None]:
    goals = {
        g.id: g
        for g in await session.scalars(
            select(BusinessObjective).where(
                BusinessObjective.id.in_(old.objective_ids),
                BusinessObjective.brand_id == brand_id,
            )
        )
    }
    objective_ids: list[UUID] = []
    for goal_id in old.objective_ids:
        goal = goals.get(goal_id)
        if goal is not None and goal.status == "active":
            objective_ids.append(goal_id)
        elif goal is not None:
            left_out.append(f"The goal “{goal.name}”: it is {goal.status}.")
    kpi_keys = [k for k in old.kpi_keys if registry().get(k) is not None]
    strategy_id = None
    if old.strategy_id is not None:
        strategy = await session.get(MarketingStrategy, old.strategy_id)
        if strategy is not None and strategy.brand_id == brand_id and strategy.status == "approved":
            strategy_id = strategy.id
        else:
            left_out.append(
                "The strategy it carried out: that version is no longer the approved one."
            )
    return objective_ids, kpi_keys, strategy_id


async def _plan_posts(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    old: Campaign,
    new: Campaign,
    shift: timedelta,
    left_out: list[str],
) -> int:
    rows = list(
        await session.scalars(
            select(CalendarEntry)
            .where(
                CalendarEntry.brand_id == brand_id,
                CalendarEntry.campaign_id == old.id,
                CalendarEntry.status != "cancelled",
            )
            .order_by(CalendarEntry.planned_at, CalendarEntry.id)
            .limit(MAX_POSTS + 1)
        )
    )
    if len(rows) > MAX_POSTS:
        left_out.append(f"Posts after the first {MAX_POSTS}: plan those on the Calendar.")
        rows = rows[:MAX_POSTS]
    active = set(
        await session.scalars(
            select(BusinessObjective.id).where(
                BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active"
            )
        )
    )
    usable_segments = set(
        await session.scalars(
            select(AudienceSegment.id).where(
                AudienceSegment.brand_id == brand_id, AudienceSegment.status != "archived"
            )
        )
    )
    planned = no_goal = outside = 0
    pillars: dict[date, set[str]] = {}
    for entry in rows:
        local = calendar.local_of(entry) + shift
        day = local.date()
        if entry.objective_id not in active or registry().get(entry.kpi_key) is None:
            no_goal += 1
            continue
        if day < new.start_date or (new.end_date is not None and day > new.end_date):
            outside += 1
            continue
        if day not in pillars:
            pillars[day] = {
                str(p.get("key"))
                for s in await strategies.covering(session, brand_id, day)
                for p in s.pillars
            }
        await calendar.create(
            session,
            ctx,
            brand_id,
            calendar.Fields(
                topic=entry.topic,
                brief=entry.brief,
                objective_id=entry.objective_id,
                kpi_key=entry.kpi_key,
                campaign_id=new.id,
                pillar_key=entry.pillar_key if entry.pillar_key in pillars[day] else None,
                audience_segment_id=entry.audience_segment_id
                if entry.audience_segment_id in usable_segments
                else None,
                opportunity_id=None,
                channel=entry.channel,
                format=entry.format,
                planned_local=local,
            ),
            status="planned",
            reason=REASON,
        )
        planned += 1
    if no_goal:
        left_out.append(
            f"{_plural(no_goal, 'post', 'posts')}: the goal or number behind "
            f"{'it' if no_goal == 1 else 'them'} is no longer in use."
        )
    if outside:
        left_out.append(
            f"{_plural(outside, 'post', 'posts')} planned outside the old campaign's dates."
        )
    return planned


async def repeat(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    *,
    start_date: date | None,
    with_posts: bool,
    now: datetime,
) -> Repeated:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person asks for a campaign to be repeated")
    old = await session.get(Campaign, campaign_id, with_for_update=True)  # one at a time
    if old is None or old.brand_id != brand_id:
        raise ProblemError(404, "not_found", "campaign not found")
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise ProblemError(404, "not_found", "brand not found")
    today = now.astimezone(calendar.zone(brand)).date()
    start = start_date or next_start(old.start_date, today)
    if start_date is None and start > today + timedelta(days=MAX_DAYS_AHEAD):
        # The same dates a year on are past the limit (the campaign itself is far ahead):
        # say so, instead of asking for a day the person never chose.
        raise ProblemError(
            422,
            "repeat_start_needed",
            "this campaign starts far ahead, so the same dates next year are more than two "
            "years away; choose the new start day",
            {"today": today.isoformat()},
        )
    if start <= today or start > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ProblemError(
            422,
            "day_not_ahead",
            "choose a start day from tomorrow, at most two years ahead",
            {"today": today.isoformat()},
        )
    existing = await session.scalar(
        select(Campaign.id).where(
            Campaign.brand_id == brand_id,
            Campaign.repeated_from_id == old.id,
            Campaign.start_date == start,
            Campaign.status != "cancelled",
        )
    )
    if existing is not None:
        raise ProblemError(
            409,
            "already_repeated",
            "this campaign is already repeated from that day",
            {"campaign_id": str(existing)},
        )
    shift = start - old.start_date
    left_out: list[str] = []
    objective_ids, kpi_keys, strategy_id = await _kept_links(session, brand_id, old, left_out)
    if old.parent_id is not None:
        left_out.append("Its place under another campaign: the new one is a main campaign.")
    children = len(
        list(await session.scalars(select(Campaign.id).where(Campaign.parent_id == old.id)))
    )
    if children:
        left_out.append(
            f"{_plural(children, 'sub-campaign', 'sub-campaigns')}: repeat "
            f"{'it' if children == 1 else 'each'} separately."
        )
    new = await campaigns.create(
        session,
        ctx,
        brand_id,
        campaigns.Fields(
            name=new_name(old, start),
            campaign_type=old.campaign_type,
            description=old.description,
            start_date=start,
            end_date=old.end_date + shift if old.end_date is not None else None,
            parent_id=None,
            objective_ids=objective_ids,
            kpi_keys=kpi_keys,
            strategy_id=strategy_id,
        ),
    )
    new.repeated_from_id = old.id
    await session.flush()
    posts = (
        await _plan_posts(session, ctx, brand_id, old, new, shift, left_out) if with_posts else 0
    )
    await audit.record(
        session,
        ctx,
        "campaign.repeated",
        "campaign",
        new.id,
        {
            "brand_id": str(brand_id),
            "from_campaign_id": str(old.id),
            "start_date": start.isoformat(),
            "posts_planned": posts,
            "left_out": left_out,
        },
    )
    return Repeated(new, posts, left_out)
