"""A brand's ingestion keys and its first-party orders and conversions (backlog 7.6.1).

Issuing (or rotating) and revoking a key is for owners (``ingestion_keys.manage``) with a
recent second factor; the secret is in the answer once and never again. Seeing which keys
exist needs ``data.manage``. Orders and conversions are read with ``analytics.read``: they
carry no one's address, only a keyed hash.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import money as campaign_money
from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.audit import service as audit
from mos.commerce import api as commerce
from mos.commerce import attribution, commercial, demo, imports, keys
from mos.commerce import comparison as money_comparison
from mos.commerce.customers import org_calling_code
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.measurement.values import MetricValue
from mos.recovery import service as recovery
from mos.review_asks import service as review_asks
from mos.tenancy.models import Brand, Organization
from mos.vault.secrets import Keyring, SecretStatus

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["commerce"])
ManageKeys = Annotated[BrandScope, Depends(brand_scope("ingestion_keys.manage"))]
SeeKeys = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
Manage = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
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
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> Any:
    """Orders in the window, newest first; ``offset`` skips that many to page through them
    (``/orders/count`` says how many there are)."""
    window = _window(start, end)
    async with tenant_session(scope.ctx, maker) as session:
        rows = await commerce.orders(
            session, scope.brand_id, *window, realm=data_realm, limit=limit, offset=offset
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


class OrderCountOut(BaseModel):
    count: int


@router.get("/orders/count", response_model=OrderCountOut)
async def count_orders(
    scope: Read,
    maker: Maker,
    start: Start = None,
    end: End = None,
    data_realm: Realm = "live",
) -> Any:
    """How many orders ``/orders`` lists for the same window and realm."""
    window = _window(start, end)
    async with tenant_session(scope.ctx, maker) as session:
        found = await commerce.order_count(session, scope.brand_id, *window, realm=data_realm)
    return {"count": found}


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
    added across currencies). No orders: unavailable, not zero. With neither start nor end,
    the window is the 30 full days ending yesterday in the brand's time zone, the same days
    the Money page's "30 days" counts."""
    async with tenant_session(scope.ctx, maker) as session:
        if start is None and end is None:
            win = _money_window(30, await _time_zone(session, scope.brand_id), None)
            window = (win.start, win.end)
            before = win.refunds_before
        else:
            window = _window(start, end)
            # Refunds made today are not in yet, as on the Money page.
            zone = await _time_zone(session, scope.brand_id)
            before = commercial.window(7, zone, datetime.now(UTC)).refunds_before
        rows = await commerce.revenue(
            session, scope.brand_id, *window, realm=data_realm, refunds_before=before
        )
    return {
        "start": window[0],
        "end": window[1],
        "data_realm": data_realm,
        "classification": "measured" if rows else "unavailable",
        "reason": None if rows else "No orders from your own shop in this period.",
        "by_currency": [r.__dict__ for r in rows],
    }


class SalesImportIn(BaseModel):
    kind: Literal["orders", "conversions"]
    csv: str = Field(min_length=1, max_length=imports.MAX_BYTES)
    time_zone: str | None = Field(
        default=None,
        max_length=64,
        description="For times without a zone; the brand's time zone when not given.",
    )
    default_calling_code: str | None = Field(
        default=None,
        pattern=r"^[1-9][0-9]{0,2}$",
        description="For phone numbers without a country code; the organization's "
        "country's code when not given.",
    )


class SalesRowProblemOut(BaseModel):
    line: int
    reason: str


class SalesImportOut(BaseModel):
    kind: Literal["orders", "conversions"]
    rows: int
    created: int
    duplicate: int = Field(description="Already received: nothing changed.")
    updated: int = Field(description="Orders that gained refunds.")
    refunds_added: int
    invalid: list[SalesRowProblemOut] = Field(description="The first 100 rows refused, by line.")
    invalid_count: int
    ignored_columns: list[str]


class SampleOrdersIn(BaseModel):
    days: int = Field(default=90, ge=1, le=demo.MAX_DAYS)


class SampleOrdersOut(BaseModel):
    data_realm: Literal["demo"] = "demo"
    orders_created: int
    conversions_created: int
    already_there: int


async def _time_zone(session: AsyncSession, brand_id: UUID) -> str:
    zone = await session.scalar(select(Brand.timezone).where(Brand.id == brand_id))
    return zone or "UTC"


