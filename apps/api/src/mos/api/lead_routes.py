"""Lead scores (backlog EG.5): a brand's contacts ranked by ``lead-score@1``, computed on
read from what they did. Reading needs ``contacts.read``, as contacts do."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.leads import scoring, service
from mos.measurement.values import MetricValue

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["leads"])
Read = Annotated[BrandScope, Depends(brand_scope("contacts.read"))]


class FactOut(BaseModel):
    kind: scoring.FactKind
    label: str
    at: datetime
    points: str


class LeadOut(BaseModel):
    contact_id: UUID
    name: str | None
    data_realm: str
    score: MetricValue
    band: Literal["hot", "warm", "cool"] | None
    last_activity: datetime | None
    facts: list[FactOut]
    rule: str = scoring.RULE
    not_counted: str = scoring.NOT_COUNTED


def _score(lead: service.Lead) -> MetricValue:
    result, realm = lead.score, lead.contact.data_realm
    if result.value is None:
        return MetricValue(
            kpi="lead_score",
            version=1,
            status="unavailable",
            value=None,
            unit="points",
            classification="unavailable",
            reason=result.reason,
            data_realm=realm,
        )
    return MetricValue(
        kpi="lead_score",
        version=1,
        status="ok",
        value=str(result.value),
        unit="points",
        classification="calculated",
        notes=[
            "Points for sign-ups, WhatsApp messages and broadcast reads in the last 180 days, "
            "each halved every 30 days, at most 100"
        ],
        rows=len(result.counted),
        data_realm=realm,
    )


def lead_out(lead: service.Lead) -> LeadOut:
    return LeadOut(
        contact_id=lead.contact.id,
        name=lead.contact.name,
        data_realm=lead.contact.data_realm,
        score=_score(lead),
        band=lead.score.band,
        last_activity=lead.score.last_activity,
        facts=[
            FactOut(kind=c.kind, label=scoring.LABELS[c.kind], at=c.at, points=str(c.points))
            for c in lead.score.counted
        ],
    )


@router.get("/leads", response_model=list[LeadOut])
async def list_leads(
    s: Read, maker: Maker, limit: Annotated[int, Query(ge=1, le=service.MAX_LISTED)] = 50
) -> Any:
    """Contacts with a score, highest first. Contacts with no activity are left out."""
    async with tenant_session(s.ctx, maker) as session:
        leads = await service.ranked(session, s.brand_id, datetime.now(UTC), limit)
        return [lead_out(lead) for lead in leads]


@router.get("/leads/{contact_id}", response_model=LeadOut)
async def get_lead(s: Read, maker: Maker, contact_id: UUID) -> Any:
    """One contact's score and the facts behind it; unavailable when nothing counted."""
    async with tenant_session(s.ctx, maker) as session:
        return lead_out(await service.one(session, s.brand_id, contact_id, datetime.now(UTC)))
