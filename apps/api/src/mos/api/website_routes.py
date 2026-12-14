"""The brand's websites, their protected zones (backlog 6.1.1) and changes to their pages
(6.1.2, 6.1.3).

Reading needs ``brand.read``. Adding or archiving a site needs ``integrations.manage`` (it
ties a CMS account to the brand's site). Adding or removing a protected zone needs
``governance.manage`` and a recent second factor, as a policy change does; the default
zones and the CMS's own cannot be removed. Listing a site's pages reads them from its CMS,
which changes nothing there, so it is not an Action Gateway action.

Drafting a site change and sending it for review need ``creative.write``; deciding it needs
``content.approve`` (and not being its writer). Asking to publish an approved change, or to
roll back a published one, needs ``actions.execute``: the SiteChange workflow sends it
through the Action Gateway as that person (6.1.4).
"""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, brand_scope
from mos.connectors.sdk import Website
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.integrations import service as integrations
from mos.website import changes, publishing, sites, zones
from mos.website.models import CHANGE_KINDS, CHANGE_STATUSES, Site, SiteChange, SiteZone

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["website"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("integrations.manage"))]
Govern = Annotated[BrandScope, Depends(brand_scope("governance.manage"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Approve = Annotated[BrandScope, Depends(brand_scope("content.approve"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
IdemKey = Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9._:-]+$")]
ZoneKind = Literal["path", "resource"]
ChangeKind = Literal[CHANGE_KINDS]  # type: ignore[valid-type]
ChangeStatus = Literal[CHANGE_STATUSES]  # type: ignore[valid-type]


class ZoneOut(BaseModel):
    id: UUID | None = Field(description="Set for zones the brand added; they can be removed.")
    kind: ZoneKind
    pattern: str = Field(description="A path pattern (path) or a kind of resource (resource).")
    reason: str
    source: Literal["default", "platform", "brand"]
    created_at: datetime | None


class CmsOut(BaseModel):
    """What the site's CMS lets the product change."""

    name: str
    kinds: list[str] = Field(description="Kinds of page the product may write.")
    paths: dict[str, str] = Field(description="The address a new page of each kind gets.")
    staging: str
    revisions: bool
    verified_by: str
    fields: list[str] = Field(description="The page fields the product may set.")


class SiteOut(BaseModel):
    id: UUID
    name: str
    base_url: str
    domain: str
    mode: Literal["cms", "assisted"] = Field(
        description="cms: changed through the connected CMS account. assisted: a person "
        "makes changes."
    )
    integration_account_id: UUID | None
    platform: str | None
    domain_verified_at: datetime | None = Field(
        description="When the CMS reported this address; null for an assisted site."
    )
    status: Literal["active", "archived"]
    data_realm: str
    cms: CmsOut | None
    zones: list[ZoneOut] = Field(description="Defaults first, then the CMS's, then the brand's.")
    created_at: datetime
    archived_at: datetime | None


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=sites.MAX_NAME)
    integration_account_id: UUID | None = Field(
        default=None, description="A connected CMS account; its site's address is read from it."
    )
    base_url: str | None = Field(
        default=None,
        max_length=300,
        description="For a site without a CMS account (assisted): its HTTPS address.",
    )


class ZoneIn(BaseModel):
    kind: ZoneKind
    pattern: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=zones.MAX_REASON)


class ProtectionOut(BaseModel):
    path: str
    kind: str
    protected: bool
    zone: ZoneOut | None


class PageOut(BaseModel):
    ref: str
    kind: str
    path: str
    status: Literal["live", "draft"]
    version: str
    title: str
    url: str | None
    protected: bool
    zone: ZoneOut | None


class PageDetailOut(PageOut):
    fields: dict[str, str] = Field(description="The page's text as the CMS returns it now.")


def _page_out(found: sites.Page) -> dict[str, Any]:
    return {
        "ref": found.read.ref,
        "kind": found.read.kind,
        "path": found.read.path,
        "status": found.read.status,
        "version": found.read.version,
        "title": found.read.fields.get("title", ""),
        "url": found.read.url,
        "protected": found.protected_by is not None,
        "zone": _zone(found.protected_by) if found.protected_by is not None else None,
    }


def _cms(website: Website | None) -> CmsOut | None:
    if website is None:
        return None
    return CmsOut(
        name=website.name,
        kinds=list(website.kinds),
        paths=dict(website.paths),
        staging=website.staging,
        revisions=website.revisions,
        verified_by=website.verified_by,
        fields=list(website.fields),
    )


def _zone(zone: zones.Zone, row: SiteZone | None = None) -> ZoneOut:
    return ZoneOut(
        id=row.id if row is not None else None,
        kind=zone.kind,
        pattern=zone.pattern,
        reason=zone.reason,
        source=zone.source,
        created_at=row.created_at if row is not None else None,
    )


def _zones_out(site: Site, added: list[SiteZone]) -> list[ZoneOut]:
    every = sites.all_zones(site, added)
    rows = {(z.kind, z.pattern): z for z in added}
    return [_zone(z, rows.get((z.kind, z.pattern)) if z.source == "brand" else None) for z in every]


def _site_out(site: Site, added: list[SiteZone]) -> SiteOut:
    website = integrations.connector_for(site.platform).profile.website if site.platform else None
    return SiteOut(
        id=site.id,
        name=site.name,
        base_url=site.base_url,
        domain=site.domain,
        mode="cms" if site.mode == "cms" else "assisted",
        integration_account_id=site.integration_account_id,
        platform=site.platform,
        domain_verified_at=site.domain_verified_at,
        status="active" if site.status == "active" else "archived",
        data_realm=site.data_realm,
        cms=_cms(website),
        zones=_zones_out(site, added),
        created_at=site.created_at,
        archived_at=site.archived_at,
    )


@router.get("/brands/{brand_id}/sites", response_model=list[SiteOut])
async def list_sites(s: Read, maker: Maker) -> Any:
    """Active sites first."""
    async with tenant_session(s.ctx, maker) as session:
        return [
            _site_out(site, await sites.brand_zones(session, site))
            for site in await sites.listed(session, s.brand_id)
        ]


@router.post("/brands/{brand_id}/sites", response_model=SiteOut, status_code=201)
async def add_site(body: SiteIn, s: Manage, maker: Maker) -> Any:
    """With a CMS account, the site's address is the one the CMS reports (verified);
    without one, the address given (assisted, unverified). HTTPS only."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.add(
            session,
            s.ctx,
            s.brand_id,
            sites.SiteIn(body.name, body.integration_account_id, body.base_url),
        )
        return _site_out(site, [])


@router.get("/brands/{brand_id}/sites/{site_id}", response_model=SiteOut)
async def get_site(site_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _site_out(site, await sites.brand_zones(session, site))


@router.post("/brands/{brand_id}/sites/{site_id}/archive", response_model=SiteOut)
async def archive_site(site_id: UUID, s: Manage, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.archive(session, s.ctx, await sites.get(session, s.brand_id, site_id))
        return _site_out(site, await sites.brand_zones(session, site))


@router.post("/brands/{brand_id}/sites/{site_id}/zones", response_model=ZoneOut, status_code=201)
async def add_zone(
    site_id: UUID, body: ZoneIn, s: Govern, maker: Maker, sign_in: RecentSignIn
) -> Any:
    """Protects more of the site. Needs a recent second factor (checked once the zone is
    otherwise valid; refusing rolls it back)."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await sites.add_zone(session, s.ctx, site, body.kind, body.pattern, body.reason)
        sign_in.require("website.zone_add")
        return _zone(zones.Zone(body.kind, row.pattern, row.reason, "brand"), row)


@router.delete("/brands/{brand_id}/sites/{site_id}/zones/{zone_id}", status_code=204)
async def remove_zone(
    site_id: UUID, zone_id: UUID, s: Govern, maker: Maker, sign_in: RecentSignIn
) -> Response:
    """Removes a zone the brand added; default and CMS zones cannot be removed. Needs a
    recent second factor."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        await sites.remove_zone(session, s.ctx, site, zone_id)
        sign_in.require("website.zone_remove")
    return Response(status_code=204)


@router.get("/brands/{brand_id}/sites/{site_id}/protection", response_model=ProtectionOut)
async def check_protection(
    site_id: UUID,
    s: Read,
    maker: Maker,
    path: Annotated[str, Query(min_length=1, max_length=2000)],
    kind: Annotated[str, Query(min_length=1, max_length=40)] = "page",
) -> Any:
    """Whether the product may change a page of this kind at this path, and if not, the
    zone that protects it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        zone = await sites.check(session, site, kind, path)
        return ProtectionOut(
            path=zones.normalized(path),
            kind=kind.strip().lower(),
            protected=zone is not None,
            zone=_zone(zone) if zone is not None else None,
        )


@router.get("/brands/{brand_id}/sites/{site_id}/pages", response_model=list[PageOut])
async def list_pages(site_id: UUID, s: Read, maker: Maker) -> Any:
    """The site's pages as its CMS lists them now, each marked if a zone protects it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        found = await sites.pages(session, s.ctx, site)
        return [PageOut.model_validate(_page_out(p)) for p in found]


@router.get("/brands/{brand_id}/sites/{site_id}/pages/{ref}", response_model=PageDetailOut)
async def get_page(site_id: UUID, ref: str, s: Read, maker: Maker) -> Any:
    """One page as its CMS returns it now, with its fields, for drafting a change; marked if
    a zone protects it. 404 ``page_not_found``."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        found = await sites.page(session, s.ctx, site, ref)
        return PageDetailOut.model_validate({**_page_out(found), "fields": dict(found.read.fields)})


class FindingOut(BaseModel):
    field: str
    rule: str
    excerpt: str | None


class CheckOut(BaseModel):
    check: str
    version: int
    severity: Literal["error", "warning"]
    outcome: Literal["passed", "failed", "warned"]
    findings: list[FindingOut]


class ChecksOut(BaseModel):
    stage: str
    outcome: Literal["passed", "failed"]
    checks: list[CheckOut]
    registry: list[str]
    at: datetime


class BeforeOut(BaseModel):
    """The page as the CMS returned it when the change was drafted."""

    fields: dict[str, str]
    version: str
    url: str | None
    read_at: datetime


class SiteChangeOut(BaseModel):
    id: UUID
    site_id: UUID
    kind: ChangeKind
    page_kind: str
    page_ref: str | None
    path: str
    slug: str | None
    fields: dict[str, str] = Field(description="The page's text after the change.")
    claim_ids: list[UUID]
    before: BeforeOut | None
    before_version: str | None
    status: ChangeStatus
    qa: ChecksOut | None
    created_by: UUID
    created_at: datetime
    submitted_at: datetime | None
    decided_by: UUID | None
    decided_at: datetime | None
    decision_note: str | None
    superseded_by_id: UUID | None
    superseded_at: datetime | None
    data_realm: str
    rollback_of_id: UUID | None = Field(description="A rollback: the change it rolls back.")
    requested_by: UUID | None = Field(description="Who asked to publish it.")
    requested_at: datetime | None
    attempts: int
    action_request_id: UUID | None = Field(description="The newest attempt's gateway request.")
    published_ref: str | None = Field(description="The CMS's id of the page it made or changed.")
    published_version: str | None
    url: str | None = Field(description="The page's public address once verified.")
    verified_at: datetime | None
    reason: str | None = Field(description="Why it failed, or what is not known yet.")


class PublishIn(BaseModel):
    idempotency_key: IdemKey


class SiteChangeIn(BaseModel):
    fields: dict[str, str] = Field(
        description="title, body (HTML from the allowlist), excerpt, meta_title, "
        "meta_description, canonical. An update keeps the page's other fields."
    )
    page_ref: str | None = Field(
        default=None, max_length=200, description="An update: the CMS's id of the page."
    )
    page_kind: str | None = Field(default=None, max_length=40, description="A new page.")
    slug: str | None = Field(default=None, max_length=100, description="A new page.")
    claim_ids: list[UUID] = Field(default_factory=list, max_length=20)


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


def _change_out(row: SiteChange) -> SiteChangeOut:
    return SiteChangeOut.model_validate(
        {
            "id": row.id,
            "site_id": row.site_id,
            "kind": row.kind,
            "page_kind": row.page_kind,
            "page_ref": row.page_ref,
            "path": row.path,
            "slug": row.slug,
            "fields": row.fields,
            "claim_ids": list(row.claim_ids),
            "before": row.before,
            "before_version": row.before_version,
            "status": row.status,
            "qa": row.qa,
            "created_by": row.created_by,
            "created_at": row.created_at,
            "submitted_at": row.submitted_at,
            "decided_by": row.decided_by,
            "decided_at": row.decided_at,
            "decision_note": row.decision_note,
            "superseded_by_id": row.superseded_by_id,
            "superseded_at": row.superseded_at,
            "data_realm": row.data_realm,
            "rollback_of_id": row.rollback_of_id,
            "requested_by": row.requested_by,
            "requested_at": row.requested_at,
            "attempts": row.attempts,
            "action_request_id": row.action_request_id,
            "published_ref": row.published_ref,
            "published_version": row.published_version,
            "url": row.url,
            "verified_at": row.verified_at,
            "reason": row.reason,
        }
    )


@router.get("/brands/{brand_id}/sites/{site_id}/changes", response_model=list[SiteChangeOut])
async def list_site_changes(
    site_id: UUID,
    s: Read,
    maker: Maker,
    status: Annotated[ChangeStatus | None, Query()] = None,
) -> Any:
    """Newest first."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return [_change_out(r) for r in await changes.listed(session, site, status=status)]


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes", response_model=SiteChangeOut, status_code=201
)
async def draft_site_change(site_id: UUID, body: SiteChangeIn, s: Write, maker: Maker) -> Any:
    """Drafts a change of one page: an update (``page_ref``; the page is read from the CMS
    and kept as it was) or a new page (``page_kind`` and ``slug``). Refused with
    ``protected_zone`` when a zone covers the page. It supersedes the page's open change."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.draft(
            session,
            s.ctx,
            site,
            changes.ChangeIn(
                fields=body.fields,
                page_ref=body.page_ref,
                page_kind=body.page_kind,
                slug=body.slug,
                claim_ids=tuple(body.claim_ids),
            ),
        )
        return _change_out(row)


@router.get("/brands/{brand_id}/sites/{site_id}/changes/{change_id}", response_model=SiteChangeOut)
async def get_site_change(site_id: UUID, change_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.get(session, s.brand_id, change_id)
        if row.site_id != site.id:
            raise not_found("site change")
        return _change_out(row)


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/submit",
    response_model=SiteChangeOut,
)
async def submit_site_change(site_id: UUID, change_id: UUID, s: Write, maker: Maker) -> Any:
    """Sends a draft for review: its checks run and are kept with it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _change_out(await changes.submit(session, s.ctx, site, change_id))


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/decision",
    response_model=SiteChangeOut,
)
async def decide_site_change(
    site_id: UUID, change_id: UUID, body: DecisionIn, s: Approve, maker: Maker
) -> Any:
    """Approves (its newest checks passed) or rejects (with a note) a change in review; its
    writer cannot decide it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.decide(session, s.ctx, site, change_id, body.decision, body.note)
        return _change_out(row)


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/publish",
    response_model=SiteChangeOut,
    status_code=202,
)
async def publish_site_change(
    site_id: UUID, change_id: UUID, body: PublishIn, s: Execute, maker: Maker, response: Response
) -> Any:
    """Queues an approved change. The SiteChange workflow sends it as
    ``website.content_update`` or ``website.publish_new_page`` through the Action Gateway, as
    this person; ``published`` once the CMS's read and the public address show it. A change
    the CMS took that does not verify is ``failed`` and rolled back at once. The same key
    returns the change again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        done = await publishing.request_publish(
            session, s.ctx, site, change_id, body.idempotency_key
        )
        out = _change_out(done.change)
    if not done.created:
        response.status_code = 200
    return out


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/rollback",
    response_model=SiteChangeOut,
    status_code=202,
)
async def roll_back_site_change(
    site_id: UUID, change_id: UUID, body: PublishIn, s: Execute, maker: Maker, response: Response
) -> Any:
    """Queues the rollback of a published change, while the page still reads as the change
    left it (otherwise ``page_changed``): a change of kind ``rollback`` that writes back the
    page as it was, or takes a new page off the site, through the gateway. Returns the
    rollback; the same key returns it again (200)."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        done = await publishing.request_rollback(
            session, s.ctx, site, change_id, body.idempotency_key
        )
        out = _change_out(done.change)
    if not done.created:
        response.status_code = 200
    return out
