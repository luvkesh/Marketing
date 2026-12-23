"""Platform admin API (backlog 1.7.1): the operator lists organizations and suspends or
resumes them, and keeps the plan catalogue and each organization's plan (9.2.2). The back
office (1.7.3) adds one organization's details, people, plan and usage, costs and audit
trail. Separate from the product API: admin sign-in tokens only, allow-listed subjects, a
recent second factor, and the ``mos_platform`` database role. Reads change nothing and are
not audited; every change is, in the organization's own audit log."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from mos.api.deps import CurrentAdmin, PlatformMaker
from mos.api.plan_routes import LimitOut, missing_features
from mos.api.plan_routes import PlanOut as PlanStatusOut
from mos.api.usage_routes import MONTH, UsageOut, usage_out
from mos.billing import plans as plan_usage
from mos.billing import usage
from mos.core.config import Settings
from mos.core.db import OrgContext, set_tenant
from mos.core.errors import ProblemError
from mos.measurement.values import MetricValue
from mos.model_gateway import quota
from mos.plans import credits, price_list, requests
from mos.plans import service as plans
from mos.plans.models import Plan, PlanRequest
from mos.platform_admin import events
from mos.platform_admin import service as platform

router = APIRouter(prefix="/admin/v1", tags=["platform admin"])


class AskedPlanOut(BaseModel):
    plan: str = Field(description="The price list's plan key (growth).")
    name: str
    catalogue_key: str = Field(description="The plan to set: the newest price list's version.")
    billing: Literal["monthly", "yearly"]
    has_fee: bool = Field(
        default=True, description="False for a plan with no monthly fee: billing means nothing."
    )
    note: str | None
    created_at: datetime


def _asked(r: PlanRequest) -> AskedPlanOut:
    prices = price_list.load()
    found = next((p for p in prices.plans if p.key == r.plan), None)
    return AskedPlanOut(
        plan=r.plan,
        name=found.name if found is not None else r.plan,
        catalogue_key=prices.catalogue_key(found) if found is not None else r.plan,
        billing="yearly" if r.billing == "yearly" else "monthly",
        has_fee=found is None or found.price_month_minor > 0,
        note=r.note,
        created_at=r.created_at,
    )


class TenantOut(BaseModel):
    id: UUID
    name: str
    status: Literal["active", "suspended", "deleted"]
    data_realm: str
    created_at: datetime
    brands: int
    members: int
    # When a scheduled deletion will purge it, while one is open.
    purge_after: datetime | None
    plan_key: str | None = Field(
        default=None, description="Its plan (the default plan when none was assigned)."
    )
    ai_cost_month: list[MetricValue] = Field(
        default_factory=list,
        description="usage.ai_and_media_cost this UTC month, per currency it was spent in "
        "(USD 0 when nothing was), from model_usage.",
    )
    last_activity_at: datetime | None = Field(
        default=None, description="The newest event in its audit log (None: none yet)."
    )
    plan_request: AskedPlanOut | None = Field(
        default=None, description="The plan the business asked for on Plan & usage, if open."
    )


class StatusChange(BaseModel):
    # Kept in the organization's audit log.
    reason: str = Field(min_length=3, max_length=500)


def _out(
    t: platform.Tenant,
    view: platform.Overview | None = None,
    asked: dict[UUID, PlanRequest] | None = None,
) -> TenantOut:
    org = t.organization
    extras: dict[str, Any] = {}
    request = (asked or {}).get(org.id)
    if request is not None:
        extras["plan_request"] = _asked(request)
    if view is not None:
        month = usage.Month.of(datetime.now(UTC))
        spent = view.costs.get(org.id) or {"USD": (0, 0)}
        extras = {
            "plan_key": platform.plan_key(view, org.id),
            "ai_cost_month": [
                usage.cost_value(month, "ai_and_media_cost", currency, nanos, calls)
                for currency, (nanos, calls) in sorted(spent.items())
            ],
            "last_activity_at": view.last_activity.get(org.id),
            **extras,
        }
    return TenantOut(
        id=org.id,
        name=org.name,
        status=org.status,
        data_realm=org.data_realm,
        created_at=org.created_at,
        brands=t.brands,
        members=t.members,
        purge_after=t.purge_after,
        **extras,
    )


@router.get("/tenants", response_model=list[TenantOut])
async def list_tenants(admin: CurrentAdmin, maker: PlatformMaker) -> list[TenantOut]:
    """Every organization, newest first, with its plan, this month's AI spend and last
    activity."""
    since = usage.Month.of(datetime.now(UTC)).start
    async with maker() as session, session.begin():
        view = await platform.overview(session, since)
        asked = await requests.open_requests(session)
        return [_out(t, view, asked) for t in await platform.list_tenants(session)]


async def _change(
    admin: CurrentAdmin, maker: PlatformMaker, org_id: UUID, body: StatusChange, to: platform.Status
) -> TenantOut:
    async with maker() as session, session.begin():
        await platform.set_status(session, org_id, to, reason=body.reason, admin=admin.email)
    since = usage.Month.of(datetime.now(UTC)).start
    async with maker() as session, session.begin():
        # The same plan, cost and last activity as the list shows, not empty fields.
        view = await platform.overview(session, since)
        asked = await requests.open_requests(session)
        return _out(await platform.tenant(session, org_id), view, asked)


@router.post("/tenants/{org_id}/suspend", response_model=TenantOut)
async def suspend(
    org_id: UUID, body: StatusChange, admin: CurrentAdmin, maker: PlatformMaker
) -> TenantOut:
    """Members lose access to the organization and the Action Gateway refuses its actions
    until it is resumed."""
    return await _change(admin, maker, org_id, body, "suspended")


@router.post("/tenants/{org_id}/resume", response_model=TenantOut)
async def resume(
    org_id: UUID, body: StatusChange, admin: CurrentAdmin, maker: PlatformMaker
) -> TenantOut:
    return await _change(admin, maker, org_id, body, "active")


class PlanOut(BaseModel):
    key: str
    name: str
    seats: int | None
    brands: int | None
    ai_spend_month_minor: int | None = Field(description="Minor units of ai_currency.")
    ai_currency: str
    posts_month: int | None
    created_by: str
    created_at: datetime


class PlanIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    name: str = Field(min_length=2, max_length=80)
    seats: int | None = Field(default=None, ge=1, le=100_000)
    brands: int | None = Field(default=None, ge=1, le=10_000)
    ai_spend_month_minor: int | None = Field(default=None, ge=0, le=10**11)
    posts_month: int | None = Field(default=None, ge=0, le=10_000_000)


class PlanAssignment(BaseModel):
    plan_key: str = Field(max_length=40)
    reason: str = Field(min_length=3, max_length=500)


class AssignedOut(BaseModel):
    organization_id: UUID
    plan_key: str
    reason: str
    set_by: str
    set_at: datetime


def _plan(p: Plan) -> PlanOut:
    return PlanOut.model_validate(p, from_attributes=True)


@router.get("/plans", response_model=list[PlanOut])
async def list_plans(admin: CurrentAdmin, maker: PlatformMaker) -> list[PlanOut]:
    async with maker() as session, session.begin():
        return [_plan(p) for p in await plans.plans(session)]


@router.post("/plans", response_model=PlanOut, status_code=201)
async def create_plan(body: PlanIn, admin: CurrentAdmin, maker: PlatformMaker) -> PlanOut:
    """Add a plan. Plans never change: a new limit or price is a new plan."""
    async with maker() as session, session.begin():
        return _plan(await plans.create_plan(session, **body.model_dump(), admin=admin.email))


class ListedPlanOut(BaseModel):
    catalogue_key: str = Field(description="The plan's key once in the catalogue (growth_v2).")
    plan: str = Field(description="The price list's plan key (growth).")
    name: str
    in_catalogue: bool = Field(
        description="False: setting it adds it to the catalogue first, as plans-sync would."
    )


@router.get("/price-list", response_model=list[ListedPlanOut])
async def listed_plans(admin: CurrentAdmin, maker: PlatformMaker) -> list[ListedPlanOut]:
    """The newest price list's plans, the ones a business can ask for on Plan & usage, with
    whether each is in the catalogue yet."""
    prices = price_list.load()
    async with maker() as session:
        return [
            ListedPlanOut(
                catalogue_key=prices.catalogue_key(p),
                plan=p.key,
                name=p.name,
                in_catalogue=await session.get(Plan, prices.catalogue_key(p)) is not None,
            )
            for p in prices.plans
        ]


class PlanRequestClose(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/tenants/{org_id}/plan-request/decline", status_code=204)
async def decline_plan_request(
    org_id: UUID, body: PlanRequestClose, admin: CurrentAdmin, maker: PlatformMaker
) -> Response:
    """Close a business's open ask for a plan without changing its plan, with a reason kept
    in its audit log (404 when none is open)."""
    async with maker() as session, session.begin():
        await platform.tenant(session, org_id)
        await set_tenant(session, org_id, None)
        await requests.decline(session, org_id, reason=body.reason, admin=admin.email)
    return Response(status_code=204)


@router.put("/tenants/{org_id}/plan", response_model=AssignedOut)
async def set_plan(
    org_id: UUID, body: PlanAssignment, admin: CurrentAdmin, maker: PlatformMaker
) -> AssignedOut:
    """Put an organization on a plan (recorded in its audit log as the platform). A lower
    plan removes nothing; new seats, brands, posts and AI work wait until it is back under."""
    async with maker() as session, session.begin():
        await platform.tenant(session, org_id)
        await set_tenant(session, org_id, None)
        # A plan from the price list that plans-sync has not added yet is added now.
        await price_list.add_listed(session, body.plan_key, admin=admin.email)
        row = await plans.assign(
            session, org_id, body.plan_key, reason=body.reason, admin=admin.email
        )
        return AssignedOut.model_validate(row, from_attributes=True)


# --- the back office: one organization ---------------------------------------------------


class AdminBrandOut(BaseModel):
    id: UUID
    name: str
    status: str
    created_at: datetime


class AdminPersonOut(BaseModel):
    user_id: UUID
    email: str
    name: str | None
    role: str
    custom_role: str | None = Field(description="The organization's own role, if custom.")
    status: Literal["invited", "active", "revoked"]
    all_brands: bool = Field(description="False: limited to brand_count brands.")
    brand_count: int | None
    since: datetime


class AdminInvitationOut(BaseModel):
    email: str
    role: str
    expires_at: datetime
    created_at: datetime


class TenantDetailOut(BaseModel):
    tenant: TenantOut
    legal_name: str | None
    default_currency: str
    region: str
    brands: list[AdminBrandOut]
    people: list[AdminPersonOut]
    invitations: list[AdminInvitationOut] = Field(description="Open (pending, not expired) ones.")
    plan: PlanStatusOut
    plan_history: list[AssignedOut] = Field(description="Newest first.")


def _platform_ctx(org_id: UUID) -> OrgContext:
    # The platform reads the whole organization (every brand), changing nothing.
    return OrgContext(org_id=org_id, actor_type="platform", actor_id=None)


def _plan_status(status: plan_usage.PlanStatus) -> PlanStatusOut:
    return PlanStatusOut(
        missing_features=missing_features(status.plan.key),
        key=status.plan.key,
        name=status.plan.name,
        since=status.since,
        ai_currency=status.ai_currency,
        month_starts_at=status.month_starts_at,
        month_resets_at=status.month_resets_at,
        limits=[
            LimitOut(
                limit=u.limit,
                used=u.used,
                allowed=u.allowed,
                reached=u.allowed is not None and u.used >= u.allowed,
            )
            for u in status.limits
        ],
    )


@router.get("/tenants/{org_id}", response_model=TenantDetailOut)
async def get_tenant(
    org_id: UUID, admin: CurrentAdmin, maker: PlatformMaker, request: Request
) -> TenantDetailOut:
    """One organization for the back office: details, brands, people and open invitations,
    its plan with what it uses of each limit, and its plan history."""
    settings: Settings = request.app.state.settings
    defaults = quota.QuotaDefaults(
        settings.model_daily_quota_minor, settings.model_monthly_quota_minor
    )
    now = datetime.now(UTC)
    since = usage.Month.of(now).start
    async with maker() as session, session.begin():
        view = await platform.overview(session, since)
        listed = await platform.tenant(session, org_id)
        org = await platform.open_organization(session, org_id)
        brands = await platform.brands(session, org_id)
        people = await platform.people(session, org_id)
        invitations = await platform.open_invitations(session, org_id, now)
        status = await plan_usage.status(session, _platform_ctx(org_id), defaults, now)
        history = await platform.plan_history(session, org_id)
        asked = await requests.open_requests(session)
    return TenantDetailOut(
        tenant=_out(listed, view, asked),
        legal_name=org.legal_name,
        default_currency=org.default_currency,
        region=org.region,
        brands=[AdminBrandOut.model_validate(b, from_attributes=True) for b in brands],
        people=[
            AdminPersonOut(
                user_id=p.membership.user_id,
                email=p.email,
                name=p.name,
                role=p.membership.role,
                custom_role=p.custom_role,
                status=p.membership.status,
                all_brands=p.membership.brand_ids is None,
                brand_count=None if p.membership.brand_ids is None else len(p.membership.brand_ids),
                since=p.membership.created_at,
            )
            for p in people
        ],
        invitations=[
            AdminInvitationOut.model_validate(i, from_attributes=True) for i in invitations
        ],
        plan=_plan_status(status),
        plan_history=[AssignedOut.model_validate(h, from_attributes=True) for h in history],
    )


@router.get("/tenants/{org_id}/usage", response_model=UsageOut)
async def get_tenant_usage(
    org_id: UUID,
    admin: CurrentAdmin,
    maker: PlatformMaker,
    month: Annotated[str | None, Query(pattern=MONTH, description="YYYY-MM; this month.")] = None,
) -> UsageOut:
    """The organization's usage and costs for a month (usage_meter@1), as its owners see it."""
    now = datetime.now(UTC)
    chosen = usage.Month.parse(month) if month else usage.Month.of(now)
    async with maker() as session, session.begin():
        joined = (await platform.open_organization(session, org_id)).created_at
        found = await usage.month_usage(session, _platform_ctx(org_id), chosen, now)
    out = usage_out(chosen, found)
    if chosen.end <= joined:
        # Missing is not zero: a month that ended before the business joined has no usage.
        why = f"the business joined on {joined:%Y-%m-%d}, after this month"
        gone = {"status": "unavailable", "value": None, "classification": "unavailable"}
        out.figures = [f.model_copy(update={**gone, "reason": why}) for f in out.figures]
    return out


