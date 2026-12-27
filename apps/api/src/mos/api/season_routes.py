"""Festivals and seasons (growth backlog EG.6): the dates a brand plans around and, for
the next 120 days, when to plan, brief and publish (``season-plan@3``). Reading needs
``knowledge.read``; changing the list needs ``planning.write``, as the calendar does."""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.names import VisibleName
from mos.core.timezones import known_zone
from mos.seasons import service
from mos.seasons.models import MAX_LEAD_DAYS, MAX_NAME, MAX_REGIONS, SeasonEvent
from mos.tenancy.models import Brand

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["seasons"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
Kind = Literal["festival", "holiday", "travel_season", "sale"]
Region = Annotated[str, Field(pattern=r"^[A-Za-z]{2}(-[A-Za-z0-9]{1,3})?$")]


# How far from today an event's days may reach, either way.
EVENT_YEARS = 10


class SeasonEventIn(BaseModel):
    name: VisibleName = Field(min_length=1, max_length=MAX_NAME)
    kind: Kind
    starts_on: date
    ends_on: date | None = Field(default=None, description="The last day; the first when one day.")
    lead_days: int = Field(default=30, ge=0, le=MAX_LEAD_DAYS)
    regions: list[Region] = Field(default_factory=list, max_length=MAX_REGIONS)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("starts_on", "ends_on")
    @classmethod
    def _near(cls, value: date | None) -> date | None:
        """A day within ten years of today, so a typo such as 9999 is refused next to its
        own field (it was a "number or date out of range" naming none, bug t6-12)."""
        year = datetime.now(UTC).year
        if value is not None and not (year - EVENT_YEARS <= value.year <= year + EVENT_YEARS):
            raise ValueError(f"must be within {EVENT_YEARS} years of today")
        return value

    def to_service(self) -> service.EventIn:
        return service.EventIn(
            self.name,
            self.kind,
            self.starts_on,
            self.ends_on or self.starts_on,
            self.lead_days,
            list(self.regions),
            self.note,
        )


class StarterIn(BaseModel):
    list: str = Field(min_length=1, max_length=80)


class SeasonEventOut(BaseModel):
    id: UUID
    name: str
    kind: Kind
    starts_on: date
    ends_on: date
    lead_days: int
    regions: list[str]
    note: str | None
    source: Literal["starter", "person"]
    status: Literal["active", "removed"]
    updated_at: datetime


class PlanOut(BaseModel):
    plan_from: date
    brief_by: date
    publish_by: date
    behind: Literal["plan", "brief", "publish"] | None
    planned_entries: int
    rule: str = service.RULE


class UpcomingOut(BaseModel):
    event: SeasonEventOut
    plan: PlanOut


class StarterListOut(BaseModel):
    key: str
    label: str
    events: int
    to_add: int = Field(
        description="Dates of the list the brand never had (a removed one is not added again)."
    )
    removed: int = Field(
        default=0,
        description="Dates of the list the brand removed; restore them from the removed dates.",
    )


class StarterAddedOut(BaseModel):
    added: int


def event_out(row: SeasonEvent) -> SeasonEventOut:
    return SeasonEventOut.model_validate(row, from_attributes=True)


async def _today(session: Any, brand_id: UUID) -> date:
    brand = await session.get(Brand, brand_id)
    return datetime.now(known_zone(brand.timezone) if brand else UTC).date()


@router.get("/season-events", response_model=list[SeasonEventOut])
async def list_events(s: Read, maker: Maker, include_removed: bool = False) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [event_out(r) for r in await service.listed(session, s.brand_id, include_removed)]


@router.get("/season-events/upcoming", response_model=list[UpcomingOut])
async def upcoming(s: Read, maker: Maker) -> Any:
    """Events in the next 120 days (in the brand's time zone), soonest first, each with
    when to plan, brief and publish and how many calendar entries already fall in it."""
    async with tenant_session(s.ctx, maker) as session:
        found = await service.upcoming(session, s.brand_id, await _today(session, s.brand_id))
        return [
            UpcomingOut(
                event=event_out(u.event),
                plan=PlanOut.model_validate(u.plan, from_attributes=True),
            )
            for u in found
        ]


@router.get("/season-events/starter-lists", response_model=list[StarterListOut])
async def starter_lists(s: Read, maker: Maker) -> Any:
    """The starter lists with a date still to come (one whose dates have all passed is not
    offered, bug t2-10), each with how many of its dates the brand has not got or removed."""
    async with tenant_session(s.ctx, maker) as session:
        have = await service.starter_keys(session, s.brand_id)
        gone = await service.starter_keys(session, s.brand_id, removed_only=True)
        today = await _today(session, s.brand_id)
    return [
        StarterListOut(
            key=k,
            label=v.label,
            events=len(v.events),
            to_add=sum(item["key"] not in have for item in v.events),
            removed=sum(item["key"] in gone for item in v.events),
        )
        for k, v in service.starter_lists().items()
        if service.last_day(v) >= today
    ]


@router.post("/season-events/starter", response_model=StarterAddedOut, status_code=201)
async def add_starter(s: Write, maker: Maker, body: StarterIn) -> Any:
    """Adds a starter list's dates the brand does not have yet. 422 ``unknown_starter_list``."""
    async with tenant_session(s.ctx, maker) as session:
        added = await service.add_starter(session, s.ctx, s.brand_id, body.list)
        return StarterAddedOut(added=len(added))


@router.post("/season-events", response_model=SeasonEventOut, status_code=201)
async def add_event(s: Write, maker: Maker, body: SeasonEventIn) -> Any:
    """409 ``already_listed`` for the same name on the same first day."""
    async with tenant_session(s.ctx, maker) as session:
        return event_out(await service.add(session, s.ctx, s.brand_id, body.to_service()))


@router.get("/season-events/{event_id}", response_model=SeasonEventOut)
async def get_event(s: Read, maker: Maker, event_id: UUID) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return event_out(await service.get(session, s.brand_id, event_id))


@router.put("/season-events/{event_id}", response_model=SeasonEventOut)
async def change_event(s: Write, maker: Maker, event_id: UUID, body: SeasonEventIn) -> Any:
    """Changes every field, starter dates too. 409 ``event_removed``."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.change(session, s.ctx, s.brand_id, event_id, body.to_service())
        return event_out(row)


@router.post("/season-events/{event_id}/remove", response_model=SeasonEventOut)
async def remove_event(s: Write, maker: Maker, event_id: UUID) -> Any:
    """Removes it from the list; a removed starter date is not added again by its list, but
    can be restored."""
    async with tenant_session(s.ctx, maker) as session:
        return event_out(await service.remove(session, s.ctx, s.brand_id, event_id))


@router.post("/season-events/{event_id}/restore", response_model=SeasonEventOut)
async def restore_event(s: Write, maker: Maker, event_id: UUID) -> Any:
    """Puts a removed date back on the list. 409 ``already_listed`` when the same name on the
    same day is on the list again."""
    async with tenant_session(s.ctx, maker) as session:
        return event_out(await service.restore(session, s.ctx, s.brand_id, event_id))
