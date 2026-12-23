"""Lead scores (backlog EG.5): a brand's contacts ranked by ``lead-score@3``, computed on
read from what they did. Reading needs ``contacts.read``, as contacts do."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.leads import crm, scoring, service
from mos.leads.models import CrmSync
from mos.measurement.values import MetricValue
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