@router.post("/orders/import", response_model=SalesImportOut)
async def import_orders(body: SalesImportIn, scope: Manage, request: Request, maker: Maker) -> Any:
    """Orders or conversions from a CSV file, each once by its id: the same file twice
    changes nothing. Rows that cannot be read are listed by line."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(scope.ctx, maker) as session:
        zone = body.time_zone or await _time_zone(session, scope.brand_id)
        result = await imports.run(
            session,
            scope.ctx,
            keyring,
            scope.brand_id,
            body.kind,
            body.csv,
            time_zone=zone,
            default_calling_code=body.default_calling_code
            or await org_calling_code(session, scope.ctx.org_id),
            now=datetime.now(UTC),
        )
        if body.kind == "orders":
            # The same steps as the signed orders API: referrals, points, finished checkouts.
            await recovery.orders_arrived(session, scope.ctx, scope.brand_id)
            await review_asks.orders_arrived(session, scope.ctx, scope.brand_id, keyring)
        await audit.record(
            session,
            scope.ctx,
            "commerce.imported",
            "brand",
            scope.brand_id,
            {
                "kind": body.kind,
                "rows": result.rows,
                "created": result.created,
                "duplicate": result.duplicate,
                "updated": result.updated,
                "refunds_added": result.refunds_added,
                "invalid": result.invalid_count,
                "ids": [str(i) for i in result.ids[:200]],
            },
        )
    return {
        **{k: v for k, v in result.__dict__.items() if k not in ("ids", "invalid")},
        "invalid": [{"line": p.line, "reason": p.reason} for p in result.invalid],
    }


@router.post("/orders/demo", response_model=SampleOrdersOut)
async def seed_demo_orders(
    body: SampleOrdersIn, scope: Manage, request: Request, maker: Maker
) -> Any:
    """Sample orders and leads for the days before today, in the demo realm only (badged,
    never added to live numbers). Seeding again makes the same ones and changes nothing."""
    keyring: Keyring = request.app.state.secret_keyring
    async with tenant_session(scope.ctx, maker) as session:
        zone = await _time_zone(session, scope.brand_id)
        org = await session.get(Organization, scope.ctx.org_id)
        currency = org.default_currency if org is not None else demo.CURRENCY
        seeded = await demo.seed(
            session,
            scope.ctx,
            keyring,
            scope.brand_id,
            days=body.days,
            time_zone=zone,
            now=datetime.now(UTC),
            currency=currency,
        )
        orders, leads = seeded.orders.summary(), seeded.conversions.summary()
        await audit.record(
            session,
            scope.ctx,
            "commerce.demo_seeded",
            "brand",
            scope.brand_id,
            {"days": body.days, "currency": currency, "orders": orders, "conversions": leads},
        )
    return {
        "orders_created": orders["created"],
        "conversions_created": leads["created"],
        "already_there": orders["duplicate"] + leads["duplicate"],
    }


class CreditOut(BaseModel):
    key: str | None = Field(description="The channel, or our campaign's id.")
    currency: str
    credited_minor: int
    orders: int = Field(description="Orders this channel or campaign had a share of.")


class AttributionOut(BaseModel):
    model: Literal["first_touch", "last_touch", "linear"]
    method: str
    lookback_days: int
    start: datetime
    end: datetime
    data_realm: str
    status: Literal["ok", "unavailable"]
    reason: str | None
    classification: Literal["calculated", "unavailable"]
    orders: int
    orders_with_touchpoints: int
    coverage_percent: str | None = Field(description="Share of orders with a touchpoint.")
    linear_min_coverage_percent: int
    by_channel: list[CreditOut]
    by_campaign: list[CreditOut]
    unattributed: list[CreditOut]
    limitations: list[str]


class PlatformFiguresOut(BaseModel):
    channel: str
    label: Literal["platform_reported"]
    conversions: MetricValue
    revenue: MetricValue
    provisional: bool


class PlatformReportedOut(BaseModel):
    start: date
    end: date
    data_realm: str
    note: str
    platforms: list[PlatformFiguresOut]


class AttributionSettingIn(BaseModel):
    linear_min_coverage_percent: int = Field(ge=0, le=100)


class AttributionSettingOut(BaseModel):
    linear_min_coverage_percent: int


def _credits(rows: list[attribution.Credit]) -> list[dict[str, Any]]:
    return [r.__dict__ for r in rows]


@router.get("/attribution", response_model=AttributionOut)
async def attribution_report(
    scope: Read,
    maker: Maker,
    model: Literal["first_touch", "last_touch", "linear"] = "last_touch",
    start: Start = None,
    end: End = None,
    data_realm: Realm = "live",
) -> Any:
    """First-party revenue in the window per channel and per our campaign under one model,
    with its window, coverage and limitations. Never adds platform-reported conversions.
    With neither start nor end, the window is the 30 full days ending yesterday in the
    brand's time zone, the same days ``/revenue`` and the Money page count."""
    async with tenant_session(scope.ctx, maker) as session:
        zone = await _time_zone(session, scope.brand_id)
        if start is None and end is None:
            win = _money_window(30, zone, None)
            window = (win.start, win.end)
        else:
            window = _window(start, end)
        # Refunds made today are not in yet, as on the Money page and in /revenue.
        before = commercial.window(7, zone, datetime.now(UTC)).refunds_before
        found = await commerce.attribution_report(
            session, scope.brand_id, *window, model, realm=data_realm, refunds_before=before
        )
    return {
        **{
            k: v
            for k, v in found.__dict__.items()
            if k
            not in (
                "by_channel",
                "by_campaign",
                "unattributed",
                "realm",
                "coverage_percent",
                "limitations",
            )
        },
        "data_realm": found.realm,
        "coverage_percent": None if found.coverage_percent is None else str(found.coverage_percent),
        "by_channel": _credits(found.by_channel),
        "by_campaign": _credits(found.by_campaign),
        "unattributed": _credits(found.unattributed),
        "limitations": list(found.limitations),
    }


