"""The content calendar (backlog 3.5.1) and AI agents' proposed changes to it (3.5.3).
Reading needs ``knowledge.read``; planning and changing entries, and accepting or rejecting
proposals, need ``planning.write``. Every change names the entry version it was made on and
writes a revision (``mos.planning.calendar``). Agents propose through their workflows, never
through this API (``mos.planning.proposals``)."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, computed_field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.planning import calendar as svc
from mos.planning import proposals as proposal_svc
from mos.planning.models import CalendarEntry, CalendarEntryRevision
from mos.publishing import service as publications

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["calendar"])
Read = Annotated[BrandScope, Depends(brand_scope("knowledge.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("planning.write"))]
EntryStatus = Literal["idea", "planned", "in_production", "ready", "cancelled"]
Reason = Annotated[str, Field(min_length=3, max_length=1000)]


class CalendarChannelOut(BaseModel):
    channel: str
    formats: list[str]


class CalendarEntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=300)
    brief: str | None = Field(default=None, max_length=10000)
    objective_id: UUID = Field(description="An active objective of the brand.")
    kpi_key: str = Field(min_length=1, max_length=60, description="A key of the KPI registry.")
    campaign_id: UUID | None = None
    pillar_key: str | None = Field(
        default=None,
        max_length=40,
        description="A pillar of an approved strategy covering the day.",
    )
    audience_segment_id: UUID | None = None
    opportunity_id: UUID | None = None
    channel: str = Field(min_length=1, max_length=30)
    format: str = Field(min_length=1, max_length=30)
    planned_local: NaiveDatetime = Field(
        description="Wall-clock time in the brand's time zone, without an offset."
    )
    status: Literal["idea", "planned"] = "planned"
    note: str | None = Field(default=None, max_length=1000, description="Kept on the revision.")


class CalendarEntryPatch(BaseModel):
    """Only the fields sent change. ``null`` clears the brief, campaign, pillar, audience or
    opportunity."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, description="The version the change was made on.")
    reason: Reason
    topic: str | None = Field(default=None, min_length=1, max_length=300)
    brief: str | None = Field(default=None, max_length=10000)
    objective_id: UUID | None = None
    kpi_key: str | None = Field(default=None, min_length=1, max_length=60)
    campaign_id: UUID | None = None
    pillar_key: str | None = Field(default=None, max_length=40)
    audience_segment_id: UUID | None = None
    opportunity_id: UUID | None = None
    channel: str | None = Field(default=None, min_length=1, max_length=30)
    format: str | None = Field(default=None, min_length=1, max_length=30)
    planned_local: NaiveDatetime | None = None


class CalendarEntryMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    status: EntryStatus
    reason: str | None = Field(
        default=None, min_length=3, max_length=1000, description="Required to cancel."
    )


class CalendarEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    topic: str
    brief: str | None
    objective_id: UUID
    kpi_key: str
    campaign_id: UUID | None
    strategy_id: UUID | None
    pillar_key: str | None
    audience_segment_id: UUID | None
    opportunity_id: UUID | None
    channel: str
    format: str
    planned_at: datetime
    timezone: str
    status: EntryStatus
    version: int
    data_realm: str
    created_by_type: str
    created_by_id: UUID | None
    created_at: datetime
    updated_at: datetime

    @computed_field(description="The planned wall-clock time in ``timezone``.")  # type: ignore[prop-decorator]
    @property
    def planned_local(self) -> datetime:
        return self.planned_at.astimezone(ZoneInfo(self.timezone)).replace(tzinfo=None)


class CalendarRevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    version: int
    change: Literal["created", "edited", "status"]
    changed_fields: list[str]
    before: dict[str, Any] | None
    after: dict[str, Any]
    reason: str | None
    actor_type: Literal["user", "agent"]
    user_id: UUID | None
    agent_execution_id: UUID | None
    proposal_id: UUID | None = Field(description="The agent's proposal this change carries out.")
    created_at: datetime


ProposalStatus = Literal["pending", "applied", "accepted", "rejected", "refused"]


class GatewayReasonOut(BaseModel):
    step: str
    code: str
    message: str


