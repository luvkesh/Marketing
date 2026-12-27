"""The content calendar (backlog 3.5.1; PRD PLN-02, PLN-03).

Rules, in code:

- Every entry serves an active objective of the brand and is judged by a KPI from the
  registry (P3 exit 3). A campaign, pillar, audience segment and opportunity are optional;
  when given they must be the brand's, a campaign must be open and its dates must include
  the planned day, and a pillar must belong to an approved strategy covering that day.
- The time is planned in the brand's time zone and stored as an instant (UTC) with the zone.
- Every change writes a revision with the entry before and after, who made it (a person or
  an agent execution, never anyone else) and why. Edits and cancellations need a reason.
  Revisions are append-only: the app role cannot update or delete them (migration 0043).
- Changes name the version they were made on, so two people cannot overwrite each other.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import ColumnElement, Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.measurement.registry import registry
from mos.objectives.models import BusinessObjective
from mos.opportunities.models import ContentOpportunity
from mos.planning import strategy as strategies
from mos.planning.models import CalendarEntry, CalendarEntryRevision, Campaign
from mos.research.service import org_realm
from mos.tenancy.models import Brand

# Channels and the formats each takes. Most prominent channels in India first; TikTok is not
# available in India. A channel here is planning only: publishing to it comes with P4.
CHANNEL_FORMATS: dict[str, tuple[str, ...]] = {
    "instagram": ("post", "carousel", "reel", "story"),
    "facebook": ("post", "video", "reel", "story"),
    "youtube": ("video", "short", "live"),
    "whatsapp": ("broadcast", "status"),
    "linkedin": ("post", "article", "video", "document"),
    "x": ("post", "thread"),
    "email": ("newsletter", "campaign_email"),
    "website": ("blog_post", "landing_page"),
    # Connected with a pasted token (mos.integrations.token_sign_in); text posts for now.
    "mastodon": ("post",),
    "discord": ("post",),
    "bluesky": ("post",),
    "telegram": ("post",),
    "viber": ("post",),
    "line": ("post",),
}
TRANSITIONS: dict[str, frozenset[str]] = {
    "idea": frozenset({"planned", "cancelled"}),
    "planned": frozenset({"idea", "in_production", "cancelled"}),
    "in_production": frozenset({"planned", "ready", "cancelled"}),
    "ready": frozenset({"in_production", "cancelled"}),
    "cancelled": frozenset({"idea"}),
}
MAX_RANGE_DAYS = 400
# The most entries one list answer carries.
ENTRIES_MAX = 1000
SNAPSHOT = (
    "topic",
    "brief",
    "objective_id",
    "kpi_key",
    "campaign_id",
    "strategy_id",
    "pillar_key",
    "audience_segment_id",
    "opportunity_id",
    "channel",
    "format",
    "planned_at",
    "timezone",
    "status",
)


@dataclass
class Fields:
    topic: str
    brief: str | None
    objective_id: UUID
    kpi_key: str
    campaign_id: UUID | None
    pillar_key: str | None
    audience_segment_id: UUID | None
    opportunity_id: UUID | None
    channel: str
    format: str
    # Wall-clock time in the brand's time zone.
    planned_local: datetime


def zone(brand: Brand) -> ZoneInfo:
    try:
        return ZoneInfo(brand.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ProblemError(
            422, "invalid_timezone", f"the brand's time zone {brand.timezone!r} is not known"
        ) from None


def to_instant(local: datetime, tz: ZoneInfo) -> datetime:
    """A wall-clock time in ``tz`` as a UTC instant."""
    return local.replace(tzinfo=None).replace(tzinfo=tz).astimezone(UTC)


def skipped_time(local: datetime, tz: ZoneInfo) -> str | None:
    """Why ``local`` cannot be planned in ``tz`` when the clocks jump past it that night
    (02:30 on the day New York springs forward), in words a person can act on; else None."""
    wall = local.replace(tzinfo=None)
    back = wall.replace(tzinfo=tz).astimezone(UTC).astimezone(tz).replace(tzinfo=None)
    if back == wall:
        return None
    return (
        f"{wall:%H:%M} doesn't happen on {wall.day} {wall:%B %Y} in {tz.key}, because the "
        f"clocks go forward that night. Pick another time, such as {back:%H:%M}."
    )


def planned_instant(local: datetime, tz: ZoneInfo) -> datetime:
    """A planned wall-clock time as a UTC instant. A time the clocks skip is refused
    (422 ``time_does_not_exist``) rather than moved without a word. A time that happens
    twice (01:30 on the night the clocks go back) is the first of the two (``fold=0``),
    which is when the hour is first reached."""
    reason = skipped_time(local, tz)
    if reason is not None:
        raise ProblemError(422, "time_does_not_exist", reason)
    return to_instant(local, tz)


def local_of(entry: CalendarEntry) -> datetime:
    """The planned wall-clock time in the zone it was planned in, without the offset."""
    return entry.planned_at.astimezone(ZoneInfo(entry.timezone)).replace(tzinfo=None)


def snapshot(entry: CalendarEntry) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in SNAPSHOT:
        value = getattr(entry, key)
        if isinstance(value, UUID):
            value = str(value)
        elif isinstance(value, datetime):
            value = value.astimezone(UTC).isoformat()
        out[key] = value
    return out


async def _brand(session: AsyncSession, brand_id: UUID) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


async def get(session: AsyncSession, brand_id: UUID, entry_id: UUID) -> CalendarEntry:
    entry = await session.get(CalendarEntry, entry_id)
    if entry is None or entry.brand_id != brand_id:
        raise not_found("calendar entry")
    return entry


async def _check(
    session: AsyncSession,
    brand_id: UUID,
    fields: Fields,
    entry: CalendarEntry | None,
) -> UUID | None:
    """Checks the links; returns the strategy version the pillar comes from."""
    formats = CHANNEL_FORMATS.get(fields.channel)
    if formats is None:
        raise ProblemError(
            422,
            "unknown_channel",
            "this channel is not one the app can plan posts for",
            sorted(CHANNEL_FORMATS),
        )
    if fields.format not in formats:
        raise ProblemError(
            422, "format_not_for_channel", f"{fields.channel} takes {', '.join(formats)}", formats
        )
    day = fields.planned_local.date()
    moved = entry is None or local_of(entry).date() != day

    if entry is None or entry.objective_id != fields.objective_id:
        objective = await session.get(BusinessObjective, fields.objective_id)
        if objective is None or objective.brand_id != brand_id:
            raise ProblemError(422, "objective_not_found", "unknown objective for this brand")
        if objective.status != "active":
            raise ProblemError(422, "objective_not_active", "link an active objective")
    if registry().get(fields.kpi_key) is None:
        raise ProblemError(422, "unknown_kpi", "KPIs must be in the registry", [fields.kpi_key])

    if fields.campaign_id is not None and (
        moved or entry is None or entry.campaign_id != fields.campaign_id
    ):
        campaign = await session.get(Campaign, fields.campaign_id)
        if campaign is None or campaign.brand_id != brand_id:
            raise ProblemError(422, "campaign_not_found", "unknown campaign for this brand")
        if campaign.status in ("completed", "cancelled"):
            raise ProblemError(422, "campaign_finished", f"the campaign is {campaign.status}")
        if day < campaign.start_date or (campaign.end_date is not None and day > campaign.end_date):
            raise ProblemError(
                422,
                "outside_campaign_dates",
                "the planned day is outside the campaign's dates",
                {"start_date": str(campaign.start_date), "end_date": str(campaign.end_date)},
            )

    if fields.audience_segment_id is not None and (
        entry is None or entry.audience_segment_id != fields.audience_segment_id
    ):
        segment = await session.get(AudienceSegment, fields.audience_segment_id)
        if segment is None or segment.brand_id != brand_id or segment.status == "archived":
            raise ProblemError(422, "segment_not_found", "unknown audience segment for this brand")

    if fields.opportunity_id is not None and (
        entry is None or entry.opportunity_id != fields.opportunity_id
    ):
        opportunity = await session.get(ContentOpportunity, fields.opportunity_id)
        if opportunity is None or opportunity.brand_id != brand_id:
            raise ProblemError(422, "opportunity_not_found", "unknown opportunity for this brand")
        if opportunity.status == "rejected":
            raise ProblemError(422, "opportunity_rejected", "the opportunity was rejected")

    if fields.pillar_key is None:
        return None
    if entry is not None and not moved and entry.pillar_key == fields.pillar_key:
        return entry.strategy_id
    for strategy in await strategies.covering(session, brand_id, day):
        if any(p.get("key") == fields.pillar_key for p in strategy.pillars):
            return strategy.id
    raise ProblemError(
        422,
        "pillar_not_in_strategy",
        "the pillar is not in an approved strategy covering the planned day",
        fields.pillar_key,
    )


async def check_fields(session: AsyncSession, brand_id: UUID, fields: Fields) -> None:
    """The rules a new entry must meet, without making it (monthly plans check each item)."""
    await _check(session, brand_id, fields, None)


async def _revise(
    session: AsyncSession,
    ctx: OrgContext,
    entry: CalendarEntry,
    *,
    change: str,
    before: dict[str, Any] | None,
    reason: str | None,
    proposal_id: UUID | None = None,
) -> CalendarEntryRevision:
    after = snapshot(entry)
    changed = sorted(k for k in SNAPSHOT if before is None or before.get(k) != after[k])
    if ctx.actor_type == "user" and (ctx.user_id or ctx.actor_id):
        actor: dict[str, Any] = {"actor_type": "user", "user_id": ctx.user_id or ctx.actor_id}
    elif ctx.actor_type == "agent" and ctx.actor_id:
        actor = {"actor_type": "agent", "agent_execution_id": ctx.actor_id}
    else:
        raise ProblemError(
            403, "person_or_agent_required", "calendar changes name a person or an agent run"
        )
    revision = CalendarEntryRevision(
        organization_id=entry.organization_id,
        brand_id=entry.brand_id,
        entry_id=entry.id,
        version=entry.version,
        change=change,
        changed_fields=changed if before is not None else [],
        before=before,
        after=after,
        reason=reason,
        proposal_id=proposal_id,
        **actor,
    )
    session.add(revision)
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"calendar.entry_{change if change != 'status' else 'status_changed'}",
        "calendar_entry",
        entry.id,
        {
            "brand_id": str(entry.brand_id),
            "version": entry.version,
            "fields": revision.changed_fields,
            "status": entry.status,
            "reason": reason,
            "proposal_id": str(proposal_id) if proposal_id else None,
        },
    )
    return revision


def _clean(reason: str | None) -> str | None:
    return reason.strip() if reason and reason.strip() else None


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    fields: Fields,
    *,
    status: str = "planned",
    reason: str | None = None,
    plan_id: UUID | None = None,
) -> CalendarEntry:
    if status not in ("idea", "planned"):
        raise ProblemError(422, "invalid_status", "a new entry is an idea or planned")
    brand = await _brand(session, brand_id)
    tz = zone(brand)
    strategy_id = await _check(session, brand_id, fields, None)
    entry = CalendarEntry(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        topic=fields.topic,
        brief=fields.brief,
        objective_id=fields.objective_id,
        kpi_key=fields.kpi_key,
        campaign_id=fields.campaign_id,
        strategy_id=strategy_id,
        pillar_key=fields.pillar_key,
        audience_segment_id=fields.audience_segment_id,
        opportunity_id=fields.opportunity_id,
        channel=fields.channel,
        format=fields.format,
        planned_at=planned_instant(fields.planned_local, tz),
        timezone=brand.timezone,
        status=status,
        version=1,
        data_realm=await org_realm(session, ctx),
        created_by_type="user" if ctx.actor_type == "user" else "agent",
        created_by_id=ctx.actor_id,
        plan_id=plan_id,
    )
    session.add(entry)
    await session.flush()
    await _revise(session, ctx, entry, change="created", before=None, reason=_clean(reason))
    return entry


async def locked(
    session: AsyncSession, brand_id: UUID, entry_id: UUID, version: int
) -> CalendarEntry:
    entry = await session.get(CalendarEntry, entry_id, with_for_update=True)
    if entry is None or entry.brand_id != brand_id:
        raise not_found("calendar entry")
    if entry.version != version:
        raise ProblemError(
            409,
            "concurrent_change",
            "the entry changed since you loaded it",
            {"version": entry.version},
        )
    return entry


EDITABLE = (
    "topic",
    "brief",
    "objective_id",
    "kpi_key",
    "campaign_id",
    "pillar_key",
    "audience_segment_id",
    "opportunity_id",
    "channel",
    "format",
)


async def plan_edit(
    session: AsyncSession, brand_id: UUID, entry: CalendarEntry, changes: dict[str, Any]
) -> dict[str, Any]:
    """Checks an edit against the rules without applying it: the entry's attributes and
    their new values (``planned_local`` becomes ``planned_at`` and ``timezone``)."""
    unknown = sorted(set(changes) - {*EDITABLE, "planned_local"})
    if unknown:
        raise ProblemError(422, "validation_failed", "these fields cannot be changed", unknown)
    if entry.status == "cancelled":
        raise ProblemError(409, "entry_cancelled", "restore the entry as an idea first")
    brand = await _brand(session, brand_id)
    tz = zone(brand)
    fields = Fields(
        **{key: changes.get(key, getattr(entry, key)) for key in EDITABLE},
        planned_local=changes.get("planned_local", local_of(entry)),
    )
    values: dict[str, Any] = {key: getattr(fields, key) for key in EDITABLE}
    values["strategy_id"] = await _check(session, brand_id, fields, entry)
    if "planned_local" in changes:
        values["planned_at"] = planned_instant(fields.planned_local, tz)
        values["timezone"] = brand.timezone
    return values


def changes_anything(entry: CalendarEntry, values: dict[str, Any]) -> bool:
    return any(getattr(entry, key) != value for key, value in values.items())


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    entry_id: UUID,
    *,
    version: int,
    changes: dict[str, Any],
    reason: str | None,
    proposal_id: UUID | None = None,
) -> CalendarEntry:
    """Changes the fields given. Returns the entry unchanged, with no revision, when nothing
    actually changes."""
    why = _clean(reason)
    if why is None:
        raise ProblemError(422, "reason_required", "say why the entry changes")
    entry = await locked(session, brand_id, entry_id, version)
    values = await plan_edit(session, brand_id, entry, changes)
    if not changes_anything(entry, values):
        return entry
    before = snapshot(entry)
    for key, value in values.items():
        setattr(entry, key, value)
    entry.version += 1
    await session.flush()
    await _revise(
        session, ctx, entry, change="edited", before=before, reason=why, proposal_id=proposal_id
    )
    return entry


def check_move(entry: CalendarEntry, target: str, reason: str | None) -> None:
    current = entry.status
    if target not in TRANSITIONS[current]:
        raise ProblemError(
            409,
            "invalid_transition",
            f"a {current.replace('_', ' ')} entry cannot become {target.replace('_', ' ')}",
            {"allowed": sorted(TRANSITIONS[current])},
        )
    if target == "cancelled" and _clean(reason) is None:
        raise ProblemError(422, "reason_required", "say why the entry is cancelled")


async def move(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    entry_id: UUID,
    *,
    version: int,
    target: str,
    reason: str | None,
    proposal_id: UUID | None = None,
) -> CalendarEntry:
    why = _clean(reason)
    entry = await locked(session, brand_id, entry_id, version)
    check_move(entry, target, why)
    before = snapshot(entry)
    entry.status = target
    entry.version += 1
    await session.flush()
    await _revise(
        session, ctx, entry, change="status", before=before, reason=why, proposal_id=proposal_id
    )
    return entry


# How far along the work for an entry is. The Studio and publishing move an entry forward as
# its brief, versions and posts are made (``advance``); they never move it back.
PROGRESS = {"idea": 0, "planned": 1, "in_production": 2, "ready": 3}
ADVANCES = ("in_production", "ready")


async def advance(
    session: AsyncSession,
    ctx: OrgContext,
    entry_id: UUID,
    target: str,
    *,
    reason: str,
) -> CalendarEntry | None:
    """Moves an entry forward to ``target`` because work for it moved on: ``in_production``
    when its brief is started, ``ready`` when its post is approved or scheduled. Does
    nothing when the entry is already that far (or further) or was cancelled: the work never
    moves it back and never brings a cancelled entry back. Writes a revision and an audit
    event like a person's move. Returns the entry when it moved.

    Only a person or an agent run can be named on a revision; for anyone else (a system
    job) the entry is left as it is."""
    if target not in ADVANCES:
        raise ValueError(f"an entry advances only to {ADVANCES}, not {target!r}")
    if not (
        (ctx.actor_type == "user" and (ctx.user_id or ctx.actor_id))
        or (ctx.actor_type == "agent" and ctx.actor_id)
    ):
        return None
    entry = await session.get(CalendarEntry, entry_id, with_for_update=True)
    if entry is None or entry.status == "cancelled":
        return None
    if PROGRESS.get(entry.status, len(PROGRESS)) >= PROGRESS[target]:
        return None
    before = snapshot(entry)
    entry.status = target
    entry.version += 1
    await session.flush()
    await _revise(session, ctx, entry, change="status", before=before, reason=reason)
    return entry


async def follow_post(
    session: AsyncSession, ctx: OrgContext, entry_id: UUID, when: datetime, *, reason: str
) -> CalendarEntry | None:
    """Moves an entry to the time its post goes out, when the post was scheduled or moved to
    another time than the entry's, so the calendar shows the post on the day it goes out. An
    edit like a person's (revision, audit event, the same rules: a move outside the entry's
    campaign is refused). Does nothing for a cancelled entry or one already at that time."""
    entry = await session.get(CalendarEntry, entry_id)
    if entry is None or entry.status == "cancelled" or entry.planned_at == when:
        return None
    local = when.astimezone(zone(await _brand(session, entry.brand_id))).replace(tzinfo=None)
    return await update(
        session,
        ctx,
        entry.brand_id,
        entry.id,
        version=entry.version,
        changes={"planned_local": local},
        reason=reason,
    )


def local_range(tz: ZoneInfo, start: date, end: date) -> tuple[datetime, datetime]:
    """The UTC instants from the start of ``start`` to the end of ``end`` in ``tz``."""
    if end < start:
        raise ProblemError(422, "invalid_period", "the range must end on or after its start")
    if (end - start).days >= MAX_RANGE_DAYS:
        raise ProblemError(422, "range_too_long", f"at most {MAX_RANGE_DAYS} days at a time")
    return (
        to_instant(datetime.combine(start, time.min), tz),
        to_instant(datetime.combine(end + timedelta(days=1), time.min), tz),
    )


def _local_day() -> ColumnElement[date]:
    """The entry's wall-clock day in the zone it was planned in, in SQL."""
    return cast(func.timezone(CalendarEntry.timezone, CalendarEntry.planned_at), Date)