@router.get("/attribution/platform-reported", response_model=PlatformReportedOut)
async def platform_reported(
    scope: Read,
    maker: Maker,
    start: Annotated[
        date | None, Query(description="First day; 30 days before end by default.")
    ] = None,
    end: Annotated[date | None, Query(description="Last day, included; today by default.")] = None,
    data_realm: Realm = "live",
) -> Any:
    """Each platform's own count of the conversions it claims, per platform. There is no
    total: platforms count the same order by their own rules, so they are never added up.
    With neither start nor end, the days are the 30 full days ending yesterday in the
    brand's time zone, the same days ``/revenue`` and the Money page count."""
    async with tenant_session(scope.ctx, maker) as session:
        if start is None and end is None:
            win = _money_window(30, await _time_zone(session, scope.brand_id), None)
            first, last = win.first, win.last
        else:
            last = end or datetime.now(UTC).date()
            first = start or last - timedelta(days=29)
        if first > last or (last - first).days > 400:
            raise ProblemError(
                422, "invalid_period", "the first day is before the last, at most 400 days"
            )
        figures = await commerce.platform_reported_figures(
            session, scope.brand_id, first, last, realm=data_realm
        )
    return {
        "start": first,
        "end": last,
        "data_realm": data_realm,
        "note": (
            "Each platform's own count by its own rules; never added together or to your own sales."
        ),
        "platforms": [f.__dict__ for f in figures],
    }


@router.get("/attribution-settings", response_model=AttributionSettingOut)
async def read_attribution_settings(scope: Read, maker: Maker) -> Any:
    async with tenant_session(scope.ctx, maker) as session:
        return {
            "linear_min_coverage_percent": await attribution.linear_min_coverage(
                session, scope.brand_id
            )
        }


@router.put("/attribution-settings", response_model=AttributionSettingOut)
async def change_attribution_settings(
    body: AttributionSettingIn, scope: Manage, maker: Maker
) -> Any:
    """The share of orders that must come with a touchpoint before an even split is shown."""
    async with tenant_session(scope.ctx, maker) as session:
        value = await attribution.set_linear_min_coverage(
            session, scope.ctx, scope.brand_id, body.linear_min_coverage_percent
        )
    return {"linear_min_coverage_percent": value}


class ChannelSpendOut(BaseModel):
    channel: str
    currency: str
    confirmed_minor: int
    estimated_minor: int
    days: int = Field(description="Days with spend recorded.")
    estimated_days: int = Field(description="Of them, days still the platform's estimate.")


class SpendLineOut(BaseModel):
    currency: str
    value: MetricValue
    confirmed_minor: int
    estimated_minor: int
    by_channel: list[ChannelSpendOut]


class RevenueLineOut(BaseModel):
    currency: str
    value: MetricValue
    orders: int
    gross_minor: int
    refunded_minor: int
    net_minor: int
    margin_minor: int | None = Field(description="Null unless every order has a margin.")
    orders_with_margin: int