class CalendarProposalOut(BaseModel):
    id: UUID
    entry_id: UUID
    entry_topic: str
    entry_version: int
    base_version: int = Field(description="The entry version the agent saw.")
    outdated: bool = Field(description="Pending, but the entry changed since: reject only.")
    kind: Literal["edit", "status"]
    changes: dict[str, Any] | None = Field(
        description="Edits: the fields and their proposed values (ids and times as strings)."
    )
    target_status: EntryStatus | None
    reason: str
    agent_ref: str
    agent_execution_id: UUID
    status: ProposalStatus
    decision: Literal["allow", "needs_approval", "deny"]
    reasons: list[GatewayReasonOut] = Field(description="Why the gateway decided as it did.")
    autonomy_level: int | None
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None
    created_at: datetime

    @classmethod
    def of(cls, listed: proposal_svc.Listed) -> "CalendarProposalOut":
        p, request, entry = listed.proposal, listed.request, listed.entry
        return cls(
            id=p.id,
            entry_id=p.entry_id,
            entry_topic=entry.topic,
            entry_version=entry.version,
            base_version=p.base_version,
            outdated=listed.outdated,
            kind=p.kind,
            changes=p.changes,
            target_status=p.target_status,
            reason=p.reason,
            agent_ref=p.agent_ref,
            agent_execution_id=p.agent_execution_id,
            status=p.status,
            decision=request.decision,
            reasons=[GatewayReasonOut(**r) for r in request.reasons],
            autonomy_level=request.autonomy_level,
            decided_by=p.decided_by,
            decided_at=p.decided_at,
            note=p.note,
            created_at=p.created_at,
        )


class CalendarProposalDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)


REQUIRED = ("topic", "objective_id", "kpi_key", "channel", "format", "planned_local")


@router.get("/calendar-channels", response_model=list[CalendarChannelOut])
async def channels(s: Read) -> list[CalendarChannelOut]:
    """The channels a calendar entry can be planned on, and the formats each takes."""
    return [CalendarChannelOut(channel=c, formats=list(f)) for c, f in svc.CHANNEL_FORMATS.items()]


@router.get("/calendar-entries", response_model=list[CalendarEntryOut])
async def list_entries(
    s: Read,
    maker: Maker,
    start: Annotated[date, Query(alias="from", description="First day, brand time zone.")],
    end: Annotated[date, Query(alias="to", description="Last day (included).")],
    status: Annotated[list[EntryStatus] | None, Query()] = None,
    campaign_id: UUID | None = None,
    channel: str | None = None,
) -> list[CalendarEntry]:
    """Entries planned in the range, in time order (at most 1,000: GET /calendar-days
    counts them all, so a caller can tell when there are more)."""
    async with tenant_session(s.ctx, maker) as session:
        return await svc.entries(
            session,
            s.brand_id,
            start=start,
            end=end,
            statuses=status,
            campaign_id=campaign_id,
            channel=channel,
        )


class CalendarDayOut(BaseModel):
    day: date = Field(description="The entry's own wall-clock day.")
    channel: str
    status: str
    entries: int


