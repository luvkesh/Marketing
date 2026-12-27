"""Campaign creator: a campaign made of post series (a weekly theme, a build-up to a reveal,
explainers, a post before each match or event), with every post planned on the Calendar.

Nothing is published or sent, and no post is written here: each post is a ``planned``
calendar entry whose notes say its place in the series and what it must do, so the AI writer
and everything after it (brief, content, checks, approval by someone else, the gateway) work
on it as on any other post.

Rules, in code (no model decides a day or a count):

- A person asks (never an agent), with ``planning.write``.
- A series has a schedule: every day, some days of the week (every week or every few weeks),
  every few days, a list of dates, or a list of events (a post a set number of hours before
  each one). Repeating schedules stop at a number of posts or an end day, whichever comes
  first; one of the two is needed.
- Posts on a time already past (the brand's time zone) are left out and named. At most
  ``MAX_POSTS`` posts a series, ``MAX_PARTS`` series a request and ``MAX_DAYS_AHEAD`` days
  ahead.
- The story gives each post its role: ``theme`` (the same theme, a fresh angle each time),
  ``build_up`` (a teaser, clues, then the reveal), ``explainer`` (one point per post, a recap
  last) and ``before_events`` (one post ahead of each event). A person may name the idea of
  any post; the rest follow the story.
- A follow-up series with no start day starts the day after the series before it ends; the
  first series added to a campaign that has none starts on the campaign's first day (or today,
  when that has passed).
- A new campaign runs from its first post's day to its last. A series added to a campaign
  later must start inside it; the campaign's end day moves out to the last post when needed.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.planning import calendar, campaigns
from mos.planning.models import CalendarEntry, Campaign, PostSeries
from mos.research.service import org_realm
from mos.tenancy.models import Brand

RULE = "post-series@1"
MAX_POSTS = 60
MAX_PARTS = 4
MAX_DAYS_AHEAD = 730
MAX_LEAD_HOURS = 72
MAX_EARLIER = 12
REASON = "Planned as part of a post series"
STORY_LABEL = {
    "theme": "a theme",
    "build_up": "a build-up to a reveal",
    "explainer": "explainers",
    "before_events": "a post before each event",
}


@dataclass(frozen=True)
class Event:
    name: str
    # Wall-clock start in the brand's time zone.
    starts_at: datetime


@dataclass
class Schedule:
    kind: str
    start_date: date | None = None
    end_date: date | None = None
    count: int | None = None
    weekdays: list[int] = field(default_factory=list)  # 0 = Monday
    every: int = 1  # weeks for ``weekly``, days for ``every_n_days``
    dates: list[date] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    post_time: time = time(11, 0)
    lead_hours: int = 3

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "post_time": self.post_time.strftime("%H:%M")}
        if self.kind in ("daily", "weekly", "every_n_days"):
            out |= {
                "start_date": self.start_date.isoformat() if self.start_date else None,
                "end_date": self.end_date.isoformat() if self.end_date else None,
                "count": self.count,
            }
        if self.kind == "weekly":
            out |= {"weekdays": sorted(set(self.weekdays)), "every_weeks": self.every}
        if self.kind == "every_n_days":
            out["every_days"] = self.every
        if self.kind == "dates":
            out["dates"] = [d.isoformat() for d in sorted(set(self.dates))]
        if self.kind == "events":
            del out["post_time"]
            out |= {
                "events": [
                    {"name": e.name, "starts_at": e.starts_at.isoformat()} for e in self.events
                ],
                "lead_hours": self.lead_hours,
            }
        return out


@dataclass
class Part:
    name: str
    story: str
    theme: str
    schedule: Schedule
    channel: str
    format: str
    notes: str | None = None
    # A person's idea for post 1, 2, …; empty or missing ones follow the story.
    ideas: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Post:
    number: int
    planned_local: datetime
    topic: str
    brief: str
    event: str | None = None


@dataclass
class PartPlan:
    part: Part
    posts: list[Post]
    left_out: list[str]


@dataclass(frozen=True)
class Made:
    campaign: Campaign
    series: list[PostSeries]
    posts_planned: int
    left_out: list[str]
    # What else changed, said once (the campaign's end day moved to its last post).
    notes: list[str] = field(default_factory=list)


def _plural(n: int, one: str, many: str) -> str:
    return f"1 {one}" if n == 1 else f"{n} {many}"


def _less_hours(at: datetime, hours: int, tz: ZoneInfo) -> datetime:
    """The wall-clock time ``hours`` real hours before ``at`` (wall clock in ``tz``), so a
    lead across a clock change is still that many hours of real time."""
    instant = calendar.to_instant(at, tz) - timedelta(hours=hours)
    return instant.astimezone(tz).replace(tzinfo=None)


def _slots(
    s: Schedule,
    first_day: date,
    now_local: datetime | None = None,
    tz: ZoneInfo | None = None,
) -> list[tuple[datetime, str | None]]:
    """Every wall-clock time the schedule asks for, at most MAX_POSTS + 1. Dates and events
    keep their past ones (named as left out). A repeating schedule skips times already past
    without counting them, so "3 posts, from today" at a time today has passed is still
    3 posts, starting tomorrow."""
    cap = MAX_POSTS + 1
    if s.kind == "dates":
        on_days: list[tuple[datetime, str | None]] = [
            (datetime.combine(d, s.post_time), None) for d in sorted(set(s.dates))
        ]
        return on_days[:cap]
    if s.kind == "events":
        zone = tz or ZoneInfo("UTC")
        timed: list[tuple[datetime, str | None]] = sorted(
            ((_less_hours(e.starts_at, s.lead_hours, zone), e.name) for e in s.events),
            key=lambda x: x[0],
        )
        return timed[:cap]
    if s.count is None and s.end_date is None:
        raise ProblemError(
            422, "count_or_end_needed", "say how many posts, or the day the series ends"
        )
    count = min(s.count or cap, cap)
    last = s.end_date or first_day + timedelta(days=MAX_DAYS_AHEAD + 1)
    out: list[tuple[datetime, str | None]] = []
    day = first_day
    if s.kind == "weekly":
        days = set(s.weekdays)
        if not days:
            raise ProblemError(422, "weekdays_needed", "choose at least one day of the week")
        week_start = first_day - timedelta(days=first_day.weekday())
        while day <= last and len(out) < count:
            in_turn = ((day - timedelta(days=day.weekday())) - week_start).days // 7 % s.every == 0
            at = datetime.combine(day, s.post_time)
            if day.weekday() in days and in_turn and (now_local is None or at > now_local):
                out.append((at, None))
            day += timedelta(days=1)
        return out
    step = timedelta(days=1 if s.kind == "daily" else s.every)
    while day <= last and len(out) < count:
        at = datetime.combine(day, s.post_time)
        if now_local is None or at > now_local:
            out.append((at, None))
        day += step
    return out


def _role(story: str, k: int, n: int, theme: str) -> tuple[str, str]:
    """The topic and what the post must do, for post ``k`` of ``n`` of the story."""
    if story == "build_up":
        if k == n:
            return (
                f"{theme}: the reveal",
                f"The big reveal. Name and show {theme} with a bang: what it is, why it is "
                "worth the wait, and where and when people can get it. Pay off the clues.",
            )
        if k == 1:
            return (
                f"{theme}: something is coming",
                "A teaser. Hint that something new is on its way and build curiosity. Do not "
                "name or show it yet; end with a reason to keep watching.",
            )
        clue = k - 1
        clues = n - 2
        return (
            f"{theme}: clue {clue} of {clues}",
            f"Clue {clue} of {clues}. Give one new detail (a shape, a colour, a feature, a "
            "feeling) without naming or showing the whole thing. Keep the mystery; each clue "
            "brings people closer than the one before.",
        )
    if story == "explainer":
        if n > 1 and k == n:
            return (
                f"{theme}: recap",
                "The last explainer: a short recap of what the series showed, and how to get "
                "it or try it.",
            )
        if k == 1:
            return (
                f"{theme}: what it is",
                "The first explainer: what it is and who it is for, in under a minute. Short "
                "video, one idea, plain words.",
            )
        return (
            f"{theme}: explainer {k} of {n}",
            "A short explainer video on one point only (a feature, a use, a tip, a question "
            "people ask), different from the earlier explainers.",
        )
    return (
        f"{theme}: {k} of {n}",
        "Same theme as the rest of the series, a fresh angle this time: a different subject, "
        "dish, product or story from the earlier posts, so the series never repeats itself.",
    )


def outline(
    part: Part,
    slots: Sequence[tuple[datetime, str | None]],
    name: str,
    tz: ZoneInfo | None = None,
) -> list[Post]:
    """Each post's topic and notes, from the story and the person's own ideas."""
    zone = tz or ZoneInfo("UTC")
    n = len(slots)
    posts: list[Post] = []
    for k, (at, event) in enumerate(slots, start=1):
        idea = part.ideas[k - 1].strip() if k <= len(part.ideas) else ""
        if part.story == "before_events":
            label = event or f"event {k}"
            topic = f"{part.theme}: before {label}"
            role = (
                f"Goes out {_plural(part.schedule.lead_hours, 'hour', 'hours')} before "
                f"{label} ({_less_hours(at, -part.schedule.lead_hours, zone):%d %b, %H:%M}). "
                "Build excitement for it and tie it to the brand. Use only names, logos and "
                "pictures the brand may use: team, league and event marks belong to their owners."
            )
        else:
            topic, role = _role(part.story, k, n, part.theme)
        if idea:
            topic = f"{part.theme}: {idea}"
            role = f"{role} This post's idea: {idea}."
        earlier = [p.topic for p in posts][-MAX_EARLIER:]
        lines = [f'Post {k} of {n} in the series "{name}" ({STORY_LABEL[part.story]}).', role]
        if part.notes:
            lines.append(f"About the series: {part.notes.strip()}")
        if earlier:
            lines.append("Earlier posts in the series: " + "; ".join(earlier) + ".")
        posts.append(Post(k, at, topic[:300], "\n".join(lines), event))
    return posts


def plan_part(
    part: Part, name: str, first_day: date, now_local: datetime, tz: ZoneInfo | None = None
) -> PartPlan:
    """The posts of one series, in order, without the past ones (named in ``left_out``)."""
    if part.channel not in calendar.CHANNEL_FORMATS:
        raise ProblemError(
            422, "unknown_channel", "unknown channel", sorted(calendar.CHANNEL_FORMATS)
        )
    if part.format not in calendar.CHANNEL_FORMATS[part.channel]:
        formats = calendar.CHANNEL_FORMATS[part.channel]
        raise ProblemError(
            422, "format_not_for_channel", f"{part.channel} takes {', '.join(formats)}", formats
        )
    if part.story == "before_events" and part.schedule.kind != "events":
        raise ProblemError(
            422, "events_needed", "a post before each event needs the list of events"
        )
    slots = _slots(part.schedule, first_day, now_local, tz)
    left_out: list[str] = []
    if len(slots) > MAX_POSTS:
        slots = slots[:MAX_POSTS]
        left_out.append(f"{name}: posts after the first {MAX_POSTS}; add another series for those.")
    past = [s for s in slots if s[0] <= now_local]
    if past:
        left_out.append(f"{name}: {_plural(len(past), 'post', 'posts')} on a time already past.")
    slots = [s for s in slots if s[0] > now_local]
    horizon = now_local.date() + timedelta(days=MAX_DAYS_AHEAD)
    far = [s for s in slots if s[0].date() > horizon]
    if far:
        left_out.append(f"{name}: {_plural(len(far), 'post', 'posts')} more than two years ahead.")
        slots = [s for s in slots if s[0].date() <= horizon]
    if not slots:
        raise ProblemError(
            422, "no_posts", f"“{name}” has no posts ahead: check its days and dates", left_out
        )
    if part.story == "build_up" and len(slots) < 2:
        raise ProblemError(422, "build_up_too_short", "a build-up needs a teaser and a reveal")
    return PartPlan(part, outline(part, slots, name, tz), left_out)


def plan(
    parts: Sequence[Part],
    now_local: datetime,
    after: date | None = None,
    from_day: date | None = None,
    tz: ZoneInfo | None = None,
) -> list[PartPlan]:
    """Every series in order; one with no start day starts the day after the one before ends
    (the first: the day after ``after``, else ``from_day`` when that is ahead, else today).
    Times are wall clock in ``tz`` (the brand's zone; UTC when not given), which an event's
    lead is counted in as real hours."""
    if not parts:
        raise ProblemError(422, "series_needed", "add at least one series of posts")
    if len(parts) > MAX_PARTS:
        raise ProblemError(422, "too_many_series", f"at most {MAX_PARTS} series at once")
    out: list[PartPlan] = []
    previous_end = after
    today = now_local.date()
    opening = max(from_day, today) if from_day else today
    for i, part in enumerate(parts, start=1):
        name = part.name.strip() or f"Part {i}"
        first_day = part.schedule.start_date or (
            previous_end + timedelta(days=1) if previous_end else opening
        )
        made = plan_part(part, name, first_day, now_local, tz)
        out.append(made)
        previous_end = made.posts[-1].planned_local.date()
    return out


async def _brand(session: AsyncSession, brand_id: UUID) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person plans a post series")
    return ctx.user_id


async def preview(
    session: AsyncSession,
    brand_id: UUID,
    parts: Sequence[Part],
    *,
    now: datetime,
    campaign_id: UUID | None = None,
) -> list[PartPlan]:
    """The days and topics the series would plan, without planning anything. On a campaign,
    a series with no start day starts the day after the campaign's last series, or on the
    campaign's first day when it has none yet, and a series that would start before the
    campaign does is refused here, before anything is shown as plannable."""
    brand = await _brand(session, brand_id)
    tz = calendar.zone(brand)
    now_local = now.astimezone(tz).replace(tzinfo=None)
    if campaign_id is None:
        return plan(parts, now_local, tz=tz)
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    after = await _last_day(session, brand_id, campaign_id)
    plans = plan(parts, now_local, after, campaign.start_date, tz)
    first = plans[0].posts[0].planned_local.date()
    if first < campaign.start_date:
        raise ProblemError(
            422,
            "outside_campaign_dates",
            f"The series would start on {_day(first)}, before the campaign starts on "
            f"{_day(campaign.start_date)}: leave First day empty or choose a day from "
            f"{_day(campaign.start_date)}.",
            {"start_date": str(campaign.start_date), "first_post": str(first)},
        )
    return plans


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


async def _last_day(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> date | None:
    last: datetime | None = await session.scalar(
        select(func.max(CalendarEntry.planned_at)).where(
            CalendarEntry.brand_id == brand_id,
            CalendarEntry.campaign_id == campaign_id,
            CalendarEntry.series_id.is_not(None),
            CalendarEntry.status != "cancelled",
        )
    )
    if last is None:
        return None
    brand = await _brand(session, brand_id)
    return last.astimezone(calendar.zone(brand)).date()


async def _plan_entries(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign: Campaign,
    plans: Sequence[PartPlan],
    objective_id: UUID,
    kpi_key: str,
    first_part: int,
    user_id: UUID,
) -> tuple[list[PostSeries], int]:
    realm = await org_realm(session, ctx)
    made: list[PostSeries] = []
    count = 0
    for i, p in enumerate(plans):
        series = PostSeries(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            campaign_id=campaign.id,
            part=first_part + i,
            name=(p.part.name.strip() or f"Part {first_part + i}")[:200],
            story=p.part.story,
            theme=p.part.theme.strip()[:300],
            notes=p.part.notes.strip() if p.part.notes and p.part.notes.strip() else None,
            schedule_kind=p.part.schedule.kind,
            schedule=p.part.schedule.as_json(),
            channel=p.part.channel,
            format=p.part.format,
            objective_id=objective_id,
            kpi_key=kpi_key,
            post_count=len(p.posts),
            data_realm=realm,
            created_by=user_id,
        )
        session.add(series)
        await session.flush()
        for post in p.posts:
            entry = await calendar.create(
                session,
                ctx,
                brand_id,
                calendar.Fields(
                    topic=post.topic,
                    brief=post.brief,
                    objective_id=objective_id,
                    kpi_key=kpi_key,
                    campaign_id=campaign.id,
                    pillar_key=None,
                    audience_segment_id=None,
                    opportunity_id=None,
                    channel=p.part.channel,
                    format=p.part.format,
                    planned_local=post.planned_local,
                ),
                status="planned",
                reason=REASON,
            )
            entry.series_id = series.id
            entry.series_number = post.number
            count += 1
        made.append(series)
    await session.flush()
    return made, count


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    name: str,
    campaign_type: str,
    description: str | None,
    objective_id: UUID,
    kpi_key: str,
    parts: Sequence[Part],
    now: datetime,
) -> Made:
    """A new planned campaign with its series and every post on the Calendar."""
    user_id = _person(ctx)
    plans = await preview(session, brand_id, parts, now=now)
    days = [post.planned_local.date() for p in plans for post in p.posts]
    campaign = await campaigns.create(
        session,
        ctx,
        brand_id,
        campaigns.Fields(
            name=name,
            campaign_type=campaign_type,
            description=description,
            start_date=min(days),
            end_date=max(days),
            parent_id=None,
            objective_ids=[objective_id],
            kpi_keys=[kpi_key],
            strategy_id=None,
        ),
    )
    series, count = await _plan_entries(
        session, ctx, brand_id, campaign, plans, objective_id, kpi_key, 1, user_id
    )
    left_out = [line for p in plans for line in p.left_out]
    await _audit(session, ctx, brand_id, campaign, series, count, left_out)
    return Made(campaign, series, count, left_out)


async def add(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    part: Part,
    *,
    objective_id: UUID | None,
    kpi_key: str | None,
    now: datetime,
) -> Made:
    """A follow-up series on a campaign; with no start day, the day after its last series."""
    user_id = _person(ctx)
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)  # one at a time
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    if campaign.status in campaigns.FINISHED:
        raise ProblemError(409, "campaign_finished", f"the campaign is {campaign.status}")
    goal = objective_id or (campaign.objective_ids[0] if campaign.objective_ids else None)
    kpi = kpi_key or (campaign.kpi_keys[0] if campaign.kpi_keys else None)
    if goal is None or kpi is None:
        raise ProblemError(
            422, "goal_needed", "this campaign has no goal or number yet: choose them for its posts"
        )
    # The preview refuses a series that starts before the campaign does.
    (p,) = await preview(session, brand_id, [part], now=now, campaign_id=campaign.id)
    last = p.posts[-1].planned_local.date()
    left_out = list(p.left_out)
    notes: list[str] = []
    if campaign.end_date is not None and last > campaign.end_date:
        await campaigns.update(session, ctx, brand_id, campaign.id, {"end_date": last})
        notes.append(f"The campaign now ends on {_day(last)}, with its last post.")
    parts_so_far = await session.scalar(
        select(func.coalesce(func.max(PostSeries.part), 0)).where(
            PostSeries.campaign_id == campaign.id
        )
    )
    series, count = await _plan_entries(
        session, ctx, brand_id, campaign, [p], goal, kpi, int(parts_so_far or 0) + 1, user_id
    )
    await _audit(session, ctx, brand_id, campaign, series, count, left_out + notes)
    return Made(campaign, series, count, left_out, notes)


async def _audit(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign: Campaign,
    series: Sequence[PostSeries],
    count: int,
    left_out: list[str],
) -> None:
    await audit.record(
        session,
        ctx,
        "campaign.series_planned",
        "campaign",
        campaign.id,
        {
            "brand_id": str(brand_id),
            "rule": RULE,
            "series": [
                {"id": str(s.id), "part": s.part, "story": s.story, "posts": s.post_count}
                for s in series
            ],
            "posts_planned": count,
            "left_out": left_out,
        },
    )


async def of_campaign(
    session: AsyncSession, brand_id: UUID, campaign_id: UUID
) -> list[tuple[PostSeries, list[CalendarEntry]]]:
    """A campaign's series in order, each with its posts in order."""
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None or campaign.brand_id != brand_id:
        raise not_found("campaign")
    return (await of_campaigns(session, brand_id, [campaign_id])).get(campaign_id, [])


async def of_campaigns(
    session: AsyncSession, brand_id: UUID, campaign_ids: Sequence[UUID]
) -> dict[UUID, list[tuple[PostSeries, list[CalendarEntry]]]]:
    """The series of several campaigns of the brand at once (two queries, however many
    campaigns: a list page reads them together), each campaign's in order with its posts in
    order. A campaign of another brand, or one without series, is left out."""
    if not campaign_ids:
        return {}
    series = list(
        await session.scalars(
            select(PostSeries)
            .where(PostSeries.brand_id == brand_id, PostSeries.campaign_id.in_(campaign_ids))
            .order_by(PostSeries.campaign_id, PostSeries.part)
        )
    )
    entries = list(
        await session.scalars(
            select(CalendarEntry)
            .where(
                CalendarEntry.brand_id == brand_id,
                CalendarEntry.series_id.in_([s.id for s in series]),
            )
            .order_by(CalendarEntry.series_number)
        )
    )
    posts: dict[UUID, list[CalendarEntry]] = {}
    for e in entries:
        if e.series_id is not None:
            posts.setdefault(e.series_id, []).append(e)
    out: dict[UUID, list[tuple[PostSeries, list[CalendarEntry]]]] = {}
    for x in series:
        if x.campaign_id is not None:
            out.setdefault(x.campaign_id, []).append((x, posts.get(x.id, [])))
    return out
