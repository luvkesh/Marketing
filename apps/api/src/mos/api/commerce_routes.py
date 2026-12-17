"""A brand's ingestion keys and its first-party orders and conversions (backlog 7.6.1).

Issuing (or rotating) and revoking a key is for owners (``ingestion_keys.manage``) with a
recent second factor; the secret is in the answer once and never again. Seeing which keys
exist needs ``data.manage``. Orders and conversions are read with ``analytics.read``: they
carry no one's address, only a keyed hash.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.commerce import api as commerce
from mos.commerce import keys
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.vault.secrets import Keyring, SecretStatus

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["commerce"])
ManageKeys = Annotated[BrandScope, Depends(brand_scope("ingestion_keys.manage"))]
SeeKeys = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
Read = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Realm = Literal["live", "demo"]
MAX_WINDOW = timedelta(days=400)


class IngestionKeyOut(BaseModel):
    id: UUID = Field(description="Sent as X-MOS-Key-Id.")
    version: int
    status: Literal["active", "retired"]
    usable: bool = Field(description="Whether a request signed with it is accepted now.")
    usable_until: datetime | None = Field(
        description="A rotated key keeps working until then; null for an active key, or a "
        "retired one that no longer works."
    )
    created_at: datetime
    created_by: UUID | None


class IssuedKeyOut(BaseModel):
    key: IngestionKeyOut
    secret: str = Field(description="Shown once. Key the HMAC-SHA256 signature with it.")
    replaced: IngestionKeyOut | None
    signing: str = Field(description="How to sign a request.")


class OrderOut(BaseModel):
    id: UUID
    source: str
    external_id: str
    ordered_at: datetime
    currency: str
    value_minor: int
    refunded_minor: int
    net_minor: int
    margin_minor: int | None
    has_customer: bool
    data_realm: str


class ConversionOut(BaseModel):
    id: UUID
    source: str
    external_id: str
    name: str
    occurred_at: datetime
    value_minor: int | None
    currency: str | None
    has_customer: bool
    data_realm: str


class RevenueOut(BaseModel):
    currency: str
    orders: int
    gross_minor: int
    refunded_minor: int
    net_minor: int
    margin_minor: int | None = Field(description="Null unless every order has a margin.")
    orders_with_margin: int
    customers: int = Field(
        description="Distinct customer references (orders without one not counted)."
    )


class RevenueReport(BaseModel):
    start: datetime
    end: datetime
    data_realm: Realm
    classification: Literal["measured", "unavailable"]
    reason: str | None
    source: str = "first_party_orders"
    by_currency: list[RevenueOut]


SIGNING = (
    "Send X-MOS-Key-Id (this key's id), X-MOS-Timestamp (seconds since 1970, UTC) and "
    "X-MOS-Signature: v1=<hex HMAC-SHA256 keyed with the secret of "
    "'<timestamp>.<METHOD>.<path>.' followed by the raw body>. Requests more than five "
    "minutes old are refused."
)


def _key(found: SecretStatus, now: datetime) -> dict[str, Any]:
    return {
        "id": found.id,
        "version": found.version,
        "status": found.status,
        "usable": found.usable(now),
        "usable_until": found.usable_until,
        "created_at": found.created_at,
        "created_by": found.created_by,
    }


def _window(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    end = end or datetime.now(UTC)
    start = start or end - timedelta(days=30)
    if start.tzinfo is None or end.tzinfo is None:
        raise ProblemError(422, "invalid_period", "give times with their time zone")
    if start >= end:
        raise ProblemError(422, "invalid_period", "start is before end")
    if end - start > MAX_WINDOW:
        raise ProblemError(422, "range_too_long", "at most 400 days at a time")
    return start, end


Start = Annotated[datetime | None, Query(description="Inclusive; 30 days before end by default.")]
End = Annotated[datetime | None, Query(description="Exclusive; now by default.")]


@router.post("/ingestion-keys", response_model=IssuedKeyOut, status_code=201)
async def issue_ingestion_key(
    scope: ManageKeys, recent: RecentSignIn, request: Request, maker: Maker
) -> Any:
    """A new key for the brand's systems to sign orders and conversions with. When the brand
    has one, it is rotated: the old key keeps working for a day."""
    recent.require("ingestion_keys.manage")
    keyring: Keyring = request.app.state.secret_keyring
    now = datetime.now(UTC)
    async with tenant_session(scope.ctx, maker) as session:
        issued = await keys.issue(session, scope.ctx, keyring, scope.brand_id, now=now)
    return {
        "key": _key(issued.key, now),
        "secret": issued.secret,
        "replaced": _key(issued.replaced, now) if issued.replaced else None,
        "signing": SIGNING,
    }


@router.get("/ingestion-keys", response_model=list[IngestionKeyOut])
async def list_ingestion_keys(scope: SeeKeys, maker: Maker) -> Any:
    """The brand's keys, newest first, without their secrets."""
    now = datetime.now(UTC)
    async with tenant_session(scope.ctx, maker) as session:
        return [_key(k, now) for k in await keys.listed(session, scope.brand_id)]


