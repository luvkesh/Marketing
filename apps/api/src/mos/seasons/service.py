"""Festivals and seasons (growth backlog G.6.1, G.6.2).

Each event has its dates and how many days ahead to plan (``lead_days``). ``season-plan@2``
works out, in code, when to start planning (``lead_days`` before it starts), when the brief
should be ready (half way) and when the first post should go out (a week before, or the day
before for a short lead), for events in the next 120 days, and counts the calendar entries
planned for the event: not cancelled, between the start of planning and the event's end, and
naming the event in their topic or brief (``@1`` counted every entry in that window, so one
post made every overlapping event look planned). A person adds posts to the calendar from an
event; the entry's topic starts as the event's name and its note names the event and dates.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.planning import calendar
from mos.seasons.models import KINDS, MAX_LEAD_DAYS, SeasonEvent

RULE = "season-plan@2"
HORIZON_DAYS = 120
STARTER = Path(__file__).with_name("starter.yaml")


@dataclass(frozen=True)
class EventIn:
    name: str
    kind: str
    starts_on: date
    ends_on: date
    lead_days: int
    regions: list[str]
    note: str | None


@dataclass(frozen=True)
class Plan:
    plan_from: date
    brief_by: date
    publish_by: date
    # The day it is late for: "plan", "brief", "publish" or None while there is time.
    behind: str | None
    planned_entries: int


@dataclass(frozen=True)
class Upcoming:
    event: SeasonEvent
    plan: Plan


@dataclass(frozen=True)
class StarterList:
    key: str
    label: str
    events: list[dict[str, Any]]


@cache
def starter_lists() -> dict[str, StarterList]:
    loaded = yaml.safe_load(STARTER.read_text())
    return {
        key: StarterList(key, str(body["label"]), list(body["events"]))
        for key, body in loaded["lists"].items()
    }


def person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person keeps the festival list")
    return ctx.user_id


def _check(e: EventIn) -> EventIn:
    name = " ".join(e.name.split())
    if not name:
        raise ProblemError(422, "validation_failed", "give the event a name")
    if e.kind not in KINDS:
        raise ProblemError(422, "validation_failed", f"kind is one of {', '.join(KINDS)}")
    if e.ends_on < e.starts_on:
        raise ProblemError(422, "ends_before_start", "an event ends on or after its first day")
    if (e.ends_on - e.starts_on).days > HORIZON_DAYS:
        raise ProblemError(422, "too_long", f"an event lasts at most {HORIZON_DAYS} days")
    if not 0 <= e.lead_days <= MAX_LEAD_DAYS:
        raise ProblemError(422, "validation_failed", f"plan 0 to {MAX_LEAD_DAYS} days ahead")
    regions = sorted({r.strip().upper() for r in e.regions if r.strip()})
    note = e.note.strip() if e.note else None
    return EventIn(name, e.kind, e.starts_on, e.ends_on, e.lead_days, regions, note or None)


def _body(row: SeasonEvent) -> dict[str, Any]:
    return {
        "name": row.name,
        "kind": row.kind,
        "starts_on": row.starts_on.isoformat(),
        "ends_on": row.ends_on.isoformat(),
        "lead_days": row.lead_days,
        "regions": list(row.regions),
        "source": row.source,
        "status": row.status,
    }


async def add(session: AsyncSession, ctx: OrgContext, brand_id: UUID, e: EventIn) -> SeasonEvent:
    who = person(ctx)
    e = _check(e)
    row = SeasonEvent(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=e.name,
        kind=e.kind,
        starts_on=e.starts_on,
        ends_on=e.ends_on,
        regions=e.regions,
        lead_days=e.lead_days,
        note=e.note,
        source="person",
        status="active",
        created_by=who,
        updated_by=who,
    )
    session.add(row)
    await session.flush()
    await audit.record(session, ctx, "seasons.event.added", "season_event", row.id, _body(row))
    return row


async def starter_keys(session: AsyncSession, brand_id: UUID) -> set[str]:
    """The starter dates the brand has (or had and removed: those stay removed)."""
    return {
        key
        for key in await session.scalars(
            select(SeasonEvent.starter_key).where(
                SeasonEvent.brand_id == brand_id, SeasonEvent.starter_key.is_not(None)
            )
        )
        if key is not None
    }


async def add_starter(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, list_key: str
) -> list[SeasonEvent]:
    """Adds a starter list's dates the brand does not have yet (one removed stays removed)."""
    who = person(ctx)
    found = starter_lists().get(list_key)
    if found is None:
        raise ProblemError(
            422, "unknown_starter_list", "no such starter list", sorted(starter_lists())
        )
    have = await starter_keys(session, brand_id)
    added: list[SeasonEvent] = []
    for item in found.events:
        if item["key"] in have:
            continue
        starts = item["starts"]
        row = SeasonEvent(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            name=str(item["name"]),
            kind=str(item["kind"]),
            starts_on=starts,
            ends_on=item.get("ends", starts),
            regions=list(item.get("regions", [])),
            lead_days=int(item["lead_days"]),
            note=item.get("note"),
            source="starter",
            starter_key=str(item["key"]),
            status="active",
            created_by=who,
            updated_by=who,
        )
        session.add(row)
        added.append(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "starter_in_progress", "these dates are being added") from None
    if added:
        await audit.record(
            session,
            ctx,
            "seasons.starter.added",
            "brand",
            brand_id,
            {"list": list_key, "added": len(added)},
        )
    return added