class AdminAuditEventOut(BaseModel):
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: UUID | None
    actor_email: str | None = Field(description="For a user actor, who it is.")
    action: str
    entity_type: str
    entity_id: UUID | None
    data: dict[str, Any]


class AdminAuditPageOut(BaseModel):
    events: list[AdminAuditEventOut] = Field(description="Newest first.")
    next_before_seq: int | None = Field(
        description="Pass as before_seq for the next, older page (None: no older events)."
    )


@router.get("/tenants/{org_id}/audit", response_model=AdminAuditPageOut)
async def get_tenant_audit(
    org_id: UUID,
    admin: CurrentAdmin,
    maker: PlatformMaker,
    before_seq: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    action: Annotated[
        str | None,
        Query(max_length=100, pattern=r"^[a-z0-9_.]+$", description="Action prefix, e.g. org."),
    ] = None,
) -> AdminAuditPageOut:
    """The organization's audit trail, newest first, a page at a time."""
    async with maker() as session, session.begin():
        await platform.open_organization(session, org_id)
        page = await platform.audit_trail(
            session, org_id, before_seq=before_seq, limit=limit, action_prefix=action
        )
    return AdminAuditPageOut(
        events=[
            AdminAuditEventOut(
                seq=e.seq,
                occurred_at=e.occurred_at,
                actor_type=e.actor_type,
                actor_id=e.actor_id,
                actor_email=page.emails.get(e.actor_id) if e.actor_id else None,
                action=e.action,
                entity_type=e.entity_type,
                entity_id=e.entity_id,
                data=e.data,
            )
            for e in page.events
        ],
        next_before_seq=page.next_before,
    )


