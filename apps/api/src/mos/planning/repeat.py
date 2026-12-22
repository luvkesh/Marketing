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
- A campaign with a weekly series keeps its weekdays: with no day asked for, the start moves
  to the nearest day on the old start's weekday (at most three days away); with a day asked
  for, its posts move by whole weeks, from the first such weekday on or after that day, and
  the end day moves with them. So Foodie Friday stays on Fridays.
- Kept: goals still active, KPIs still in the registry, the strategy when still approved.
  What is not kept is left out and named, as are its sub-campaigns (not repeated).
- Its posts (when asked for): every calendar entry of the old campaign that was not
  cancelled is planned again the same number of days after the new start, at the same time
  of day, with its topic, notes, goal, KPI, channel and format. An entry whose goal is no
  longer active is not planned again, and is counted. A content pillar no approved strategy
  covers on the new day and an archived audience are dropped from the entry.
- Its series (when its posts are planned again) come along: each series with a post planned
  again is copied, with its days moved by the same shift, and its new posts keep their
  number in it, so the new campaign shows its series and a follow-up continues after it.
- The same campaign is not repeated twice on the same start day.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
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
from mos.planning.models import CalendarEntry, Campaign, MarketingStrategy, PostSeries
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


def next_start(old_start: date, today: date, keep_weekday: bool = False) -> date:
    """The old start moved forward by whole years until it is after today (29 February
    becomes 28 February in a year without one). With ``keep_weekday``, then to the nearest
    day on the old start's weekday (at most three days away), still after today."""
    year = old_start.year
    while True:
        year += 1
        try:
            moved = old_start.replace(year=year)
        except ValueError:
            moved = old_start.replace(year=year, day=28)
        if keep_weekday:
            off = (old_start.weekday() - moved.weekday()) % 7
            moved += timedelta(days=off - 7 if off > 3 else off)
            if moved <= today:
                moved += timedelta(weeks=1)
        if moved > today:
            return moved


def whole_weeks(shift: timedelta) -> timedelta:
    """The shift rounded up to whole weeks, so every day keeps its weekday."""
    return timedelta(weeks=-(-shift.days // 7))


def _moved_schedule(schedule: dict[str, Any], shift: timedelta) -> dict[str, Any]:
    """A series' schedule with its days moved by ``shift`` (start, end, dates, events)."""
    out = dict(schedule)
    for key in ("start_date", "end_date"):
        if isinstance(out.get(key), str):
            out[key] = (date.fromisoformat(out[key]) + shift).isoformat()
    if isinstance(out.get("dates"), list):
        out["dates"] = [(date.fromisoformat(d) + shift).isoformat() for d in out["dates"]]
    if isinstance(out.get("events"), list):
        out["events"] = [
            {**e, "starts_at": (datetime.fromisoformat(e["starts_at"]) + shift).isoformat()}
            for e in out["events"]
        ]
    return out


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
    user_id: UUID,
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
    no_goal = outside = 0
    kept: list[tuple[CalendarEntry, datetime]] = []
    for entry in rows:
        local = calendar.local_of(entry) + shift
        day = local.date()
        if entry.objective_id not in active or registry().get(entry.kpi_key) is None:
            no_goal += 1
            continue
        if day < new.start_date or (new.end_date is not None and day > new.end_date):
            outside += 1
            continue
        kept.append((entry, local))
    copies = await _copy_series(session, ctx, old, new, shift, kept, user_id)
    pillars: dict[date, set[str]] = {}
    planned = 0
    for entry, local in kept:
        day = local.date()
        if day not in pillars:
            pillars[day] = {
                str(p.get("key"))
                for s in await strategies.covering(session, brand_id, day)
                for p in s.pillars
            }
        made = await calendar.create(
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
        copy = copies.get(entry.series_id) if entry.series_id is not None else None
        if copy is not None:
            made.series_id = copy.id
            made.series_number = entry.series_number
        planned += 1
    await session.flush()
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


async def _copy_series(
    session: AsyncSession,
    ctx: OrgContext,
    old: Campaign,
    new: Campaign,
    shift: timedelta,
    kept: list[tuple[CalendarEntry, datetime]],
    user_id: UUID,
) -> dict[UUID, PostSeries]:
    """The old campaign's series that have a post planned again, copied onto the new one with
    their days moved; keyed by the old series' id."""
    counts: dict[UUID, list[CalendarEntry]] = {}
    for entry, _ in kept:
        if entry.series_id is not None:
            counts.setdefault(entry.series_id, []).append(entry)
    if not counts:
        return {}
    olds = list(
        await session.scalars(
            select(PostSeries)
            .where(PostSeries.campaign_id == old.id, PostSeries.id.in_(list(counts)))
            .order_by(PostSeries.part)
        )
    )
    out: dict[UUID, PostSeries] = {}
    for part, s in enumerate(olds, start=1):
        entries = counts[s.id]
        copy = PostSeries(
            organization_id=ctx.org_id,
            brand_id=new.brand_id,
            campaign_id=new.id,
            part=part,
            name=s.name,
            story=s.story,
            theme=s.theme,
            notes=s.notes,
            schedule_kind=s.schedule_kind,
            schedule=_moved_schedule(s.schedule, shift),
            channel=s.channel,
            format=s.format,
            objective_id=entries[0].objective_id,
            kpi_key=entries[0].kpi_key,
            post_count=len(entries),
            data_realm=new.data_realm,
            created_by=user_id,
        )
        session.add(copy)
        out[s.id] = copy
    await session.flush()
    return out


async def _weekly(session: AsyncSession, campaign_id: UUID) -> bool:
    """Whether the campaign has a series on days of the week."""
    found = await session.scalar(
        select(PostSeries.id).where(
            PostSeries.campaign_id == campaign_id, PostSeries.schedule_kind == "weekly"
        )
    )
    return found is not None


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
    user_id = ctx.user_id
    if ctx.actor_type != "user" or user_id is None:
        raise ProblemError(403, "person_required", "a person asks for a campaign to be repeated")
    old = await session.get(Campaign, campaign_id, with_for_update=True)  # one at a time
    if old is None or old.brand_id != brand_id:
        raise ProblemError(404, "not_found", "campaign not found")
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise ProblemError(404, "not_found", "brand not found")
    today = now.astimezone(calendar.zone(brand)).date()
    weekly = await _weekly(session, old.id)
    start = start_date or next_start(old.start_date, today, keep_weekday=weekly)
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
    # Posts move with the start; a weekly series moves by whole weeks to keep its weekdays.
    shift = whole_weeks(start - old.start_date) if weekly else start - old.start_date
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
        await _plan_posts(session, ctx, brand_id, old, new, shift, left_out, user_id)
        if with_posts
        else 0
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
