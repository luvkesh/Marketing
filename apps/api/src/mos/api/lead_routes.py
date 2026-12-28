"""Lead scores (backlog EG.5): a brand's contacts ranked by ``lead-score@3``, computed on
read from what they did. Reading needs ``contacts.read``, as contacts do."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.customers.groups import brand_zone
from mos.leads import booking, crm, funnel, hunter, hunter_models, scoring, service, signals, stages
from mos.leads.models import CrmSync
from mos.measurement import lead_readings
from mos.measurement.values import MetricValue
from mos.tenancy.models import Brand
from mos.vault.secrets import Keyring, opened

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["leads"])
Read = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]


class FactOut(BaseModel):
    kind: scoring.FactKind
    label: str
    at: datetime
    points: str


class LeadReachOut(BaseModel):
    reachable: bool
    why: Literal["no_address", "no_consent", "opted_out", "suppressed"] | None = Field(
        description="Why the channel cannot reach them now; none when it can."
    )
    suppressed: str | None = Field(description="The do-not-contact reason, when suppressed.")
    suppressed_by_person: bool = Field(
        default=False,
        description="True when a person recorded the email stop (asked by phone), not the "
        "unsubscribe link.",
    )


class LeadOut(BaseModel):
    contact_id: UUID
    name: str | None
    email: str | None = Field(default=None, description="For telling apart a lead with no name.")
    phone: str | None = None
    data_realm: str
    score: MetricValue
    band: Literal["hot", "warm", "cool"] | None
    last_activity: datetime | None
    facts: list[FactOut]
    channels: dict[str, LeadReachOut] = Field(
        default_factory=dict,
        description="Whether email and WhatsApp can reach them now: a lead who asked to "
        "stop keeps the score, and cannot be marketed to.",
    )
    rule: str = scoring.RULE
    not_counted: str = scoring.NOT_COUNTED


def _score(lead: service.Lead) -> MetricValue:
    result, realm = lead.score, lead.contact.data_realm
    if result.value is None:
        return MetricValue(
            kpi="lead_score",
            version=scoring.VERSION,
            status="unavailable",
            value=None,
            unit="points",
            classification="unavailable",
            reason=result.reason,
            data_realm=realm,
        )
    return MetricValue(
        kpi="lead_score",
        version=scoring.VERSION,
        status="ok",
        value=str(result.value),
        unit="points",
        classification="calculated",
        notes=[
            "Points for sign-ups, WhatsApp messages, broadcast reads and orders in the last "
            "180 days, each halved every 30 days, at most 100"
        ],
        rows=len(result.counted),
        data_realm=realm,
    )


def lead_out(lead: service.Lead) -> LeadOut:
    return LeadOut(
        contact_id=lead.contact.id,
        name=lead.contact.name,
        email=lead.contact.email,
        phone=lead.contact.phone,
        data_realm=lead.contact.data_realm,
        score=_score(lead),
        band=lead.score.band,
        last_activity=lead.score.last_activity,
        facts=[
            FactOut(kind=c.kind, label=scoring.LABELS[c.kind], at=c.at, points=str(c.points))
            for c in lead.score.counted
        ],
        channels={
            channel: LeadReachOut(
                reachable=state.reachable,
                why=state.why,
                suppressed=state.suppressed,
                suppressed_by_person=state.suppressed_by_person,
            )
            for channel, state in (lead.channels or {}).items()
        },
    )


@router.get("/leads", response_model=list[LeadOut])
async def list_leads(
    s: Read,
    maker: Maker,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=service.MAX_LISTED)] = 50,
) -> Any:
    """Contacts with a score, highest first. Contacts with no activity are left out."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        key = await opened(session, keyring, "customer_ref_key")
        leads = await service.ranked(session, s.brand_id, datetime.now(UTC), limit, order_key=key)
        return [lead_out(lead) for lead in leads]


