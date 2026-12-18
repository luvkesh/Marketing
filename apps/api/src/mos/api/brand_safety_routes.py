"""Brand safety rules and alerts (backlog H.7.1, H.7.3, ``mos.brand_safety``). Saving rules,
scanning and deciding alerts need ``guidelines.write``; reading ``brand.read``. Nothing here
is sent to a platform: a look-alike account is reported by a person, on the platform's own
page."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.brand_safety import service
from mos.brand_safety.models import BrandSafetyRules, SafetyAlert
from mos.core.db import tenant_session

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["brand-safety"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("guidelines.write"))]


class RulesOut(BaseModel):
    id: UUID
    version: int
    avoid_topics: list[str]
    avoid_domains: list[str]
    own_handles: list[str]
    names: list[str]
    created_at: datetime


class AlertOut(BaseModel):
    id: UUID
    kind: str
    platform: str
    subject: str
    rule: str
    reason: str
    looks_like: str
    rules_version: int
    sources: list[dict[str, Any]]
    first_seen_at: datetime
    last_seen_at: datetime
    status: str
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None
    data_realm: str
    # The platform's page for reporting the account; null: use Report on the profile.
    report_page: str | None


def rules_out(row: BrandSafetyRules) -> RulesOut:
    return RulesOut.model_validate(row, from_attributes=True)


def alert_out(row: SafetyAlert) -> AlertOut:
    return AlertOut(
        id=row.id,
        kind=row.kind,
        platform=row.platform,
        subject=row.subject,
        rule=row.rule,
        reason=row.reason,
        looks_like=row.looks_like,
        rules_version=row.rules_version,
        sources=row.sources,
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
        status=row.status,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        note=row.note,
        data_realm=row.data_realm,
        report_page=service.report_page(row),
    )


@router.post("/brand-safety/rules", response_model=RulesOut, status_code=201)
async def save_rules(body: service.RulesIn, s: Write, maker: Maker) -> Any:
    """A new version of the rules; the latest applies."""
    async with tenant_session(s.ctx, maker) as session:
        return rules_out(await service.save_rules(session, s.ctx, s.brand_id, body))


@router.get("/brand-safety/rules", response_model=RulesOut | None)
async def get_rules(s: Read, maker: Maker) -> Any:
    """The latest version, ``null`` before the first."""
    async with tenant_session(s.ctx, maker) as session:
        row = await service.rules_of(session, s.brand_id)
        return None if row is None else rules_out(row)


@router.post("/brand-safety/scans", response_model=service.ScanOut)
async def scan(s: Write, maker: Maker) -> Any:
    """Look for accounts like the brand's among the last 90 days' thread and comment
    authors. 409 ``no_rules``."""
    async with tenant_session(s.ctx, maker) as session:
        return await service.scan(session, s.ctx, s.brand_id)


@router.get("/safety-alerts", response_model=list[AlertOut])
async def list_alerts(
    s: Read,
    maker: Maker,
    status: Literal["new", "dismissed", "reported", "blocked"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return [alert_out(a) for a in await service.alerts(session, s.brand_id, status, limit)]


@router.get("/safety-alerts/{alert_id}", response_model=AlertOut)
async def get_alert(alert_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return alert_out(await service.get(session, s.brand_id, alert_id))


@router.post("/safety-alerts/{alert_id}/decision", response_model=AlertOut)
async def decide_alert(alert_id: UUID, body: service.DecisionIn, s: Write, maker: Maker) -> Any:
    """``dismissed`` (not a problem) or ``reported`` (a person reported it). 409
    ``already_decided``."""
    async with tenant_session(s.ctx, maker) as session:
        return alert_out(await service.decide(session, s.ctx, s.brand_id, alert_id, body))