def _on_days(brand: Brand, start: date, end: date) -> tuple[ColumnElement[bool], ...]:
    """Entries whose own wall-clock day is between ``start`` and ``end`` (both included).

    The calendar shows each entry on the day it was planned in its own zone. When the
    business later changes its zone, older entries keep theirs, so filtering by the brand's
    current zone would drop an entry from every grid (fetched for one month, shown on a day
    of the next). Filter and display use the same day. The instant bounds, wide enough for
    any zone (UTC-12 to UTC+14), keep the index on ``planned_at`` in use."""
    low, high = local_range(zone(brand), start, end)
    return (
        CalendarEntry.planned_at >= low - timedelta(days=2),
        CalendarEntry.planned_at < high + timedelta(days=2),
        _local_day() >= start,
        _local_day() <= end,
    )


async def entries(
    session: AsyncSession,
    brand_id: UUID,
    *,
    start: date,
    end: date,
    statuses: Sequence[str] | None = None,
    campaign_id: UUID | None = None,
    channel: str | None = None,
    limit: int = ENTRIES_MAX,
) -> list[CalendarEntry]:
    """Entries planned between two days of the brand's calendar (both included), in time
    order: the first ``limit``. :func:`day_counts` says how many there are in all, so a
    page that got fewer says so instead of showing the rest as empty days. The day is the
    entry's own wall-clock day, as ``planned_local`` shows it (see :func:`_on_days`)."""
    query = select(CalendarEntry).where(
        CalendarEntry.brand_id == brand_id, *_on_days(await _brand(session, brand_id), start, end)
    )
    if statuses:
        query = query.where(CalendarEntry.status.in_(statuses))
    if campaign_id is not None:
        query = query.where(CalendarEntry.campaign_id == campaign_id)
    if channel is not None:
        query = query.where(CalendarEntry.channel == channel)
    rows = await session.scalars(
        query.order_by(CalendarEntry.planned_at, CalendarEntry.id).limit(limit)
    )
    return list(rows)