@router.post("/ingestion-keys/{key_id}/revoke", response_model=IngestionKeyOut)
async def revoke_ingestion_key(
    key_id: UUID, scope: ManageKeys, recent: RecentSignIn, maker: Maker
) -> Any:
    """Stops a key at once, also one still in its rotation's grace period."""
    recent.require("ingestion_keys.manage")
    now = datetime.now(UTC)
    async with tenant_session(scope.ctx, maker) as session:
        found = await keys.revoke(session, scope.ctx, scope.brand_id, key_id, now=now)
    if found is None:
        raise not_found("ingestion key")
    return _key(found, now)


@router.get("/orders", response_model=list[OrderOut])
async def list_orders(
    scope: Read,
    maker: Maker,
    start: Start = None,
    end: End = None,
    data_realm: Realm = "live",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    """Orders in the window, newest first."""
    window = _window(start, end)
    async with tenant_session(scope.ctx, maker) as session:
        rows = await commerce.orders(
            session, scope.brand_id, *window, realm=data_realm, limit=limit
        )
    return [
        {
            "id": r.id,
            "source": r.source,
            "external_id": r.external_id,
            "ordered_at": r.ordered_at,
            "currency": r.currency,
            "value_minor": r.value_minor,
            "refunded_minor": r.refunded_minor,
            "net_minor": r.net_minor,
            "margin_minor": r.margin_minor,
            "has_customer": r.customer_ref is not None,
            "data_realm": r.data_realm,
        }
        for r in rows
    ]


@router.get("/conversions", response_model=list[ConversionOut])
async def list_conversions(
    scope: Read,
    maker: Maker,
    start: Start = None,
    end: End = None,
    data_realm: Realm = "live",
    name: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    """First-party conversions in the window, newest first."""
    window = _window(start, end)
    async with tenant_session(scope.ctx, maker) as session:
        rows = await commerce.conversions(
            session, scope.brand_id, *window, realm=data_realm, name=name, limit=limit
        )
    return [
        {
            "id": r.id,
            "source": r.source,
            "external_id": r.external_id,
            "name": r.name,
            "occurred_at": r.occurred_at,
            "value_minor": r.value_minor,
            "currency": r.currency,
            "has_customer": r.customer_ref is not None,
            "data_realm": r.data_realm,
        }
        for r in rows
    ]


@router.get("/revenue", response_model=RevenueReport)
async def first_party_revenue(
    scope: Read,
    maker: Maker,
    start: Start = None,
    end: End = None,
    data_realm: Realm = "live",
) -> Any:
    """First-party revenue in the window per currency, net of the refunds received (never
    added across currencies). No orders: unavailable, not zero."""
    window = _window(start, end)
    async with tenant_session(scope.ctx, maker) as session:
        rows = await commerce.revenue(session, scope.brand_id, *window, realm=data_realm)
    return {
        "start": window[0],
        "end": window[1],
        "data_realm": data_realm,
        "classification": "measured" if rows else "unavailable",
        "reason": None if rows else "no first-party orders in this window",
        "by_currency": [r.__dict__ for r in rows],
    }
