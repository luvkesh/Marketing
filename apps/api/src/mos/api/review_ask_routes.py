"""Review Magnet (backlog RM.1, ``mos.review_asks``): the brand's rule for asking every
customer for a review after an order, and the asks planned for orders. The rule needs
``creative.write`` and turning it on also ``actions.execute``; reading needs
``analytics.read``. Asks show no address: only whether a contact is linked."""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from mos.api.deps import BrandScope, Maker, brand_scope
from mos.commerce.models import CustomerOrder
from mos.core.db import tenant_session
from mos.review_asks import service
from mos.review_asks.models import ReviewAsk, ReviewAskRule
from mos.vault import secrets

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["review-asks"])
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
AskStatus = Literal["planned", "skipped", "cancelled", "sending", "sent", "failed"]
SUMMARY_DAYS = 30


class AskMessageOut(BaseModel):
    template_id: UUID | None = None
    adaptation_id: UUID | None = None
    account_id: UUID | None = None
    from_local: str | None = None
    from_name: str | None = None


class ReviewAskRuleOut(BaseModel):
    id: UUID
    status: Literal["draft", "active", "paused"]
    channel: Literal["whatsapp", "email"]
    message: AskMessageOut
    review_link: str
    delay_hours: int
    quiet_start: time
    quiet_end: time
    gap_days: int
    version: int
    activated_by: UUID | None
    activated_at: datetime | None
    starts_from: datetime | None = Field(
        description="When it was first turned on: orders from then on are asked about."
    )
    paused_reason: str | None = Field(
        description="Why sending paused it: the person who turned it on lost what it needs."
    )
    updated_at: datetime


class AskRuleStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "paused"]


class ReviewAskOut(BaseModel):
    id: UUID
    order_id: UUID
    order_external_id: str | None
    ordered_at: datetime | None
    channel: Literal["whatsapp", "email"]
    has_contact: bool
    due_at: datetime
    status: AskStatus
    reason: str | None = Field(
        description="no_customer, no_contact, no_address, no_consent, opted_out, suppressed,"
        " asked_recently, too_late, rule_changed…"
    )
    sent_at: datetime | None
    email_campaign_id: UUID | None
    whatsapp_broadcast_id: UUID | None
    data_realm: str


class AskSummaryOut(BaseModel):
    days: int = Field(description="The asks due in this many days up to now are counted.")
    counts: dict[str, int] = Field(description="Asks by status (operational counts, measured).")


def rule_out(row: ReviewAskRule) -> ReviewAskRuleOut:
    return ReviewAskRuleOut(
        id=row.id,
        status=row.status,
        channel=row.channel,
        message=AskMessageOut.model_validate(row.message),
        review_link=row.review_link,
        delay_hours=row.delay_hours,
        quiet_start=row.quiet_start,
        quiet_end=row.quiet_end,
        gap_days=row.gap_days,
        version=row.version,
        activated_by=row.activated_by,
        activated_at=row.activated_at,
        starts_from=row.starts_from,
        paused_reason=row.paused_reason,
        updated_at=row.updated_at,
    )


def ask_out(row: ReviewAsk, order: CustomerOrder | None) -> ReviewAskOut:
    return ReviewAskOut(
        id=row.id,
        order_id=row.order_id,
        order_external_id=None if order is None else order.external_id,
        ordered_at=None if order is None else order.ordered_at,
        channel=row.channel,
        has_contact=row.contact_id is not None,
        due_at=row.due_at,
        status=row.status,
        reason=row.reason,
        sent_at=row.sent_at,
        email_campaign_id=row.email_campaign_id,
        whatsapp_broadcast_id=row.whatsapp_broadcast_id,
        data_realm=row.data_realm,
    )


@router.put("/review-ask-rule", response_model=ReviewAskRuleOut)
async def save_rule(
    body: service.ReviewAskRuleIn, s: Write, maker: Maker, response: Response
) -> ReviewAskRuleOut:
    """Create (201) or change the brand's rule; it is a draft until turned on again. 422
    ``unknown_template``, ``template_not_approved``, ``template_not_ours``,
    ``unknown_adaptation``, ``adaptation_not_approved``, and ``ask_not_allowed`` (the
    message lacks the review link, offers something for a review, or asks for a good one;
    ``detail`` names each rule)."""
    async with tenant_session(s.ctx, maker) as session:
        row, created = await service.save(session, s.ctx, s.brand_id, body)
        out = rule_out(row)
    if created:
        response.status_code = 201
    return out


@router.get("/review-ask-rule", response_model=ReviewAskRuleOut)
async def get_rule(s: Read, maker: Maker) -> ReviewAskRuleOut:
    async with tenant_session(s.ctx, maker) as session:
        return rule_out(await service.required(session, s.brand_id))


@router.post("/review-ask-rule/status", response_model=ReviewAskRuleOut)
async def set_rule_status(
    body: AskRuleStatusIn, s: Write, request: Request, maker: Maker
) -> ReviewAskRuleOut:
    """Turn the rule on (needs ``actions.execute`` too; orders from the first time it is
    turned on are asked about, none before) or pause it."""
    keyring: secrets.Keyring = request.app.state.secret_keyring
    async with tenant_session(s.ctx, maker) as session:
        key = await secrets.opened(session, keyring, "customer_ref_key")
        return rule_out(await service.set_status(session, s.ctx, s.brand_id, body.status, key))


@router.get("/review-asks", response_model=list[ReviewAskOut])
async def list_asks(
    s: Read,
    maker: Maker,
    status: Annotated[AskStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReviewAskOut]:
    """Newest due first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await service.asks_of(session, s.brand_id, status, limit, offset)
        ids = [r.order_id for r in rows]
        orders = (
            {
                o.id: o
                for o in await session.scalars(
                    select(CustomerOrder).where(CustomerOrder.id.in_(ids))
                )
            }
            if ids
            else {}
        )
        return [ask_out(r, orders.get(r.order_id)) for r in rows]


@router.get("/review-asks/summary", response_model=AskSummaryOut)
async def ask_summary(s: Read, maker: Maker) -> AskSummaryOut:
    """Asks due in the last 30 days, by status."""
    since = datetime.now(UTC) - timedelta(days=SUMMARY_DAYS)
    async with tenant_session(s.ctx, maker) as session:
        return AskSummaryOut(
            days=SUMMARY_DAYS, counts=await service.counts(session, s.brand_id, since)
        )