@dataclass(frozen=True)
class DayCount:
    day: date
    channel: str
    status: str
    entries: int


async def day_counts(
    session: AsyncSession, brand_id: UUID, *, start: date, end: date
) -> list[DayCount]:
    """How many entries each day of the range has, per channel and status, counted in the
    database (no cap), so totals and gaps are right however full the calendar is. The day
    is the entry's own wall-clock day, as ``planned_local`` shows it."""
    day = _local_day()
    rows = await session.execute(
        select(day, CalendarEntry.channel, CalendarEntry.status, func.count())
        .where(
            CalendarEntry.brand_id == brand_id,
            *_on_days(await _brand(session, brand_id), start, end),
        )
        .group_by(day, CalendarEntry.channel, CalendarEntry.status)
        .order_by(day, CalendarEntry.channel, CalendarEntry.status)
    )
    return [DayCount(d, c, st, n) for d, c, st, n in rows.all()]


async def revisions(
    session: AsyncSession, brand_id: UUID, entry_id: UUID
) -> list[CalendarEntryRevision]:
    await get(session, brand_id, entry_id)
    rows = await session.scalars(
        select(CalendarEntryRevision)
        .where(CalendarEntryRevision.entry_id == entry_id)
        .order_by(CalendarEntryRevision.version)
    )
    return list(rows)
