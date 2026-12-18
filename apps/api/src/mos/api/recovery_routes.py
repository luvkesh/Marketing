"""Abandoned booking recovery (backlog H.3.1 to H.3.3, ``mos.recovery.service``): the
brand's rule, the checkouts its systems sent and the follow-ups planned for them. The rule
needs ``creative.write`` and turning it on also ``actions.execute``; reading needs
``analytics.read``. Checkouts show no address: only whether a contact is linked."""

from datetime import datetime, time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.commerce.models import Checkout
from mos.core.db import tenant_session
from mos.recovery import service
from mos.recovery.models import RecoveryMessage, RecoveryRule

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["recovery"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
CheckoutStatus = Literal["open", "recovered", "expired"]


class StepOut(BaseModel):
    delay_minutes: int
    channel: Literal["whatsapp", "email"]
    template_id: UUID | None
    adaptation_id: UUID | None
    account_id: UUID | None = None
    from_local: str | None = None
    from_name: str | None = None


class RecoveryRuleOut(BaseModel):
    id: UUID
    status: Literal["draft", "active", "paused"]
    steps: list[StepOut]
    quiet_start: time
    quiet_end: time
    follow_up_hours: int
    version: int
    activated_by: UUID | None
    activated_at: datetime | None
    paused_reason: str | None = Field(
        description="Why sending paused it: the person who turned it on lost what it needs."
    )
    updated_at: datetime


class RuleStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "paused"]


class RecoveryMessageOut(BaseModel):
    id: UUID
    step: int
    channel: Literal["whatsapp", "email"]
    due_at: datetime
    status: Literal["planned", "skipped", "cancelled", "sending", "sent", "failed"]
    reason: str | None = Field(
        description="no_contact, no_address, no_consent, opted_out, suppressed, recovered…"
    )
    sent_at: datetime | None
    email_campaign_id: UUID | None
    whatsapp_broadcast_id: UUID | None


class CheckoutOut(BaseModel):
    id: UUID
    external_id: str
    started_at: datetime
    currency: str
    value_minor: int
    summary: str | None
    has_resume_link: bool
    has_customer: bool
    has_contact: bool
    status: CheckoutStatus
    recovered_order_id: UUID | None
    recovered_at: datetime | None
    data_realm: str
    messages: list[RecoveryMessageOut] = Field(default_factory=list)


class PlannedOut(BaseModel):
    planned: int
    skipped: int
    expired: int


def rule_out(row: RecoveryRule) -> RecoveryRuleOut:
    return RecoveryRuleOut(
        id=row.id,
        status=row.status,
        steps=[StepOut.model_validate(s) for s in row.steps],
        quiet_start=row.quiet_start,
        quiet_end=row.quiet_end,
        follow_up_hours=row.follow_up_hours,
        version=row.version,
        activated_by=row.activated_by,
        activated_at=row.activated_at,
        paused_reason=row.paused_reason,
        updated_at=row.updated_at,
    )


def message_out(row: RecoveryMessage) -> RecoveryMessageOut:
    return RecoveryMessageOut(
        id=row.id,
        step=row.step,
        channel=row.channel,
        due_at=row.due_at,
        status=row.status,
        reason=row.reason,
        sent_at=row.sent_at,
        email_campaign_id=row.email_campaign_id,
        whatsapp_broadcast_id=row.whatsapp_broadcast_id,
    )


def checkout_out(row: Checkout, messages: list[RecoveryMessage] | None = None) -> CheckoutOut:
    return CheckoutOut(
        id=row.id,
        external_id=row.external_id,
        started_at=row.started_at,
        currency=row.currency,
        value_minor=row.value_minor,
        summary=row.summary,
        has_resume_link=row.resume_url is not None,
        has_customer=row.customer_ref is not None,
        has_contact=row.contact_id is not None,
        status=row.status,
        recovered_order_id=row.recovered_order_id,
        recovered_at=row.recovered_at,
        data_realm=row.data_realm,
        messages=[message_out(m) for m in messages or []],
    )


@router.put("/recovery-rule", response_model=RecoveryRuleOut)
async def save_rule(
    body: service.RuleIn, s: Write, maker: Maker, response: Response
) -> RecoveryRuleOut:
    """Create (201) or change the brand's rule; it is a draft until turned on again. 422
    ``unknown_template``, ``not_marketing``, ``template_not_approved``,
    ``unknown_adaptation``, ``adaptation_not_approved``."""
    async with tenant_session(s.ctx, maker) as session:
        row, created = await service.save(session, s.ctx, s.brand_id, body)
        out = rule_out(row)
    if created:
        response.status_code = 201
    return out


@router.get("/recovery-rule", response_model=RecoveryRuleOut)
async def get_rule(s: Read, maker: Maker) -> RecoveryRuleOut:
    async with tenant_session(s.ctx, maker) as session:
        return rule_out(await service.required(session, s.brand_id))


@router.post("/recovery-rule/status", response_model=RecoveryRuleOut)
async def set_rule_status(body: RuleStatusIn, s: Write, maker: Maker) -> RecoveryRuleOut:
    """Turn the rule on (needs ``actions.execute`` too) or pause it."""
    async with tenant_session(s.ctx, maker) as session:
        return rule_out(await service.set_status(session, s.ctx, s.brand_id, body.status))


@router.post("/recovery-rule/run", response_model=PlannedOut)
async def run_rule(s: Write, maker: Maker) -> PlannedOut:
    """Plan the follow-ups due now (the worker also does this on its schedule)."""
    async with tenant_session(s.ctx, maker) as session:
        p = await service.plan(session, s.ctx, s.brand_id)
    return PlannedOut(planned=p.planned, skipped=p.skipped, expired=p.expired)


@router.get("/checkouts", response_model=list[CheckoutOut])
async def list_checkouts(
    s: Read,
    maker: Maker,
    status: Annotated[CheckoutStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CheckoutOut]:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            checkout_out(r)
            for r in await service.checkouts_of(session, s.brand_id, status, limit, offset)
        ]


@router.get("/checkouts/{checkout_id}", response_model=CheckoutOut)
async def get_checkout(checkout_id: UUID, s: Read, maker: Maker) -> CheckoutOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await service.checkout(session, s.brand_id, checkout_id)
        return checkout_out(row, await service.messages_of(session, row.id))
