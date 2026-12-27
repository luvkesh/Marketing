"""Organization and brand lifecycle."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, get_sessionmaker, set_tenant
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam.models import Membership
from mos.plans import service as plans
from mos.tenancy.models import Brand, Organization


@dataclass(frozen=True)
class CreatedOrganization:
    organization: Organization
    brand: Brand
    membership: Membership


async def create_organization(
    *,
    owner_user_id: UUID,
    name: str,
    brand_name: str,
    default_currency: str = "INR",
    country: str = "IN",
    timezone: str = "Asia/Kolkata",
    data_realm: str = "live",
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> CreatedOrganization:
    """Create an organization with its first brand and the creator as owner.

    The new id is generated first and set as the tenant context, so every insert passes
    the RLS ``WITH CHECK`` for its own organization and nothing else.
    """
    org_id = uuid7()
    ctx = OrgContext(
        org_id=org_id, actor_type="user", actor_id=owner_user_id, user_id=owner_user_id
    )
    maker = maker or get_sessionmaker()
    async with maker() as session, session.begin():
        await set_tenant(session, org_id, owner_user_id)
        org = Organization(
            id=org_id,
            name=name,
            default_currency=default_currency,
            country=country,
            region="ap-south-1",
            status="active",
            data_realm=data_realm,
        )
        session.add(org)
        await session.flush()
        brand = Brand(
            organization_id=org_id,
            name=brand_name,
            timezone=timezone,
            default_language="en-IN",
            status="active",
        )
        membership = Membership(
            organization_id=org_id, user_id=owner_user_id, role="owner", status="active"
        )
        session.add_all([brand, membership])
        await session.flush()
        await audit.record(session, ctx, "organization.created", "organization", org_id, {})
        await audit.record(session, ctx, "brand.created", "brand", brand.id, {})
        await audit.record(
            session, ctx, "membership.created", "membership", membership.id, {"role": "owner"}
        )
    return CreatedOrganization(org, brand, membership)


async def list_brands(session: AsyncSession, ctx: OrgContext) -> list[Brand]:
    query = select(Brand).where(Brand.organization_id == ctx.org_id).order_by(Brand.name)
    if ctx.brand_ids is not None:
        query = query.where(Brand.id.in_(ctx.brand_ids))
    return list((await session.scalars(query)).all())


def whole_organization(ctx: OrgContext) -> None:
    """Refuse a person who is limited to some brands. What belongs to the whole organization
    (a new brand, the organization's own settings) reaches past any one brand, so a role's
    permission is not enough for someone whose access stops at their brands."""
    if ctx.brand_ids is not None:
        raise ProblemError(
            403,
            "all_brands_required",
            "only people with access to every brand can change this for the organization",
        )


async def create_brand(
    session: AsyncSession, ctx: OrgContext, *, name: str, timezone: str, default_language: str
) -> Brand:
    whole_organization(ctx)
    await plans.lock(session, ctx.org_id)
    active = await session.scalar(
        select(func.count())
        .select_from(Brand)
        .where(Brand.organization_id == ctx.org_id, Brand.status == "active")
    )
    await plans.check(session, ctx.org_id, "brands", int(active or 0))
    # The organization's lock above makes this read safe against a second request.
    taken = await session.scalar(
        select(Brand.id).where(Brand.organization_id == ctx.org_id, Brand.name == name)
    )
    if taken is not None:
        raise ProblemError(409, "brand_name_taken", "a brand with this name already exists")
    brand = Brand(
        organization_id=ctx.org_id,
        name=name,
        timezone=timezone,
        default_language=default_language,
        status="active",
    )
    session.add(brand)
    await session.flush()
    # No name in the kept history: the brand row holds it (``about`` on the audit list).
    await audit.record(session, ctx, "brand.created", "brand", brand.id, {})
    return brand


async def update_brand(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, changes: dict[str, str]
) -> Brand:
    """Change a brand's time zone or language, with the before and after in the history.

    Times already saved keep their own zone (a scheduled post, a budget's day); only what
    reads the brand's clock from now on follows the change.
    """
    brand = await session.scalar(
        select(Brand)
        .where(Brand.id == brand_id, Brand.organization_id == ctx.org_id)
        .with_for_update()
    )
    if brand is None:
        raise not_found("brand")
    changed = {k: v for k, v in changes.items() if getattr(brand, k) != v}
    if changed:
        before = {k: getattr(brand, k) for k in changed}
        for key, value in changed.items():
            setattr(brand, key, value)
        await session.flush()
        await audit.record(
            session, ctx, "brand.updated", "brand", brand.id, {"before": before, "after": changed}
        )
    return brand