@router.get("/calendar-days", response_model=list[CalendarDayOut])
async def list_days(
    s: Read,
    maker: Maker,
    start: Annotated[date, Query(alias="from", description="First day, brand time zone.")],
    end: Annotated[date, Query(alias="to", description="Last day (included).")],
) -> list[CalendarDayOut]:
    """How many entries each day of the range has, per channel and status, with no cap:
    the totals and gaps a calendar page shows, however full it is."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await svc.day_counts(session, s.brand_id, start=start, end=end)
    return [
        CalendarDayOut(day=r.day, channel=r.channel, status=r.status, entries=r.entries)
        for r in rows
    ]


@router.post("/calendar-entries", response_model=CalendarEntryOut, status_code=201)
async def plan_entry(body: CalendarEntryIn, s: Write, maker: Maker) -> CalendarEntry:
    async with tenant_session(s.ctx, maker) as session:
        entry = await svc.create(
            session,
            s.ctx,
            s.brand_id,
            svc.Fields(
                topic=body.topic,
                brief=body.brief,
                objective_id=body.objective_id,
                kpi_key=body.kpi_key,
                campaign_id=body.campaign_id,
                pillar_key=body.pillar_key,
                audience_segment_id=body.audience_segment_id,
                opportunity_id=body.opportunity_id,
                channel=body.channel,
                format=body.format,
                planned_local=body.planned_local,
            ),
            status=body.status,
            reason=body.note,
        )
        await session.refresh(entry)
        return entry


@router.get("/calendar-entries/{entry_id}", response_model=CalendarEntryOut)
async def get_entry(entry_id: UUID, s: Read, maker: Maker) -> CalendarEntry:
    async with tenant_session(s.ctx, maker) as session:
        return await svc.get(session, s.brand_id, entry_id)


@router.patch("/calendar-entries/{entry_id}", response_model=CalendarEntryOut)
async def edit_entry(
    entry_id: UUID, body: CalendarEntryPatch, s: Write, maker: Maker
) -> CalendarEntry:
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, exclude={"version", "reason"})
    cleared = [k for k in REQUIRED if k in changes and changes[k] is None]
    if cleared:
        raise ProblemError(422, "validation_failed", "these fields cannot be null", cleared)
    async with tenant_session(s.ctx, maker) as session:
        was = (await svc.get(session, s.brand_id, entry_id)).planned_at
        entry = await svc.update(
            session,
            s.ctx,
            s.brand_id,
            entry_id,
            version=body.version,
            changes=changes,
            reason=body.reason,
        )
        # A post of the entry already went out: the entry stays on the day it went out, or
        # the calendar would show "Posted" on a day nothing went out (r2-N1). Raising here
        # rolls the change back.
        if entry.planned_at != was:
            out = await publications.went_out(session, s.brand_id, entry.id, channel=entry.channel)
            if out is not None:
                at = (out.published_at or out.scheduled_at).astimezone(ZoneInfo(entry.timezone))
                day = f"{at.day} {at:%b %Y}"
                raise ProblemError(
                    409,
                    "already_posted",
                    f"Its post already went out on {day}, so the entry stays on that day. "
                    "Plan a new entry for another post.",
                    {"posted_on": at.date().isoformat()},
                )
        # Its scheduled posts follow the new day, for people who may move posts (the same
        # right as the publishing page's Move); others move only the plan.
        if entry.planned_at != was and "actions.execute" in s.ctx.permissions:
            await publications.follow_entry(
                session,
                s.ctx,
                s.brand_id,
                entry.id,
                channel=entry.channel,
                was=was,
                now=entry.planned_at,
            )
        await session.refresh(entry)
        return entry


@router.post("/calendar-entries/{entry_id}/status", response_model=CalendarEntryOut)
async def move_entry(
    entry_id: UUID, body: CalendarEntryMoveIn, s: Write, maker: Maker
) -> CalendarEntry:
    async with tenant_session(s.ctx, maker) as session:
        entry = await svc.move(
            session,
            s.ctx,
            s.brand_id,
            entry_id,
            version=body.version,
            target=body.status,
            reason=body.reason,
        )
        await session.refresh(entry)
        return entry


@router.get("/calendar-entries/{entry_id}/revisions", response_model=list[CalendarRevisionOut])
async def entry_revisions(entry_id: UUID, s: Read, maker: Maker) -> list[CalendarEntryRevision]:
    """Every change, oldest first."""
    async with tenant_session(s.ctx, maker) as session:
        return await svc.revisions(session, s.brand_id, entry_id)


@router.get("/calendar-proposals", response_model=list[CalendarProposalOut])
async def list_proposals(
    s: Read,
    maker: Maker,
    status: Annotated[list[ProposalStatus] | None, Query()] = None,
    entry_id: UUID | None = None,
) -> list[CalendarProposalOut]:
    """AI agents' proposed changes, newest first, with the gateway's decision."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await proposal_svc.proposals(
            session, s.brand_id, entry_id=entry_id, statuses=status or ()
        )
        return [CalendarProposalOut.of(r) for r in rows]


async def _decided(
    s: BrandScope,
    maker: async_sessionmaker[AsyncSession],
    proposal_id: UUID,
    body: CalendarProposalDecisionIn,
    accept: bool,
) -> CalendarProposalOut:
    async with tenant_session(s.ctx, maker) as session:
        decide = proposal_svc.accept if accept else proposal_svc.reject
        await decide(session, s.ctx, s.brand_id, proposal_id, note=body.note)
        return CalendarProposalOut.of(await proposal_svc.one(session, s.brand_id, proposal_id))


@router.post("/calendar-proposals/{proposal_id}/accept", response_model=CalendarProposalOut)
async def accept_proposal(
    proposal_id: UUID, s: Write, maker: Maker, body: CalendarProposalDecisionIn | None = None
) -> CalendarProposalOut:
    """Carry out the agent's change as yourself. Only while the entry is still the version
    the agent saw (409 ``proposal_outdated``)."""
    return await _decided(s, maker, proposal_id, body or CalendarProposalDecisionIn(), True)


@router.post("/calendar-proposals/{proposal_id}/reject", response_model=CalendarProposalOut)
async def reject_proposal(
    proposal_id: UUID, s: Write, maker: Maker, body: CalendarProposalDecisionIn | None = None
) -> CalendarProposalOut:
    return await _decided(s, maker, proposal_id, body or CalendarProposalDecisionIn(), False)