class CreditGrantIn(BaseModel):
    credits: int = Field(ge=1, le=10_000_000)
    source: Literal["pack", "trial", "adjustment"]
    # What the grant is for (an order or ticket reference): the same key grants once.
    key: str = Field(min_length=3, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9:._-]+$")
    expires_at: datetime | None = Field(default=None, description="None: they do not end.")
    note: str = Field(min_length=3, max_length=500)


class CreditGrantOut(BaseModel):
    id: UUID
    organization_id: UUID
    credits: int
    source: str
    key: str
    expires_at: datetime | None
    created_by: str
    created_at: datetime


@router.post("/tenants/{org_id}/credits", response_model=CreditGrantOut, status_code=201)
async def grant_credits(
    org_id: UUID, body: CreditGrantIn, admin: CurrentAdmin, maker: PlatformMaker
) -> CreditGrantOut:
    """Add credits to an organization (a pack, the trial or an adjustment), recorded in its
    audit log as the platform. The same key again returns the first grant unchanged."""
    if body.expires_at is not None and body.expires_at.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give expires_at with a time zone")
    async with maker() as session, session.begin():
        await platform.tenant(session, org_id)
        await set_tenant(session, org_id, None)
        row = await credits.grant(
            session,
            OrgContext(org_id=org_id, actor_type="platform", actor_id=None),
            credits=body.credits,
            source=body.source,
            key=f"operator:{body.key}",
            expires_at=body.expires_at,
            by=admin.email,
            note=body.note,
            refuse_ended=True,
        )
        return CreditGrantOut.model_validate(row, from_attributes=True)