class ChannelRoasOut(BaseModel):
    channel: str
    value: MetricValue


class RoasOut(BaseModel):
    model: Literal["first_touch", "last_touch", "linear"]
    method: str
    lookback_days: int
    value: MetricValue = Field(description="Over every ad channel that spent.")
    by_channel: list[ChannelRoasOut]
    coverage_percent: str | None = Field(description="Share of orders with a touchpoint.")


class AiCostLineOut(BaseModel):
    currency: str = Field(description="The price table's currency (US dollars today).")
    value: MetricValue
    cost_nanos: int = Field(description="Exact, in 10^-9 of the currency's major unit.")
    cost_minor: int = Field(description="Rounded half up to minor units.")
    calls: int = Field(description="AI calls (retries and fallbacks count once).")


class CustomersOut(BaseModel):
    new: int = Field(description="Customers whose first order we have is in the window.")
    returning: int
    orders_without_customer: int


class CommercialOut(BaseModel):
    days: int
    first_day: date
    last_day: date = Field(description="Included.")
    time_zone: str
    data_realm: Realm
    cost_scope: Literal["ad_spend"] = Field(
        description="What marketing cost counts for MER and contribution."
    )
    cost_scope_note: str
    cac_cost_scope: Literal["ad_spend_and_ai"] = Field(
        description="What the cost of winning a customer counts (OD-11, decided 2026-12-18)."
    )
    cac_cost_note: str
    currencies: list[str]
    spend: list[SpendLineOut] = Field(description="Per currency, never added across them.")
    revenue: list[RevenueLineOut] = Field(description="Per currency, net of refunds.")
    mer: MetricValue
    cac: MetricValue = Field(
        description="Ad spend plus AI cost per new customer when both are in one currency, "
        "else ad spend per new customer (the AI part is cac_ai)."
    )
    cac_ai: MetricValue | None = Field(
        description="AI cost per new customer, when AI is billed in another currency than the "
        "ads; never converted."
    )
    ai_cost: list[AiCostLineOut] = Field(
        description="The brand's AI calls, per currency; empty for sample data."
    )
    customers: CustomersOut
    contribution: MetricValue
    roas: list[RoasOut] = Field(description="One per attribution model.")
    limitations: list[str]


@router.get("/commercial", response_model=CommercialOut)
async def commercial_summary(
    scope: Read,
    maker: Maker,
    days: Annotated[int, Query(description="Full days in the window: 7, 30 or 90.")] = 30,
    last_day: Annotated[
        date | None, Query(description="Last day, included; yesterday in the brand's zone.")
    ] = None,
    data_realm: Realm = "live",
) -> Any:
    """Ad spend, AI cost, first-party sales, MER, ROAS per attribution model, the cost of
    winning a customer (ad spend plus AI) and what is left after ad spend, each a MetricValue
    naming its model and window; unavailable with the reason when it cannot be said. Per
    currency, with no exchange rates."""
    if days not in commercial.WINDOWS:
        raise ProblemError(422, "invalid_period", "days is 7, 30 or 90")
    async with tenant_session(scope.ctx, maker) as session:
        zone = await _time_zone(session, scope.brand_id)
        win = commercial.window(days, zone, datetime.now(UTC), last_day)
        found = await commerce.commercial_summary(session, scope.brand_id, win, realm=data_realm)
    return {
        "days": win.days,
        "first_day": win.first,
        "last_day": win.last,
        "time_zone": win.time_zone,
        "data_realm": found.realm,
        "cost_scope": found.cost_scope,
        "cost_scope_note": commercial.COST_SCOPE_NOTE,
        "cac_cost_scope": found.cac_cost_scope,
        "cac_cost_note": commercial.CAC_COST_NOTE,
        "currencies": found.currencies,
        "spend": [
            {**s.__dict__, "by_channel": [c.__dict__ for c in s.by_channel]} for s in found.spend
        ],
        "revenue": [r.__dict__ for r in found.revenue],
        "mer": found.mer,
        "cac": found.cac,
        "cac_ai": found.cac_ai,
        "ai_cost": [a.__dict__ for a in found.ai_cost],
        "customers": found.customers.__dict__,
        "contribution": found.contribution,
        "roas": [
            {**r.__dict__, "by_channel": [c.__dict__ for c in r.by_channel]} for r in found.roas
        ],
        "limitations": list(found.limitations),
    }