async def get(session: AsyncSession, brand_id: UUID, event_id: UUID) -> SeasonEvent:
    row = await session.get(SeasonEvent, event_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("season event")
    return row


async def change(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, event_id: UUID, e: EventIn
) -> SeasonEvent:
    who = person(ctx)
    row = await get(session, brand_id, event_id)
    if row.status == "removed":
        raise ProblemError(409, "event_removed", "the event was removed")
    e = _check(e)
    before = _body(row)
    row.name, row.kind, row.starts_on, row.ends_on = e.name, e.kind, e.starts_on, e.ends_on
    row.lead_days, row.regions, row.note, row.updated_by = e.lead_days, e.regions, e.note, who
    await session.flush()
    await session.refresh(row)
    await audit.record(
        session,
        ctx,
        "seasons.event.changed",
        "season_event",
        row.id,
        {"before": before, "after": _body(row)},
    )
    return row


async def remove(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, event_id: UUID
) -> SeasonEvent:
    who = person(ctx)
    row = await get(session, brand_id, event_id)
    if row.status != "removed":
        row.status, row.removed_at, row.updated_by = "removed", datetime.now(UTC), who
        await session.flush()
        await session.refresh(row)
        await audit.record(session, ctx, "seasons.event.removed", "season_event", row.id, {})
    return row


def plan_for(row: SeasonEvent, today: date, planned_entries: int = 0) -> Plan:
    """``season-plan@2`` for one event. Behind means the day passed with nothing planned:
    past the start of planning ("plan"), the brief day ("brief") or the publish day."""
    plan_from = row.starts_on - timedelta(days=row.lead_days)
    brief_by = row.starts_on - timedelta(days=row.lead_days // 2)
    publish_by = row.starts_on - timedelta(days=7 if row.lead_days >= 14 else 1)
    publish_by = max(publish_by, plan_from)
    # Late only while nothing is planned for it yet.
    behind: str | None = None
    if planned_entries == 0:
        if today > publish_by:
            behind = "publish"
        elif today > brief_by:
            behind = "brief"
        elif today > plan_from:
            behind = "plan"
    return Plan(plan_from, brief_by, publish_by, behind, planned_entries)


async def upcoming(session: AsyncSession, brand_id: UUID, today: date) -> list[Upcoming]:
    """Active events that have not ended and start within 120 days, soonest first, with how
    many calendar entries (not cancelled) for each fall between the start of planning and the
    end: an entry is for the event when its topic or brief names it (``mentions``)."""
    rows = list(
        await session.scalars(
            select(SeasonEvent)
            .where(
                SeasonEvent.brand_id == brand_id,
                SeasonEvent.status == "active",
                SeasonEvent.ends_on >= today,
                SeasonEvent.starts_on <= today + timedelta(days=HORIZON_DAYS),
            )
            .order_by(SeasonEvent.starts_on, SeasonEvent.name)
        )
    )
    if not rows:
        return []
    first = min(r.starts_on - timedelta(days=r.lead_days) for r in rows)
    last = max(r.ends_on for r in rows)
    entries = await calendar.entries(session, brand_id, start=first, end=last)
    days = [
        (calendar.local_of(e).date(), f"{e.topic}\n{e.brief or ''}".casefold())
        for e in entries
        if e.status != "cancelled"
    ]
    out: list[Upcoming] = []
    for row in rows:
        start = row.starts_on - timedelta(days=row.lead_days)
        name = row.name.casefold().strip()
        count = sum(start <= d <= row.ends_on and name in words for d, words in days)
        out.append(Upcoming(row, plan_for(row, today, count)))
    return out


async def listed(
    session: AsyncSession, brand_id: UUID, include_removed: bool = False
) -> list[SeasonEvent]:
    q = select(SeasonEvent).where(SeasonEvent.brand_id == brand_id)
    if not include_removed:
        q = q.where(SeasonEvent.status == "active")
    return list(await session.scalars(q.order_by(SeasonEvent.starts_on, SeasonEvent.name)))
