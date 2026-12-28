"""The signed server-to-server API for a brand's orders and conversions (backlog 7.6.1).

No person signs in here: the brand's own systems sign each request with the brand's
ingestion key (``mos.commerce.signing``: key id, timestamp within five minutes, HMAC of the
method, path and body). A bad, stale or revoked signature is a 401 that says no more. Each
item is counted once by its external id, so a retry or a replay changes nothing; each item
gets its own outcome. Inbound data, not a side effect: no Action Gateway; each request that
writes anything is audited as the key (actor type ``api_key``).
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Request
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from mos.api.deps import Maker
from mos.audit import service as audit
from mos.commerce import ingest, keys, signing
from mos.commerce.customers import CustomerIn, org_calling_code
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.recovery import service as recovery
from mos.review_asks import service as review_asks
from mos.tenancy.models import Organization
from mos.vault.secrets import Keyring

logger = logging.getLogger("mos.ingest")
router = APIRouter(prefix="/api/v1/ingest/orgs/{org_id}/brands/{brand_id}", tags=["ingest"])
MAX_BODY = 1_000_000
MAX_ITEMS = 100
ExternalId = Annotated[str, Field(min_length=1, max_length=200)]
Minor = Annotated[int, Field(ge=0, le=10**15)]


class CustomerBody(BaseModel):
    """Who bought: hashed with the organization's key on arrival and never stored as sent.
    The first given of id, email and phone is used."""

    id: str | None = Field(default=None, max_length=200, description="The brand's own customer id.")
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    default_calling_code: str | None = Field(
        default=None,
        pattern=r"^[1-9][0-9]{0,2}$",
        description="For a phone number without its country code; the organization's "
        "country's code when not given.",
    )

    def to_service(self, calling_code: str | None) -> CustomerIn:
        return CustomerIn(
            self.id, self.email, self.phone, self.default_calling_code or calling_code
        )


class RefundBody(BaseModel):
    external_id: ExternalId
    amount_minor: int = Field(ge=1, le=10**15)
    refunded_at: AwareDatetime


class TouchpointBody(BaseModel):
    """Where the customer came from before the order: the landing page's address (its UTM
    values and click ids are read from it) or the values themselves."""

    occurred_at: AwareDatetime
    url: str | None = Field(default=None, max_length=2000)
    utm_source: str | None = Field(default=None, max_length=200)
    utm_medium: str | None = Field(default=None, max_length=200)
    utm_campaign: str | None = Field(default=None, max_length=200)
    utm_content: str | None = Field(default=None, max_length=200)
    utm_term: str | None = Field(default=None, max_length=200)
    gclid: str | None = Field(default=None, max_length=200, description="Google Ads click id.")
    fbclid: str | None = Field(default=None, max_length=200, description="Meta click id.")

    def to_service(self) -> ingest.TouchpointRaw:
        params = self.model_dump(exclude={"occurred_at", "url"})
        return ingest.TouchpointRaw(self.occurred_at, params, self.url)


class OrderBody(BaseModel):
    external_id: ExternalId = Field(description="The order's id in the brand's own system.")
    ordered_at: AwareDatetime
    currency: str = Field(min_length=3, max_length=3, description="ISO 4217, e.g. INR.")
    value_minor: Minor = Field(description="What the customer paid, in minor units (paise).")
    margin_minor: int | None = Field(default=None, ge=-(10**15), le=10**15)
    customer: CustomerBody | None = None
    refunds: list[RefundBody] = Field(default_factory=list, max_length=ingest.MAX_REFUNDS)
    touchpoints: list[TouchpointBody] = Field(
        default_factory=list,
        max_length=20,
        description="Kept with the order the first time it is received.",
    )
    referral_code: str | None = Field(
        default=None,
        max_length=40,
        description="The referral code the customer used, if any; kept the first time.",
    )

    def to_service(self, calling_code: str | None) -> ingest.OrderIn:
        return ingest.OrderIn(
            self.external_id,
            self.ordered_at,
            self.currency,
            self.value_minor,
            self.margin_minor,
            self.customer.to_service(calling_code) if self.customer else None,
            [ingest.RefundIn(r.external_id, r.amount_minor, r.refunded_at) for r in self.refunds],
            [t.to_service() for t in self.touchpoints],
            self.referral_code,
        )


class ConversionBody(BaseModel):
    external_id: ExternalId
    name: str = Field(min_length=1, max_length=60, description="lead, signup, booking_request…")
    occurred_at: AwareDatetime
    value_minor: Minor | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    customer: CustomerBody | None = None

    def to_service(self, calling_code: str | None) -> ingest.ConversionIn:
        return ingest.ConversionIn(
            self.external_id,
            self.name,
            self.occurred_at,
            self.value_minor,
            self.currency,
            self.customer.to_service(calling_code) if self.customer else None,
        )


class CheckoutBody(BaseModel):
    external_id: ExternalId = Field(description="The checkout or booking's id in your system.")
    started_at: AwareDatetime
    currency: str = Field(min_length=3, max_length=3)
    value_minor: Minor
    customer: CustomerBody | None = None
    summary: str | None = Field(
        default=None, max_length=200, description="What was in it, e.g. 'Delhi to Goa, 2 adults'."
    )
    resume_url: str | None = Field(
        default=None, max_length=2000, description="An https link back to the checkout."
    )

    def to_service(self, calling_code: str | None) -> ingest.CheckoutIn:
        return ingest.CheckoutIn(
            self.external_id,
            self.started_at,
            self.currency,
            self.value_minor,
            self.customer.to_service(calling_code) if self.customer else None,
            self.summary,
            self.resume_url,
        )


class CheckoutsIn(BaseModel):
    checkouts: list[CheckoutBody] = Field(min_length=1, max_length=MAX_ITEMS)


class OrdersIn(BaseModel):
    orders: list[OrderBody] = Field(min_length=1, max_length=MAX_ITEMS)


class ConversionsIn(BaseModel):
    conversions: list[ConversionBody] = Field(min_length=1, max_length=MAX_ITEMS)


class ItemOut(BaseModel):
    external_id: str
    outcome: Literal["created", "duplicate", "updated", "rejected"]
    id: UUID | None = None
    code: str | None = None
    detail: str | None = None
    refunds_added: int = 0


class ReceivedOut(BaseModel):
    created: int
    duplicate: int
    updated: int
    rejected: int
    refunds_added: int
    items: list[ItemOut]


class Signed:
    def __init__(self, ctx: OrgContext, brand_id: UUID, key_id: UUID) -> None:
        self.ctx, self.brand_id, self.key_id = ctx, brand_id, key_id


def _refused() -> ProblemError:
    return ProblemError(401, "signature_invalid", "the request is not signed with a usable key")


async def signed(
    request: Request,
    org_id: Annotated[UUID, Path()],
    brand_id: Annotated[UUID, Path()],
    maker: Maker,
    x_mos_key_id: Annotated[str | None, Header()] = None,
    x_mos_timestamp: Annotated[str | None, Header()] = None,
    x_mos_signature: Annotated[str | None, Header()] = None,
) -> Signed:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ProblemError(413, "body_too_large", f"at most {MAX_BODY} bytes per request")
    found = signing.claimed(x_mos_key_id, x_mos_timestamp, x_mos_signature)
    if found is None:
        raise _refused()
    keyring: Keyring = request.app.state.secret_keyring
    now = datetime.now(UTC)
    system = OrgContext(org_id, "system", None)
    async with tenant_session(system, maker) as session:
        status = await session.scalar(select(Organization.status).where(Organization.id == org_id))
        key = None
        if status is not None:
            key = await keys.verified(
                session, keyring, brand_id, found, request.method, request.url.path, body, now=now
            )
    if key is None:
        logger.info("ingestion signature refused", extra={"key_id": str(found.key_id)})
        raise _refused()
    if status == "suspended":
        raise ProblemError(403, "organization_suspended", "this organization is suspended")
    if status != "active":
        raise not_found("organization")
    return Signed(OrgContext(org_id, "api_key", key.id), brand_id, key.id)


Caller = Annotated[Signed, Depends(signed)]


def _out(received: ingest.Received) -> dict[str, Any]:
    return {
        **received.summary(),
        "items": [
            {
                "external_id": r.external_id,
                "outcome": r.outcome,
                "id": r.id,
                "code": r.code,
                "detail": r.detail,
                "refunds_added": r.refunds_added,
            }
            for r in received.results
        ],
    }


async def _audit(caller: Signed, received: ingest.Received, kind: str, session: Any) -> None:
    summary = received.summary()
    if summary["created"] or summary["updated"]:
        await audit.record(
            session,
            caller.ctx,
            f"commerce.{kind}_received",
            "brand",
            caller.brand_id,
            {
                **summary,
                "source": "api",
                "key_id": str(caller.key_id),
                "ids": [str(r.id) for r in received.results if r.outcome in ("created", "updated")][
                    :MAX_ITEMS
                ],
            },
        )


@router.post("/orders", response_model=ReceivedOut)
async def receive_orders(body: OrdersIn, caller: Caller, request: Request, maker: Maker) -> Any:
    """Orders from the brand's systems, each once by its external id. Refunds sent with an
    order that we do not have yet are added to it."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(caller.ctx, maker) as session:
        code = await org_calling_code(session, caller.ctx.org_id)
        received = await ingest.orders(
            session,
            caller.ctx,
            keyring,
            caller.brand_id,
            [o.to_service(code) for o in body.orders],
            ingest.Received("api", "live", received_with=caller.key_id),
            now=datetime.now(UTC),
        )
        await _audit(caller, received, "orders", session)
        # Referrals, loyalty points (backlog H.2.2, H.2.3) and finished checkouts.
        await recovery.orders_arrived(session, caller.ctx, caller.brand_id)
        # One review ask per order (Review Magnet), the same way for every customer.
        await review_asks.orders_arrived(session, caller.ctx, caller.brand_id, keyring)
    return _out(received)


