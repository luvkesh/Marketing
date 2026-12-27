"""Business intelligence API (backlog E1.4): profile, guidelines, claims, catalog, audiences."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Path, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.api import crud
from mos.api.bi_schemas import (
    AdAccountDetailIn,
    AdAccountDetailOut,
    AudienceIn,
    AudienceOut,
    BrandStyleOut,
    ClaimAction,
    ClaimIn,
    ClaimOut,
    ClaimPatch,
    CompetitorIn,
    CompetitorLogoOut,
    CompetitorOut,
    GuidelineIn,
    GuidelineOut,
    GuidelinesOverview,
    ImportOut,
    MarginOut,
    MarketIn,
    MarketOut,
    ProductIn,
    ProductOut,
    ProductPatch,
    ProfileDiffOut,
    ProfileVersionOut,
    ProposalDecision,
)
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.audience.guard import SensitiveAttributeError, check_definition
from mos.audience.models import AudienceSegment
from mos.brand import service as brand_svc
from mos.brand.models import GUIDELINE_SECTIONS, ApprovedClaim
from mos.brand.schemas import BrandStyle, CompanyProfileContent
from mos.catalog import service as catalog
from mos.catalog.models import AdAccountDetail, Competitor, Market, Product
from mos.competitors import logos as competitor_logos
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.creative import brand_card
from mos.languages import service as languages
from mos.research.fetch import PageFetcher
from mos.research.site import normalize_domain
from mos.tenancy.models import Brand, Organization

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}")

Read = Annotated[BrandScope, Depends(brand_scope("company.read"))]
WriteCompany = Annotated[BrandScope, Depends(brand_scope("company.write"))]
WriteGuidelines = Annotated[BrandScope, Depends(brand_scope("guidelines.write"))]
ApproveClaims = Annotated[BrandScope, Depends(brand_scope("claims.approve"))]
WriteCatalog = Annotated[BrandScope, Depends(brand_scope("catalog.write"))]
WriteAudience = Annotated[BrandScope, Depends(brand_scope("audience.write"))]
# Version numbers are INTEGER columns: a larger number was a server error in the query.
ProfileVersion = Annotated[int, Query(ge=1, le=2_147_483_647)]
VersionPath = Annotated[int, Path(ge=1, le=2_147_483_647)]
# The version the person's form was loaded with (0: there was none yet). A save made after
# someone else saved a newer one is refused with 409 version_conflict.
ExpectedVersion = Annotated[
    int | None,
    Query(
        ge=0,
        le=2_147_483_647,
        description="The version the form was loaded with (0: none yet); 409 version_conflict "
        "when another was saved since.",
    ),
]


async def _brand_exists(session: AsyncSession, brand_id: UUID) -> Brand:
    brand: Brand | None = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    return brand


# --- company profile ----------------------------------------------------------------------


@router.get("/profile", response_model=ProfileVersionOut | None, tags=["company"])
async def get_profile(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        return await brand_svc.current_profile(session, s.brand_id)


# Profile fields a save keeps when its body leaves them out (put_profile).
_PROFILE_KEPT = frozenset({"brand_style", "website", "instagram"})


@router.put("/profile", response_model=ProfileVersionOut, tags=["company"])
async def put_profile(
    body: CompanyProfileContent,
    s: WriteCompany,
    maker: Maker,
    expected_version: ExpectedVersion = None,
) -> Any:
    """Saves a new version. Fields set elsewhere keep their current value when the body
    leaves them out: ``brand_style`` (set on its own, with PUT /style), and the website and
    Instagram name given at the start of setup, which the Company profile form does not show.
    Sending one, even as null, changes it."""
    content = body.model_dump(mode="json")
    async with tenant_session(s.ctx, maker) as session:
        kept = _PROFILE_KEPT - body.model_fields_set
        if kept:
            previous = await brand_svc.current_profile(session, s.brand_id)
            for field in kept:
                content[field] = (previous.content if previous else {}).get(field)
        return await brand_svc.save_profile(
            session, s.ctx, s.brand_id, content, expected_version=expected_version
        )


@router.get("/profile/versions", response_model=list[ProfileVersionOut], tags=["company"])
async def list_profile_versions(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await brand_svc.profile_versions(session, s.brand_id)


@router.get("/profile/diff", response_model=ProfileDiffOut, tags=["company"])
async def diff_profile(
    s: Read, maker: Maker, from_version: ProfileVersion, to_version: ProfileVersion
) -> ProfileDiffOut:
    async with tenant_session(s.ctx, maker) as session:
        a = await brand_svc.profile_version(session, s.brand_id, from_version)
        b = await brand_svc.profile_version(session, s.brand_id, to_version)
    return ProfileDiffOut(
        from_version=from_version,
        to_version=to_version,
        changes=brand_svc.diff(a.content, b.content),
    )


@router.post(
    "/profile/versions/{version}/restore", response_model=ProfileVersionOut, tags=["company"]
)
async def restore_profile(version: VersionPath, s: WriteCompany, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        old = await brand_svc.profile_version(session, s.brand_id, version)
        return await brand_svc.save_profile(session, s.ctx, s.brand_id, dict(old.content))


# --- brand style and the brand card -------------------------------------------------------


async def _style_out(session: AsyncSession, brand_id: UUID) -> BrandStyleOut:
    card = await brand_card.load(session, brand_id)
    profile = await brand_svc.current_profile(session, brand_id)
    return BrandStyleOut(
        style=card.style,
        card=card.text,
        picture_look=card.look,
        profile_version=profile.version if profile else None,
        core_groups=sum(1 for a in card.audiences if a.role == "core"),
        niche_groups=sum(1 for a in card.audiences if a.role == "niche"),
    )


@router.get("/style", response_model=BrandStyleOut, tags=["guidelines"])
async def get_style(s: Read, maker: Maker) -> BrandStyleOut:
    """The brand's style and the card every writer, the Brand Guardian and every picture
    or video prompt read (``card`` and ``picture_look`` are None while nothing is set)."""
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        return await _style_out(session, s.brand_id)


@router.put("/style", response_model=BrandStyleOut, tags=["guidelines"])
async def put_style(
    body: BrandStyle,
    s: WriteGuidelines,
    maker: Maker,
    expected_version: ExpectedVersion = None,
) -> BrandStyleOut:
    """Saves the style as a new company profile version (nothing else changes)."""
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        previous = await brand_svc.current_profile(session, s.brand_id)
        content = (
            dict(previous.content)
            if previous is not None
            else CompanyProfileContent().model_dump(mode="json")
        )
        content["brand_style"] = body.model_dump(mode="json")
        await brand_svc.save_profile(
            session,
            s.ctx,
            s.brand_id,
            content,
            expected_version=expected_version,
            what="brand style",
        )
        return await _style_out(session, s.brand_id)


# --- guidelines ---------------------------------------------------------------------------


@router.get("/guidelines", response_model=GuidelinesOverview, tags=["guidelines"])
async def get_guidelines(s: Read, maker: Maker) -> GuidelinesOverview:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        confirmed, pending = await brand_svc.guidelines_overview(session, s.brand_id)
    have = {g.section for g in confirmed}
    return GuidelinesOverview(
        confirmed=[GuidelineOut.model_validate(g) for g in confirmed],
        pending_proposals=[GuidelineOut.model_validate(g) for g in pending],
        missing_sections=[sec for sec in GUIDELINE_SECTIONS if sec not in have],
    )


@router.put("/guidelines/{section}", response_model=GuidelineOut, tags=["guidelines"])
async def put_guideline(
    section: str,
    body: GuidelineIn,
    s: WriteGuidelines,
    maker: Maker,
    expected_version: ExpectedVersion = None,
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await brand_svc.confirm_section(
            session, s.ctx, s.brand_id, section, body.content, expected_version=expected_version
        )


@router.get("/guidelines/{section}/history", response_model=list[GuidelineOut], tags=["guidelines"])
async def guideline_history(section: str, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await brand_svc.section_history(session, s.brand_id, section)


@router.post(
    "/guidelines/proposals/{proposal_id}/decision", response_model=GuidelineOut, tags=["guidelines"]
)
async def decide_guideline(  # type: ignore[no-untyped-def]
    proposal_id: UUID, body: ProposalDecision, s: WriteGuidelines, maker: Maker
):
    async with tenant_session(s.ctx, maker) as session:
        return await brand_svc.decide_proposal(
            session, s.ctx, s.brand_id, proposal_id, accept=body.accept
        )


# --- claims ---------------------------------------------------------------------------------


@router.get("/claims", response_model=list[ClaimOut], tags=["claims"])
async def list_claims(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        claims = list(
            await crud.list_rows(session, ApprovedClaim, s.brand_id, ApprovedClaim.created_at)
        )
        return await _claims_out(session, s.ctx, s.brand_id, claims)


async def _claims_out(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, claims: list[ApprovedClaim]
) -> list[ClaimOut]:
    """Statements with what the signed-in person may do with each, and whether each was
    self-approved (brand.service.claim_decisions)."""
    rules = await brand_svc.claim_decisions(session, ctx, brand_id, claims)
    out = []
    for c in claims:
        may, may_self, self_approved = rules[c.id]
        out.append(
            ClaimOut.model_validate(c).model_copy(
                update={
                    "you_may_decide": may,
                    "you_may_self_approve": may_self,
                    "self_approved": self_approved,
                }
            )
        )
    return out


def _claim_fields(body: ClaimIn | ClaimPatch, *, exclude_unset: bool = False) -> dict[str, Any]:
    """JSON for the evidence column; validity dates stay dates (the date columns refuse
    strings)."""
    fields = body.model_dump(mode="json", exclude_unset=exclude_unset)
    for key in ("valid_from", "valid_to"):
        if key in fields:
            fields[key] = getattr(body, key)
    return fields


@router.post("/claims", response_model=ClaimOut, status_code=201, tags=["claims"])
async def create_claim(body: ClaimIn, s: WriteGuidelines, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        return await brand_svc.create_claim(session, s.ctx, s.brand_id, _claim_fields(body))


@router.patch("/claims/{claim_id}", response_model=ClaimOut, tags=["claims"])
async def patch_claim(claim_id: UUID, body: ClaimPatch, s: WriteGuidelines, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await brand_svc.update_claim(
            session, s.ctx, s.brand_id, claim_id, _claim_fields(body, exclude_unset=True)
        )


@router.post("/claims/{claim_id}/submit", response_model=ClaimOut, tags=["claims"])
async def submit_claim(claim_id: UUID, s: WriteGuidelines, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        claim = await brand_svc.transition_claim(session, s.ctx, s.brand_id, claim_id, "submit")
        return (await _claims_out(session, s.ctx, s.brand_id, [claim]))[0]


@router.post("/claims/{claim_id}/decision", response_model=ClaimOut, tags=["claims"])
async def decide_claim(claim_id: UUID, body: ClaimAction, s: ApproveClaims, maker: Maker) -> Any:
    if body.action == "submit":
        raise ProblemError(422, "validation_failed", "use /submit")
    async with tenant_session(s.ctx, maker) as session:
        claim = await brand_svc.transition_claim(
            session,
            s.ctx,
            s.brand_id,
            claim_id,
            body.action,
            body.note,
            self_approve=body.self_approve,
        )
        return (await _claims_out(session, s.ctx, s.brand_id, [claim]))[0]


# --- products -------------------------------------------------------------------------------


def _product_out(p: Product) -> ProductOut:
    out = ProductOut.model_validate(p)
    m = catalog.gross_margin(p.price_minor, p.unit_cost_minor)
    out.gross_margin = MarginOut(value_pct=m.value_pct, status=m.status, reason=m.reason)
    return out


ProductStatus = Literal["active", "archived"]
ProductSearch = Annotated[
    str | None,
    Query(max_length=100, description="Only products whose name or code (SKU) has this text."),
]


def _products_where(brand_id: UUID, q: str | None, status: str | None) -> list[Any]:
    where: list[Any] = [Product.brand_id == brand_id]
    text = " ".join((q or "").split())
    if text:
        escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        where.append(
            or_(Product.name.ilike(pattern, escape="\\"), Product.sku.ilike(pattern, escape="\\"))
        )
    if status is not None:
        where.append(Product.status == status)
    return where


@router.get("/products", response_model=list[ProductOut], tags=["catalog"])
async def list_products(
    s: Read,
    maker: Maker,
    q: ProductSearch = None,
    status: ProductStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[ProductOut]:
    """By product code; one page at a time (``limit``, ``offset``), and ``/products/count``
    says how many the same filters cover."""
    stmt = (
        select(Product)
        .where(*_products_where(s.brand_id, q, status))
        .order_by(Product.sku, Product.id)
        .limit(limit)
        .offset(offset)
    )
    async with tenant_session(s.ctx, maker) as session:
        rows = list((await session.scalars(stmt)).all())
    return [_product_out(p) for p in rows]


class ProductCountOut(BaseModel):
    count: int


@router.get("/products/count", response_model=ProductCountOut, tags=["catalog"])
async def count_products(
    s: Read, maker: Maker, q: ProductSearch = None, status: ProductStatus | None = None
) -> ProductCountOut:
    """How many products the same filters as the list cover."""
    stmt = select(func.count()).select_from(Product).where(*_products_where(s.brand_id, q, status))
    async with tenant_session(s.ctx, maker) as session:
        return ProductCountOut(count=(await session.scalar(stmt)) or 0)


@router.post("/products", response_model=ProductOut, status_code=201, tags=["catalog"])
async def create_product(body: ProductIn, s: WriteCatalog, maker: Maker) -> ProductOut:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        row = await crud.create_row(session, s.ctx, Product, s.brand_id, body.model_dump())
    return _product_out(row)


@router.patch("/products/{product_id}", response_model=ProductOut, tags=["catalog"])
async def patch_product(
    product_id: UUID, body: ProductPatch, s: WriteCatalog, maker: Maker
) -> ProductOut:
    async with tenant_session(s.ctx, maker) as session:
        row = await crud.update_row(
            session, s.ctx, Product, s.brand_id, product_id, body.model_dump(exclude_unset=True)
        )
    return _product_out(row)


@router.post("/products/import", response_model=ImportOut, tags=["catalog"])
async def import_products(
    s: WriteCatalog, maker: Maker, csv_text: Annotated[str, Body(media_type="text/csv")]
) -> ImportOut:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        org = await session.get(Organization, s.ctx.org_id)
        parsed = catalog.parse_products_csv(csv_text, org.default_currency if org else "INR")
        if parsed.errors:
            raise ProblemError(
                422, "import_invalid", "file rejected; nothing was imported", parsed.errors
            )
        existing = {
            p.sku: p
            for p in (
                await session.scalars(select(Product).where(Product.brand_id == s.brand_id))
            ).all()
        }
        created = updated = archived = 0
        for row in parsed.rows:
            if row["sku"] in existing:
                found = existing[row["sku"]]
                # An archived product is updated and stays archived; the result says so.
                archived += found.status == "archived"
                await crud.update_row(session, s.ctx, Product, s.brand_id, found.id, row)
                updated += 1
            else:
                await crud.create_row(session, s.ctx, Product, s.brand_id, row)
                created += 1
    return ImportOut(created=created, updated=updated, errors=[], archived_updated=archived)


# --- markets & competitors ---------------------------------------------------------------------


@router.get("/markets", response_model=list[MarketOut], tags=["catalog"])
async def list_markets(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await crud.list_rows(session, Market, s.brand_id, Market.country)


async def _market_clash(
    session: AsyncSession, brand_id: UUID, body: MarketIn, market_id: UUID | None = None
) -> None:
    """409 ``market_exists`` when another market of the brand has the same country and name
    (case and spaces aside), or covers exactly the same places: it would be the same market
    twice. Markets that only overlap (India and Tamil Nadu) are allowed: each is its own
    language and currency."""
    query = select(Market).where(Market.brand_id == brand_id, Market.country == body.country)
    if market_id is not None:
        query = query.where(Market.id != market_id)
    others = await session.scalars(query)
    name = " ".join(body.region.split()).casefold()
    for other in others:
        if " ".join(other.region.split()).casefold() == name:
            raise ProblemError(
                409,
                "market_exists",
                f"there is already a market in {body.country} named {other.region!r}"
                if other.region
                else f"there is already a market in {body.country} with no name: give "
                "this one a name, such as a city or state",
            )
        if (
            body.places
            and other.status != "exited"
            and sorted(p.casefold() for p in other.places)
            == sorted(p.casefold() for p in body.places)
        ):
            raise ProblemError(
                409,
                "market_exists",
                f"the market {other.region or other.country!r} already covers the same "
                "places: change that one instead",
            )


@router.post("/markets", response_model=MarketOut, status_code=201, tags=["catalog"])
async def create_market(body: MarketIn, s: WriteCatalog, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        await _market_clash(session, s.brand_id, body)
        return await crud.create_row(session, s.ctx, Market, s.brand_id, body.model_dump())


@router.put("/markets/{market_id}", response_model=MarketOut, tags=["catalog"])
async def put_market(market_id: UUID, body: MarketIn, s: WriteCatalog, maker: Maker) -> Any:
    """Change a market. Its country, places and currency, and a language versions were
    written in, stay while those versions are there (409 ``market_in_use``): add a new
    market instead."""
    async with tenant_session(s.ctx, maker) as session:
        used = await languages.market_in_use(session, s.brand_id, market_id)
        if used:
            row = await session.get(Market, market_id)
            moved = row is not None and (
                row.country != body.country or sorted(row.places) != sorted(body.places)
            )
            if moved or any(c != body.currency or lang not in body.languages for lang, c in used):
                raise ProblemError(
                    409,
                    "market_in_use",
                    "This market has language versions, so its country, places, currency "
                    "and their languages stay as they are. Add a new market for the change.",
                )
        await _market_clash(session, s.brand_id, body, market_id)
        return await crud.update_row(
            session, s.ctx, Market, s.brand_id, market_id, body.model_dump()
        )


@router.delete("/markets/{market_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["catalog"])
async def delete_market(market_id: UUID, s: WriteCatalog, maker: Maker) -> None:
    """409 ``market_in_use`` when versions are written for it: set it to ``exited``."""
    async with tenant_session(s.ctx, maker) as session:
        if await languages.market_in_use(session, s.brand_id, market_id):
            raise ProblemError(
                409, "market_in_use", "versions are written for this market: mark it exited"
            )
        await crud.delete_row(session, s.ctx, Market, s.brand_id, market_id)


@router.get("/competitors", response_model=list[CompetitorOut], tags=["catalog"])
async def list_competitors(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await crud.list_rows(session, Competitor, s.brand_id, Competitor.name)


def _competitor_fields(body: CompetitorIn) -> dict[str, Any]:
    """The competitor as stored: each website as its domain ("https://www.Rival.com/path" is
    "rival.com"), once. Something that is not a domain is 422 ``invalid_domain``."""
    fields = body.model_dump()
    fields["domains"] = list(dict.fromkeys(normalize_domain(d) for d in body.domains if d.strip()))
    return fields


@router.get("/competitors/{competitor_id}/logo", response_model=CompetitorLogoOut, tags=["catalog"])
async def competitor_logo(competitor_id: UUID, s: Read, maker: Maker) -> Any:
    """Reads the competitor's home page (public pages only, robots.txt obeyed) for the logo it
    declares. The address is kept for a day in this process; nothing is stored."""
    async with tenant_session(s.ctx, maker) as session:
        row = await crud.get_row(session, Competitor, s.brand_id, competitor_id)
        domains = list(row.domains)
    if not domains:
        return CompetitorLogoOut(url=None)
    fetcher = PageFetcher(allow_private=get_settings().research_fetch_allow_private)
    return CompetitorLogoOut(url=await competitor_logos.find(fetcher, domains[0]))


@router.post("/competitors", response_model=CompetitorOut, status_code=201, tags=["catalog"])
async def create_competitor(body: CompetitorIn, s: WriteCatalog, maker: Maker) -> Any:
    fields = _competitor_fields(body)
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        await catalog.ensure_competitor_name_free(session, s.brand_id, body.name)
        return await crud.create_row(session, s.ctx, Competitor, s.brand_id, fields)


@router.put("/competitors/{competitor_id}", response_model=CompetitorOut, tags=["catalog"])
async def put_competitor(
    competitor_id: UUID, body: CompetitorIn, s: WriteCatalog, maker: Maker
) -> Any:
    fields = _competitor_fields(body)
    async with tenant_session(s.ctx, maker) as session:
        await catalog.ensure_competitor_name_free(
            session, s.brand_id, body.name, except_id=competitor_id
        )
        return await crud.update_row(session, s.ctx, Competitor, s.brand_id, competitor_id, fields)


@router.delete("/competitors/{competitor_id}", status_code=204, tags=["catalog"])
async def delete_competitor(competitor_id: UUID, s: WriteCatalog, maker: Maker) -> None:
    async with tenant_session(s.ctx, maker) as session:
        await crud.delete_row(session, s.ctx, Competitor, s.brand_id, competitor_id)


# --- ad accounts the company gives at setup ---------------------------------------------------
# Identifiers only: the live connection is made through the platform's sign-in later.


@router.get("/ad-account-details", response_model=list[AdAccountDetailOut], tags=["catalog"])
async def list_ad_account_details(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await crud.list_rows(
            session, AdAccountDetail, s.brand_id, AdAccountDetail.created_at
        )


@router.post(
    "/ad-account-details", response_model=AdAccountDetailOut, status_code=201, tags=["catalog"]
)
async def create_ad_account_detail(body: AdAccountDetailIn, s: WriteCatalog, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        return await crud.create_row(session, s.ctx, AdAccountDetail, s.brand_id, body.model_dump())


@router.put("/ad-account-details/{detail_id}", response_model=AdAccountDetailOut, tags=["catalog"])
async def put_ad_account_detail(
    detail_id: UUID, body: AdAccountDetailIn, s: WriteCatalog, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await crud.update_row(
            session, s.ctx, AdAccountDetail, s.brand_id, detail_id, body.model_dump()
        )


@router.delete("/ad-account-details/{detail_id}", status_code=204, tags=["catalog"])
async def delete_ad_account_detail(detail_id: UUID, s: WriteCatalog, maker: Maker) -> None:
    async with tenant_session(s.ctx, maker) as session:
        await crud.delete_row(session, s.ctx, AdAccountDetail, s.brand_id, detail_id)


# --- audiences ---------------------------------------------------------------------------------


def _guard(body: AudienceIn) -> None:
    try:
        check_definition(body.definition, name=body.name, description=body.description or "")
    except SensitiveAttributeError as exc:
        raise ProblemError(
            422,
            "sensitive_attribute",
            "audience segments cannot use sensitive personal attributes",
            exc.findings,
        ) from exc


async def _name_free(
    session: AsyncSession, brand_id: UUID, name: str, besides: UUID | None = None
) -> None:
    """Group names are one per brand whatever their case or spaces: "Students" and
    "students " are the same group to a person (the unique index only sees exact names)."""
    query = select(AudienceSegment.id).where(
        AudienceSegment.brand_id == brand_id,
        func.lower(func.trim(AudienceSegment.name)) == name.strip().lower(),
    )
    if besides is not None:
        query = query.where(AudienceSegment.id != besides)
    if await session.scalar(query.limit(1)) is not None:
        raise ProblemError(409, "conflict", "a customer group with this name exists")


@router.get("/audiences", response_model=list[AudienceOut], tags=["audiences"])
async def list_audiences(s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        return await crud.list_rows(session, AudienceSegment, s.brand_id, AudienceSegment.name)


@router.post("/audiences", response_model=AudienceOut, status_code=201, tags=["audiences"])
async def create_audience(body: AudienceIn, s: WriteAudience, maker: Maker) -> Any:
    _guard(body)
    async with tenant_session(s.ctx, maker) as session:
        await _brand_exists(session, s.brand_id)
        await _name_free(session, s.brand_id, body.name)
        return await crud.create_row(
            session,
            s.ctx,
            AudienceSegment,
            s.brand_id,
            {**body.model_dump(), "source": "manual", "status": "confirmed"},
        )


@router.put("/audiences/{audience_id}", response_model=AudienceOut, tags=["audiences"])
async def put_audience(audience_id: UUID, body: AudienceIn, s: WriteAudience, maker: Maker) -> Any:
    _guard(body)
    async with tenant_session(s.ctx, maker) as session:
        await _name_free(session, s.brand_id, body.name, besides=audience_id)
        return await crud.update_row(
            session, s.ctx, AudienceSegment, s.brand_id, audience_id, body.model_dump()
        )


@router.delete("/audiences/{audience_id}", status_code=204, tags=["audiences"])
async def delete_audience(audience_id: UUID, s: WriteAudience, maker: Maker) -> None:
    async with tenant_session(s.ctx, maker) as session:
        await crud.delete_row(session, s.ctx, AudienceSegment, s.brand_id, audience_id)