@router.get("/leads/{contact_id}", response_model=LeadOut)
async def get_lead(s: Read, maker: Maker, request: Request, contact_id: UUID) -> Any:
    """One contact's score and the facts behind it; unavailable when nothing counted."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        key = await opened(session, keyring, "customer_ref_key")
        found = await service.one(session, s.brand_id, contact_id, datetime.now(UTC), order_key=key)
        return lead_out(found)


# --- CRM syncs (EG.5 part 2) -----------------------------------------------------------------

Manage = Annotated[BrandScope, Depends(brand_scope("contacts.manage"))]
SyncStatus = Literal["queued", "awaiting_approval", "done", "partial", "unknown", "failed"]


class CrmSyncIn(BaseModel):
    integration_account_id: UUID
    min_score: int = Field(
        default=scoring.WARM, ge=0, le=100, description="Send contacts with this score or more."
    )
    idempotency_key: str = Field(min_length=8, max_length=200)


class CrmRecordOut(BaseModel):
    contact_id: UUID
    score: int
    band: str
    status: Literal["pending", "synced", "failed", "unknown"]
    crm_ref: str | None
    error: str | None


class CrmSyncOut(BaseModel):
    id: UUID
    integration_account_id: UUID
    platform: str
    rule: str
    min_score: int
    records: int
    synced: int
    failed: int
    status: SyncStatus
    attempts: int
    reason: str | None
    verified_at: datetime | None
    data_realm: str
    requested_by: UUID
    created_at: datetime


class CrmSyncDetailOut(CrmSyncOut):
    contacts: list[CrmRecordOut]


def sync_out(row: CrmSync) -> CrmSyncOut:
    return CrmSyncOut.model_validate(row, from_attributes=True)


@router.post("/crm-syncs", response_model=CrmSyncOut, status_code=201)
async def create_crm_sync(
    s: Manage, maker: Maker, body: CrmSyncIn, response: Response, request: Request
) -> Any:
    """Send the highest-scored leads (at most 100) who agreed to email to the brand's CRM,
    as ``integration.crm_sync`` through the Action Gateway. 409 ``no_leads_to_sync``,
    ``sync_in_progress``, ``integration_not_connected``, ``idempotency_conflict``; 422
    ``not_a_crm``. The same key again returns the first sync (200)."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        done = await crm.request(
            session,
            s.ctx,
            s.brand_id,
            body.integration_account_id,
            body.min_score,
            body.idempotency_key,
            order_key=await opened(session, keyring, "customer_ref_key"),
        )
        if not done.created:
            response.status_code = 200
        return sync_out(done.sync)