@router.post("/conversions", response_model=ReceivedOut)
async def receive_conversions(
    body: ConversionsIn, caller: Caller, request: Request, maker: Maker
) -> Any:
    """Conversions that are not orders (leads, sign-ups), each once by its external id."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(caller.ctx, maker) as session:
        code = await org_calling_code(session, caller.ctx.org_id)
        received = await ingest.conversions(
            session,
            caller.ctx,
            keyring,
            caller.brand_id,
            [c.to_service(code) for c in body.conversions],
            ingest.Received("api", "live", received_with=caller.key_id),
            now=datetime.now(UTC),
        )
        await _audit(caller, received, "conversions", session)
    return _out(received)


@router.post("/checkouts", response_model=ReceivedOut)
async def receive_checkouts(
    body: CheckoutsIn, caller: Caller, request: Request, maker: Maker
) -> Any:
    """Checkouts or bookings someone started (backlog H.3.1), each once by its external id.
    An order from the same customer afterwards marks it recovered."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(caller.ctx, maker) as session:
        code = await org_calling_code(session, caller.ctx.org_id)
        received = await ingest.checkouts(
            session,
            caller.ctx,
            keyring,
            caller.brand_id,
            [c.to_service(code) for c in body.checkouts],
            ingest.Received("api", "live", received_with=caller.key_id),
            now=datetime.now(UTC),
        )
        await _audit(caller, received, "checkouts", session)
        await recovery.after_orders(session, caller.ctx, caller.brand_id)
    return _out(received)