class SetAsideOut(BaseModel):
    id: UUID
    organization_id: UUID
    brand_id: UUID | None
    event_type: str
    entity_type: str
    entity_id: UUID
    occurred_at: datetime
    set_aside_at: datetime
    # Why the relay could not deliver it.
    relay_error: str


class DeliveryOut(BaseModel):
    pending: int
    oldest_pending_at: datetime | None
    lag_seconds: float | None = Field(
        description="How long the oldest undelivered event has waited; null when none waits."
    )
    set_aside_total: int
    set_aside: list[SetAsideOut] = Field(description="Newest first, at most 200.")


def _delivery(d: events.Delivery) -> DeliveryOut:
    return DeliveryOut(
        pending=d.pending,
        oldest_pending_at=d.oldest_pending_at,
        lag_seconds=d.lag_seconds,
        set_aside_total=d.set_aside_total,
        set_aside=[
            SetAsideOut(
                id=e.id,
                organization_id=e.organization_id,
                brand_id=e.brand_id,
                event_type=e.event_type,
                entity_type=e.entity_type,
                entity_id=e.entity_id,
                occurred_at=e.occurred_at,
                set_aside_at=e.relayed_at or e.occurred_at,
                relay_error=e.relay_error or "",
            )
            for e in d.set_aside
        ],
    )


@router.get("/events", response_model=DeliveryOut)
async def event_delivery(admin: CurrentAdmin, maker: PlatformMaker) -> DeliveryOut:
    """How far behind event delivery is (approvals, publishing, sends and syncs all start
    from events), and the events the relay set aside because they could never be delivered.
    Delivery state only: never an event's data."""
    async with maker() as session, session.begin():
        return _delivery(await events.delivery(session))


@router.post("/events/{event_id}/redeliver", response_model=DeliveryOut)
async def redeliver_event(
    event_id: UUID, body: StatusChange, admin: CurrentAdmin, maker: PlatformMaker
) -> DeliveryOut:
    """Send a set-aside event again once its cause is fixed. If it still cannot be
    delivered, the relay sets it aside again."""
    async with maker() as session, session.begin():
        await events.redeliver(session, event_id, reason=body.reason, admin=admin.email)
    async with maker() as session, session.begin():
        return _delivery(await events.delivery(session))