@router.get("/crm-syncs", response_model=list[CrmSyncOut])
async def list_crm_syncs(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [sync_out(row) for row in await crm.listed(session, s.brand_id)]


@router.get("/crm-syncs/{sync_id}", response_model=CrmSyncDetailOut)
async def get_crm_sync(s: Read, maker: Maker, sync_id: UUID) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        row = await crm.get(session, s.brand_id, sync_id)
        found = await crm.records(session, row)
        return CrmSyncDetailOut(
            **sync_out(row).model_dump(),
            contacts=[CrmRecordOut.model_validate(r, from_attributes=True) for r in found],
        )


# --- Lead Hunter (owner, 2026-12-28) ------------------------------------------------------

Stage = Literal["watching", "checking", "ready", "booked", "won", "lost"]
Timing = Literal["now", "this_month", "later", "unknown"]
Budget = Literal["fits", "too_low", "unknown"]


class LeadSignalOut(BaseModel):
    kind: str
    source: str
    at: datetime
    rule: str
    matched: list[str]
    excerpt: str | None = Field(description="A short piece of what they wrote.")
    publication_id: UUID | None = Field(description="The brand's post the signal was on.")


class HuntedLeadOut(BaseModel):
    id: UUID
    person_ref: str
    contact_id: UUID | None
    channel: str
    display_name: str
    first_publication_id: UUID | None = Field(
        description="The brand's post that brought them (the first signal's post)."
    )
    first_seen_at: datetime
    last_signal_at: datetime
    signals: int
    stage: Stage
    stage_by: Literal["rule", "person"]
    stage_reason: str
    staged_at: datetime
    need: str | None
    timing: Timing
    budget: Budget
    checked_at: datetime | None
    owner_id: UUID | None
    note: str | None
    follow_up_at: datetime | None = Field(description="When to get back to them.")
    follow_up_note: str | None
    data_realm: str
    next_call_at: datetime | None = Field(
        default=None, description="Their next booked call that has not ended."
    )
    last_excerpt: str | None = Field(
        default=None, description="A piece of the newest thing they wrote that counted."
    )
    booking_url: str | None = Field(
        default=None,
        description="Their booking page, while the brand takes calls; send it in a reply.",
    )


class HuntedLeadDetailOut(HuntedLeadOut):
    recent_signals: list[LeadSignalOut]


class LeadHuntOut(BaseModel):
    id: UUID
    rule: str
    read: int
    found: int
    updated: int
    created_at: datetime


class HuntedLeadsOut(BaseModel):
    leads: list[HuntedLeadOut]
    counts: dict[str, dict[Stage, int]] = Field(
        description="Leads in each stage, by data realm (live and demo never mix)."
    )
    last_hunt: LeadHuntOut | None
    due: dict[str, int] = Field(
        description="Follow-ups whose time has come, by data realm.", default_factory=dict
    )
    rules: list[str] = [signals.RULE, stages.RULE]


class HuntedLeadIn(BaseModel):
    contact_id: UUID
    note: str | None = Field(default=None, max_length=hunter_models.MAX_NOTE)


class HuntedLeadPatch(BaseModel):
    need: str | None = Field(default=None, max_length=hunter_models.MAX_NEED)
    timing: Timing | None = None
    budget: Budget | None = None
    note: str | None = Field(default=None, max_length=hunter_models.MAX_NOTE)
    owner_id: UUID | None = None
    follow_up_at: datetime | None = Field(
        default=None, description="When to get back to them, with its time zone; null clears it."
    )
    follow_up_note: str | None = Field(default=None, max_length=hunter_models.MAX_FOLLOW_UP)
    stage: Literal["watching", "checking", "ready", "won", "lost", "auto"] | None = Field(
        default=None, description="A person's stage; auto hands it back to the stage rule."
    )
    stage_note: str | None = Field(default=None, max_length=hunter_models.MAX_NOTE)


def booking_url(settings: Settings, lead: hunter_models.Lead) -> str:
    return booking.url_for(settings, lead)


async def _hunted(
    session: AsyncSession,
    settings: Settings,
    brand_id: UUID,
    leads: Sequence[hunter_models.Lead],
) -> list[HuntedLeadOut]:
    _, times = await booking.times_of(session, brand_id)
    ids = [lead.id for lead in leads]
    calls = await booking.next_calls(session, ids, datetime.now(UTC))
    quotes = await hunter.last_excerpts(session, ids)
    out = []
    for lead in leads:
        row = HuntedLeadOut.model_validate(lead, from_attributes=True)
        row.next_call_at = calls.get(lead.id)
        row.last_excerpt = quotes.get(lead.id)
        open_ = times.taking and lead.stage not in {"won", "lost"}
        row.booking_url = booking_url(settings, lead) if open_ else None
        out.append(row)
    return out


async def _detail(
    session: AsyncSession, lead: hunter_models.Lead, settings: Settings
) -> HuntedLeadDetailOut:
    recent = await hunter.signals_of(session, lead.id)
    (shown,) = await _hunted(session, settings, lead.brand_id, [lead])
    return HuntedLeadDetailOut(
        **shown.model_dump(),
        recent_signals=[LeadSignalOut.model_validate(s, from_attributes=True) for s in recent],
    )


POST_DAYS_MAX = 90


class PostLeadsOut(BaseModel):
    publication_id: UUID
    channel: str = Field(description="Empty when the post is no longer known.")
    url: str | None
    published_at: datetime | None
    leads_found: MetricValue
    calls_booked: MetricValue
    leads_won: MetricValue


class PostsLeadsOut(BaseModel):
    first_day: date
    last_day: date
    time_zone: str
    posts: list[PostLeadsOut]


def _count(kpi: str, value: int | None, first: date, last: date, realm: str) -> MetricValue:
    if value is None:
        return MetricValue(
            kpi=kpi,
            version=1,
            status="unavailable",
            value=None,
            unit="count",
            classification="unavailable",
            reason="none recorded for this post in these days",
            period=(first, last),
            data_realm=realm,
        )
    return MetricValue(
        kpi=kpi,
        version=1,
        status="ok",
        value=str(value),
        unit="count",
        classification="measured",
        period=(first, last),
        data_realm=realm,
    )


@router.get("/lead-hunter/posts", response_model=PostsLeadsOut)
async def posts_that_bring_leads(
    s: Read,
    maker: Maker,
    days: Annotated[int, Query(ge=1, le=POST_DAYS_MAX)] = 30,
    realm: Literal["live", "demo"] = "live",
) -> Any:
    """The posts that first brought leads in the last ``days`` days (the brand's days, today
    included), most leads first, each with its leads found, calls booked and leads won from
    Results' readings (``mos.measurement.lead_readings``)."""
    async with tenant_session(s.ctx, maker) as session:
        brand = await session.get(Brand, s.brand_id)
        if brand is None:
            raise not_found("brand")
        zone = brand_zone(brand)
        last = datetime.now(UTC).astimezone(zone).date()
        first = last - timedelta(days=days - 1)
        found = await funnel.posts(session, s.brand_id, first, last, realm)
        return PostsLeadsOut(
            first_day=first,
            last_day=last,
            time_zone=zone.key,
            posts=[
                PostLeadsOut(
                    publication_id=p.publication_id,
                    channel=p.channel,
                    url=p.url,
                    published_at=p.published_at,
                    leads_found=_count(
                        lead_readings.HUNTED, p.counts.get(lead_readings.HUNTED), first, last, realm
                    ),
                    calls_booked=_count(
                        lead_readings.BOOKED, p.counts.get(lead_readings.BOOKED), first, last, realm
                    ),
                    leads_won=_count(
                        lead_readings.WON, p.counts.get(lead_readings.WON), first, last, realm
                    ),
                )
                for p in found
            ],
        )


@router.get("/lead-hunter/leads", response_model=HuntedLeadsOut)
async def list_hunted_leads(
    s: Read,
    maker: Maker,
    request: Request,
    stage: Stage | None = None,
    realm: Literal["live", "demo", "test"] = "live",
    limit: Annotated[int, Query(ge=1, le=hunter.MAX_LISTED)] = 50,
    due: bool = False,
) -> Any:
    """The brand's leads in one stage (or all), newest signal first, with the count in each
    stage; ``due=true`` lists only follow-ups whose time has come, soonest first. Demo leads
    are listed only with ``realm=demo``."""
    async with tenant_session(s.ctx, maker) as session:
        found = await hunter.listed(
            session, s.brand_id, stage=stage, realm=realm, limit=limit, due_only=due
        )
        return HuntedLeadsOut(
            leads=await _hunted(session, request.app.state.settings, s.brand_id, found.leads),
            counts=found.counts,
            last_hunt=(
                LeadHuntOut.model_validate(found.last_hunt, from_attributes=True)
                if found.last_hunt
                else None
            ),
            due=found.due,
        )


@router.post("/lead-hunter/hunts", response_model=LeadHuntOut, status_code=201)
async def run_hunt(s: Manage, maker: Maker, request: Request) -> Any:
    """Read the comments, messages and sign-ups stored since the last hunt and keep the
    people who showed a buying signal as leads. Reads only; nothing is sent."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        key = await opened(session, keyring, "customer_ref_key")
        run = await hunter.hunt(session, s.ctx, s.brand_id, datetime.now(UTC), order_key=key)
        return LeadHuntOut.model_validate(run, from_attributes=True)


@router.post("/lead-hunter/leads", response_model=HuntedLeadDetailOut, status_code=201)
async def add_hunted_lead(s: Manage, maker: Maker, request: Request, body: HuntedLeadIn) -> Any:
    """Add one of the brand's contacts as a lead by hand; an existing lead is kept."""
    async with tenant_session(s.ctx, maker) as session:
        lead = await hunter.add_contact(
            session, s.ctx, s.brand_id, body.contact_id, datetime.now(UTC), body.note
        )
        return await _detail(session, lead, request.app.state.settings)


@router.get("/lead-hunter/leads/{lead_id}", response_model=HuntedLeadDetailOut)
async def get_hunted_lead(s: Read, maker: Maker, request: Request, lead_id: UUID) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        lead = await hunter.get(session, s.brand_id, lead_id)
        return await _detail(session, lead, request.app.state.settings)


@router.patch("/lead-hunter/leads/{lead_id}", response_model=HuntedLeadDetailOut)
async def update_hunted_lead(
    s: Manage, maker: Maker, request: Request, lead_id: UUID, body: HuntedLeadPatch
) -> Any:
    """A person's check (what they need, when, whether the budget fits), note, owner or
    stage. A stage a person sets stays until they hand it back with ``auto``."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        key = await opened(session, keyring, "customer_ref_key")
        lead = await hunter.get(session, s.brand_id, lead_id)
        lead = await hunter.update(
            session,
            s.ctx,
            lead,
            datetime.now(UTC),
            changes=body.model_dump(exclude_unset=True),
            order_key=key,
        )
        return await _detail(session, lead, request.app.state.settings)