class CompareRowOut(BaseModel):
    key: str = Field(
        description="spend:<cur>, sales:<cur>, orders:<cur>, ai:<cur>, mer, cac, "
        "contribution or roas:<model>."
    )
    kind: Literal["spend", "sales", "orders", "ai", "mer", "cac", "contribution", "roas"]
    currency: str | None
    now: MetricValue
    before: MetricValue
    change: MetricValue = Field(description="Percent change, calculated; unavailable with why.")
    movement: Literal["up", "down", "flat", "unknown"]
    better: bool | None = Field(
        description="True when the move is the figure's better direction; null for spend."
    )


class CommercialCompareOut(BaseModel):
    days: int
    first_day: date
    last_day: date
    before_first_day: date
    before_last_day: date
    time_zone: str
    data_realm: Realm
    rows: list[CompareRowOut]


def _money_window(days: int, zone: str, last_day: date | None) -> commercial.Window:
    if days not in commercial.WINDOWS:
        raise ProblemError(422, "invalid_period", "days is 7, 30 or 90")
    return commercial.window(days, zone, datetime.now(UTC), last_day)


@router.get("/commercial/compare", response_model=CommercialCompareOut)
async def commercial_compare(
    scope: Read,
    maker: Maker,
    days: Annotated[int, Query(description="Full days in each window: 7, 30 or 90.")] = 30,
    last_day: Annotated[
        date | None, Query(description="Last day, included; yesterday in the brand's zone.")
    ] = None,
    data_realm: Realm = "live",
) -> Any:
    """The money summary for the window and the same number of days just before it, figure
    by figure, with the change in percent. Per currency, never converted; a figure missing
    in one window is unavailable there, never zero."""
    async with tenant_session(scope.ctx, maker) as session:
        win = _money_window(days, await _time_zone(session, scope.brand_id), last_day)
        found = await money_comparison.compare(session, scope.brand_id, win, realm=data_realm)
    return {
        "days": win.days,
        "first_day": found.now.first,
        "last_day": found.now.last,
        "before_first_day": found.before.first,
        "before_last_day": found.before.last,
        "time_zone": win.time_zone,
        "data_realm": data_realm,
        "rows": [
            {
                "key": r.key,
                "kind": r.kind,
                "currency": r.currency,
                "now": r.now,
                "before": r.before,
                "change": r.change.value,
                "movement": r.change.movement,
                "better": r.change.better,
            }
            for r in found.rows
        ],
    }


class CampaignMoneyLineOut(BaseModel):
    campaign_id: UUID | None = Field(description="Null: ads that belong to no campaign.")
    name: str
    currency: str
    spend: MetricValue
    sales: MetricValue = Field(description="Sales credited by the attribution model.")
    roas: MetricValue
    profit: MetricValue = Field(description="Credited margin less ad spend.")
    orders: int = Field(description="Orders credited in part or whole.")
    channels: list[str] = Field(description="Ad channels that spent for it.")


class CampaignMoneyOut(BaseModel):
    method: str
    days: int
    first_day: date
    last_day: date
    time_zone: str
    data_realm: Realm
    model: Literal["first_touch", "last_touch", "linear"]
    lookback_days: int
    lines: list[CampaignMoneyLineOut]
    notes: list[str]


@router.get("/commercial/campaigns", response_model=CampaignMoneyOut)
async def commercial_campaigns(
    scope: Read,
    maker: Maker,
    days: Annotated[int, Query(description="Full days in the window: 7, 30 or 90.")] = 30,
    last_day: Annotated[
        date | None, Query(description="Last day, included; yesterday in the brand's zone.")
    ] = None,
    model: attribution.Model = "last_touch",
    data_realm: Realm = "live",
) -> Any:
    """Per campaign and currency: ad spend, sales credited under one attribution model,
    return on ad spend and profit after ad spend (credited margin less spend), each a
    MetricValue; unavailable with the reason when it cannot be said."""
    async with tenant_session(scope.ctx, maker) as session:
        win = _money_window(days, await _time_zone(session, scope.brand_id), last_day)
        found = await campaign_money.by_campaign(
            session, scope.brand_id, win, model=model, realm=data_realm
        )
    return {
        "method": campaign_money.METHOD,
        "days": win.days,
        "first_day": win.first,
        "last_day": win.last,
        "time_zone": win.time_zone,
        "data_realm": data_realm,
        "model": found.model,
        "lookback_days": found.lookback_days,
        "lines": [line.__dict__ for line in found.lines],
        "notes": found.notes,
    }
