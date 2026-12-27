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

A site's Core Web Vitals (6.3.1) are read with ``analytics.read``. Connecting the account
that reads them needs ``integrations.manage``; choosing the pages it tracks and asking for a
lab run need ``data.manage``, as measurement inputs do.

A page's numbers before and after a change (6.3.2) are read with ``analytics.read``.
Linking the site to the Search Console and Analytics accounts that read its pages needs
``data.manage``.

The site's technical audits and their issues (6.3.3) are read with ``brand.read``. They are
made when a read of the site (Research, ``brand.site_read``) finishes; nothing here
changes them.

Asking the SEO strategist for proposals (6.3.4), and accepting or rejecting one, need
``creative.write``, as drafting a change does: an accepted proposal is a site change draft
in the person's name. Reading them needs ``brand.read``.

Drafting a new page from an approved blog post or landing page (6.4.1) needs
``creative.write``, as any draft does; the content's own approval and QA are checked first.
The calendar reads the pages of its entries (6.4.2) with ``brand.read``.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal, cast
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from mos.api.deps import BrandScope, Maker, RecentSignIn, Store, brand_scope
from mos.api.integration_routes import Limiter, Tokens
from mos.connectors.sdk import Website
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.integrations import service as integrations
from mos.measurement import web_vitals as numbers
from mos.measurement.values import MetricValue
from mos.website import audit as site_audits
from mos.website import (
    changes,
    from_content,
    indexing,
    links,
    page_numbers,
    publishing,
    seo,
    sites,
    vitals,
    zones,
)
from mos.website.models import (
    CHANGE_KINDS,
    CHANGE_STATUSES,
    SeoSuggestion,
    Site,
    SiteAuditIssue,
    SiteChange,
    SiteLinkProposal,
    SiteZone,
)

router = APIRouter(prefix="/api/v1/orgs/{org_id}", tags=["website"])
Read = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Manage = Annotated[BrandScope, Depends(brand_scope("integrations.manage"))]
Govern = Annotated[BrandScope, Depends(brand_scope("governance.manage"))]
Write = Annotated[BrandScope, Depends(brand_scope("creative.write"))]
Approve = Annotated[BrandScope, Depends(brand_scope("content.approve"))]
Execute = Annotated[BrandScope, Depends(brand_scope("actions.execute"))]
Numbers = Annotated[BrandScope, Depends(brand_scope("analytics.read"))]
Data = Annotated[BrandScope, Depends(brand_scope("data.manage"))]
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
    adaptation_id: UUID | None = Field(
        default=None, description="A new page drafted from this approved website content."
    )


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
            "adaptation_id": row.adaptation_id,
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


class FromContentIn(BaseModel):
    adaptation_id: UUID = Field(description="An approved blog post or landing page.")
    page_kind: str | None = Field(
        default=None,
        max_length=40,
        description="The CMS's kind of page; a blog post is a post and a landing page a page.",
    )
    slug: str | None = Field(
        default=None, max_length=100, description="Made from the title when not given."
    )


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/from-content",
    response_model=SiteChangeOut,
    status_code=201,
)
async def draft_page_from_content(
    site_id: UUID, body: FromContentIn, s: Write, maker: Maker
) -> Any:
    """Drafts an approved website adaptation whose newest QA passed as a new page
    (backlog 6.4.1): its title, its text as the body and its description as the meta
    description. Then it is reviewed and published as any change. One page per piece of
    content: ``already_on_site`` while another of its changes is open, on its way or
    published."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await from_content.draft(
            session, s.ctx, site, body.adaptation_id, page_kind=body.page_kind, slug=body.slug
        )
        return _change_out(row)


@router.get(
    "/brands/{brand_id}/adaptations/{adaptation_id}/site-changes",
    response_model=list[SiteChangeOut],
)
async def list_content_site_changes(adaptation_id: UUID, s: Read, maker: Maker) -> Any:
    """The site changes drafted from this content, newest first."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await from_content.of_adaptation(session, s.brand_id, [adaptation_id])
        return [_change_out(r) for r in rows]


class ContentPageOut(BaseModel):
    calendar_entry_id: UUID
    adaptation_id: UUID
    site_id: UUID
    change_id: UUID
    status: ChangeStatus
    path: str
    url: str | None = Field(description="The page's public address once verified.")
    verified_at: datetime | None
    created_at: datetime


@router.get("/brands/{brand_id}/content-pages", response_model=list[ContentPageOut])
async def list_content_pages(
    s: Read,
    maker: Maker,
    calendar_entry_id: UUID | None = None,
    calendar_from: date | None = None,
    calendar_to: date | None = None,
) -> Any:
    """The pages drafted from the content of calendar entries (backlog 6.4.2), newest first
    (at most 500; superseded drafts left out): the calendar shows each website placement's
    page and its state. ``calendar_from`` and ``calendar_to`` keep the entries planned
    between those days of the brand's calendar."""
    async with tenant_session(s.ctx, maker) as session:
        rows = await from_content.of_entries(
            session,
            s.brand_id,
            calendar_entry_id=calendar_entry_id,
            calendar_from=calendar_from,
            calendar_to=calendar_to,
        )
        return [
            ContentPageOut.model_validate(
                {
                    "calendar_entry_id": entry_id,
                    "adaptation_id": row.adaptation_id,
                    "site_id": row.site_id,
                    "change_id": row.id,
                    "status": row.status,
                    "path": row.path,
                    "url": row.url,
                    "verified_at": row.verified_at,
                    "created_at": row.created_at,
                }
            )
            for entry_id, row in rows
        ]


@router.get("/brands/{brand_id}/sites/{site_id}/changes/{change_id}", response_model=SiteChangeOut)
async def get_site_change(site_id: UUID, change_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.get(session, s.brand_id, change_id)
        if row.site_id != site.id:
            raise not_found("site change")
        return _change_out(row)


class FollowUpOut(BaseModel):
    id: UUID
    step: Literal["sitemap", "llms_txt", "search_console", "indexnow"] = Field(
        description="sitemap: the CMS's sitemap lists the page; llms_txt: its line in "
        "llms.txt; search_console: the sitemap resubmitted; indexnow: IndexNow told."
    )
    outcome: Literal["done", "failed", "skipped", "held"] = Field(
        description="held: the Action Gateway refused it or wanted an approval, so it was "
        "not sent. A step that is not done never takes the page down."
    )
    detail: str
    integration_account_id: UUID | None
    action_request_id: UUID | None
    created_at: datetime


@router.get(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/follow-ups",
    response_model=list[FollowUpOut],
)
async def list_site_change_follow_ups(site_id: UUID, change_id: UUID, s: Read, maker: Maker) -> Any:
    """What followed a new page's publishing (backlog 6.9.4), oldest first."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.get(session, s.brand_id, change_id)
        if row.site_id != site.id:
            raise not_found("site change")
        found = await indexing.follow_ups(session, [row.id])
        return [FollowUpOut.model_validate(f, from_attributes=True) for f in found.get(row.id, [])]


class LinkSourceOut(BaseModel):
    ref: str
    kind: str
    path: str
    title: str
    version: str = Field(description="The CMS's version of the page when it was proposed.")


class LinkProposalOut(BaseModel):
    number: int = Field(description="The proposal's number among the new page's proposals.")
    status: Literal["proposed", "drafted", "dismissed", "stale"] = Field(
        description="drafted: a person made it a site change draft (change_id). stale: a "
        "newer run of the proposals replaced it."
    )
    source: LinkSourceOut = Field(description="The page that would carry the link.")
    anchor_text: str = Field(description="The words of the source page that become the link.")
    context: str = Field(description="The source page's text around the anchor text.")
    href: str = Field(description="The new page's path on the site.")
    shared_terms: list[str] = Field(
        description="Terms both pages' titles, headings and descriptions use."
    )
    score: int
    change_id: UUID | None
    asked_by: UUID | None = Field(description="None when made as the page went live.")
    decided_by: UUID | None
    decided_at: datetime | None
    note: str | None
    data_realm: str
    created_at: datetime


class LinkDismissIn(BaseModel):
    note: str | None = Field(default=None, max_length=links.MAX_NOTE)


class LinkDraftOut(BaseModel):
    proposal: LinkProposalOut
    change: SiteChangeOut


def _link_out(row: SiteLinkProposal) -> LinkProposalOut:
    return LinkProposalOut(
        number=row.number,
        status=cast("Any", row.status),
        source=LinkSourceOut(
            ref=row.source_ref,
            kind=row.source_kind,
            path=row.source_path,
            title=row.source_title,
            version=row.source_version,
        ),
        anchor_text=row.anchor_text,
        context=row.context,
        href=row.href,
        shared_terms=list(row.shared_terms),
        score=row.score,
        change_id=row.change_id,
        asked_by=row.asked_by,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        note=row.note,
        data_realm=row.data_realm,
        created_at=row.created_at,
    )


@router.get(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/link-proposals",
    response_model=list[LinkProposalOut],
)
async def list_link_proposals(site_id: UUID, change_id: UUID, s: Read, maker: Maker) -> Any:
    """Links proposed to a new page from other pages of its site (backlog 6.10.1), by
    number. They are made when the page is published and verified, and when asked."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.get(session, s.brand_id, change_id)
        if row.site_id != site.id:
            raise not_found("site change")
        return [_link_out(p) for p in await links.listed(session, row)]


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/link-proposals",
    response_model=list[LinkProposalOut],
)
async def propose_links(site_id: UUID, change_id: UUID, s: Write, maker: Maker) -> Any:
    """Reads the site's pages from its CMS and proposes links to the new page again: waiting
    proposals are replaced, drafted and dismissed ones stay. Changes nothing on the site."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        changes.person(s.ctx)
        row = await changes.locked(session, s.brand_id, change_id)
        await links.live_target(session, site, row.id)
        return [_link_out(p) for p in await links.propose(session, s.ctx, site, row)]


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/link-proposals/{index}/draft",
    response_model=LinkDraftOut,
    status_code=201,
)
async def draft_link_proposal(
    site_id: UUID, change_id: UUID, index: int, s: Write, maker: Maker
) -> Any:
    """Makes a proposal a site change draft of its source page in this person's name, with
    the anchor text made a link to the new page; it is then checked, reviewed and published
    like any other change. 409 ``anchor_missing``, ``already_linked``, ``change_open``,
    ``page_changed``, ``already_decided``."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        proposal, change = await links.draft(session, s.ctx, site, change_id, index)
        return LinkDraftOut(proposal=_link_out(proposal), change=_change_out(change))


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/link-proposals/{index}/dismiss",
    response_model=LinkProposalOut,
)
async def dismiss_link_proposal(
    site_id: UUID, change_id: UUID, index: int, body: LinkDismissIn, s: Write, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        proposal = await links.dismiss(session, s.ctx, site, change_id, index, body.note)
        return _link_out(proposal)


@router.post(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/submit",
    response_model=SiteChangeOut,
)
async def submit_site_change(
    site_id: UUID, change_id: UUID, s: Write, maker: Maker, store: Store
) -> Any:
    """Sends a draft for review: its checks run and are kept with it."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _change_out(await changes.submit(session, s.ctx, store, site, change_id))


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


# --- Core Web Vitals (backlog 6.3.1) -----------------------------------------------------------


class VitalsReadingOut(BaseModel):
    """One form factor's field or lab numbers for one address. Field and lab readings are
    separate lists, and no value combines them or the two form factors."""

    form_factor: Literal["phone", "desktop"]
    values: list[MetricValue]
    as_of: date | None = Field(
        description="Field: the last of the 28 days the numbers cover. Lab: the run's day."
    )
    first_date: date | None = Field(description="Field only: the first of the 28 days.")
    analysed_at: datetime | None = Field(description="Lab only: when the run was made.")
    sync_run_id: UUID | None = Field(description="The stored service answer they came from.")


class VitalsAddressOut(BaseModel):
    url: str
    kind: Literal["origin", "page"] = Field(
        description="origin: every page of the site together; page: that page alone."
    )
    field: list[VitalsReadingOut] = Field(
        description="What real Chrome users experienced (Chrome UX Report, p75, 28 days)."
    )
    lab: list[VitalsReadingOut] = Field(
        description="One synthetic load, run on request (PageSpeed Insights)."
    )


class VitalsAccountOut(BaseModel):
    id: UUID
    platform: str
    name: str = Field(description="The service, as people know it.")
    status: str
    data_realm: str
    last_error: str | None
    connected_at: datetime
    last_synced_at: datetime | None
    tracked_urls: list[str]
    max_tracked: int
    lab: bool = Field(description="Lab runs can be asked for.")


class SiteVitalsOut(BaseModel):
    site_id: UUID
    origin: str
    account: VitalsAccountOut | None
    reason: str | None = Field(description="Why there are no numbers, when there are none.")
    addresses: list[VitalsAddressOut] = Field(description="The origin first, then its pages.")


class VitalsConnectIn(BaseModel):
    platform: str = Field(min_length=1, max_length=40)
    idempotency_key: IdemKey | None = None


class TrackIn(BaseModel):
    urls: list[str] = Field(
        max_length=50, description="Pages of the site (full HTTPS addresses or paths)."
    )


class LabRunIn(BaseModel):
    url: str = Field(min_length=1, max_length=300)
    form_factor: Literal["phone", "desktop"]


def _reading_out(r: numbers.Reading) -> VitalsReadingOut:
    return VitalsReadingOut(
        form_factor=r.form_factor,
        values=r.values,
        as_of=r.as_of,
        first_date=r.first_date,
        analysed_at=r.analysed_at,
        sync_run_id=r.sync_run_id,
    )


def _vitals_out(found: vitals.SiteVitals) -> SiteVitalsOut:
    account, profile = found.account, found.profile
    return SiteVitalsOut(
        site_id=found.site.id,
        origin=found.origin,
        account=VitalsAccountOut(
            id=account.id,
            platform=account.platform,
            name=profile.name,
            status=account.status,
            data_realm=account.data_realm,
            last_error=account.last_error,
            connected_at=account.connected_at,
            last_synced_at=found.source.last_synced_at if found.source is not None else None,
            tracked_urls=list(account.tracked_urls or ()),
            max_tracked=profile.max_tracked,
            lab=profile.lab,
        )
        if account is not None and profile is not None
        else None,
        reason=found.reason,
        addresses=[
            VitalsAddressOut(
                url=a.url,
                kind="origin" if a.kind == "origin" else "page",
                field=[_reading_out(r) for r in a.field],
                lab=[_reading_out(r) for r in a.lab],
            )
            for a in found.addresses
        ],
    )


async def _read_vitals(s: BrandScope, maker: Maker, site_id: UUID) -> SiteVitalsOut:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _vitals_out(await vitals.read(session, site, datetime.now(UTC).date()))


@router.get("/brands/{brand_id}/sites/{site_id}/vitals", response_model=SiteVitalsOut)
async def get_site_vitals(site_id: UUID, s: Numbers, maker: Maker) -> Any:
    """The site's Core Web Vitals: field numbers (real Chrome users, 75th percentile over 28
    days) and lab runs (one synthetic load), kept apart, for the origin and tracked pages."""
    return await _read_vitals(s, maker, site_id)


@router.post(
    "/brands/{brand_id}/sites/{site_id}/vitals", response_model=SiteVitalsOut, status_code=201
)
async def connect_site_vitals(
    site_id: UUID,
    body: VitalsConnectIn,
    s: Manage,
    maker: Maker,
    store: Store,
    tokens: Tokens,
    response: Response,
) -> Any:
    """Connects a Core Web Vitals account for the site's domain (``integration.connect``
    through the Action Gateway). Its field numbers are read each day from then on."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        outcome = await vitals.connect(
            session,
            s.ctx,
            store,
            tokens,
            site,
            platform=body.platform,
            idempotency_key=body.idempotency_key,
        )
    # Raised only after the session committed, so the gateway decision is kept.
    if outcome.problem is not None:
        raise outcome.problem
    if not outcome.created:
        response.status_code = 200
    return await _read_vitals(s, maker, site_id)


@router.put("/brands/{brand_id}/sites/{site_id}/vitals/pages", response_model=SiteVitalsOut)
async def track_site_pages(site_id: UUID, body: TrackIn, s: Data, maker: Maker) -> Any:
    """Sets the pages read each day beside the origin: addresses on the site, without a
    query or a fragment, at most the service's limit."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        await vitals.track(session, s.ctx, site, body.urls)
    return await _read_vitals(s, maker, site_id)


@router.post(
    "/brands/{brand_id}/sites/{site_id}/vitals/lab-runs",
    response_model=SiteVitalsOut,
    status_code=201,
)
async def run_site_lab(
    site_id: UUID, body: LabRunIn, s: Data, maker: Maker, store: Store, limiter: Limiter
) -> Any:
    """Runs the lab on one page of the site, as a phone or a desktop loads it, and stores
    the numbers as lab data. Reading a public page changes nothing on the site, so it is not
    an Action Gateway action."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        await vitals.lab_run(
            session,
            s.ctx,
            store,
            site,
            url=body.url,
            form_factor=body.form_factor,
            limiter=limiter,
        )
    return await _read_vitals(s, maker, site_id)


# --- page numbers before and after a change (6.3.2) -------------------------------------------


class PageAccountOut(BaseModel):
    id: UUID
    platform: str
    display_name: str
    channel: str
    status: str
    data_realm: str
    tracked_urls: list[str]
    max_tracked: int = Field(description="Pages it reads at most.")


class SitePageAccountsOut(BaseModel):
    site_id: UUID
    accounts: list[PageAccountOut] = Field(description="The accounts that read the site's pages.")
    choices: list[PageAccountOut] = Field(
        description="The brand's accounts that could: page numbers services in the site's "
        "realm whose rule accepts the site's address."
    )
    max_accounts: int


class PageAccountsIn(BaseModel):
    account_ids: list[UUID] = Field(max_length=10)


class PageWindowOut(BaseModel):
    start: date
    end: date


class PageNumberOut(BaseModel):
    kpi: str
    name: str
    before: MetricValue
    after: MetricValue
    before_days_read: int = Field(description="Days of the window before read so far.")
    after_days_read: int = Field(description="Days of the window after read so far.")


class ChangeAccountNumbersOut(BaseModel):
    account_id: UUID
    platform: str
    display_name: str
    channel: str
    data_realm: str
    page: str | None = Field(description="The page as this account reads it.")
    reason: str | None = Field(description="Why this account has no numbers for the page.")
    values: list[PageNumberOut]


class ChangeNumbersOut(BaseModel):
    change_id: UUID
    url: str | None
    window_days: int
    went_live_on: date | None = Field(description="The day it went live, left out of both.")
    before: PageWindowOut | None
    after: PageWindowOut | None
    statement: str = Field(description="What the comparison does and does not say.")
    reason: str | None = Field(description="Why there is nothing to compare, when there is not.")
    accounts: list[ChangeAccountNumbersOut]


def _page_account_out(row: Any) -> PageAccountOut:
    return PageAccountOut(
        id=row.id,
        platform=row.platform,
        display_name=row.display_name,
        channel=row.channel,
        status=row.status,
        data_realm=row.data_realm,
        tracked_urls=list(row.tracked_urls or ()),
        max_tracked=page_numbers.max_tracked(row),
    )


async def _page_accounts_out(session: Any, site: Site) -> SitePageAccountsOut:
    return SitePageAccountsOut(
        site_id=site.id,
        accounts=[_page_account_out(r) for r in await page_numbers.accounts(session, site)],
        choices=[_page_account_out(r) for r in await page_numbers.choices(session, site)],
        max_accounts=page_numbers.MAX_ACCOUNTS,
    )


@router.get("/brands/{brand_id}/sites/{site_id}/page-accounts", response_model=SitePageAccountsOut)
async def get_page_accounts(site_id: UUID, s: Numbers, maker: Maker) -> Any:
    """The Search Console and Analytics accounts that read the site's pages, and those that
    could."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return await _page_accounts_out(session, site)


@router.put("/brands/{brand_id}/sites/{site_id}/page-accounts", response_model=SitePageAccountsOut)
async def set_page_accounts(site_id: UUID, body: PageAccountsIn, s: Data, maker: Maker) -> Any:
    """Sets the accounts that read the site's pages (at most four). A newly linked account
    starts reading the pages of the changes that went live in the last 90 days, and the
    days before them are asked for. Reading is not an external write: no gateway action."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        await page_numbers.link(session, s.ctx, site, body.account_ids)
        return await _page_accounts_out(session, site)


@router.get(
    "/brands/{brand_id}/sites/{site_id}/changes/{change_id}/numbers",
    response_model=ChangeNumbersOut,
)
async def get_change_numbers(site_id: UUID, change_id: UUID, s: Numbers, maker: Maker) -> Any:
    """The change's page before and after it went live: two windows of 28 days, the day it
    went live left out, from each account that reads the site's pages, side by side. A
    window has a value only once all its days are read. Never presented as a cause."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await changes.get(session, s.brand_id, change_id)
        if row.site_id != site.id:
            raise not_found("site change")
        today = await page_numbers.brand_today(session, site)
        found = await page_numbers.numbers(session, site, row, today)
    return ChangeNumbersOut(
        change_id=row.id,
        url=row.url,
        window_days=found.window_days,
        went_live_on=found.went_live_on,
        before=PageWindowOut(start=found.before[0], end=found.before[1]) if found.before else None,
        after=PageWindowOut(start=found.after[0], end=found.after[1]) if found.after else None,
        statement=found.statement,
        reason=found.reason,
        accounts=[
            ChangeAccountNumbersOut(
                account_id=a.account.id,
                platform=a.account.platform,
                display_name=a.account.display_name,
                channel=a.account.channel,
                data_realm=a.account.data_realm,
                page=a.page,
                reason=a.reason,
                values=[
                    PageNumberOut(
                        kpi=k.key,
                        name=k.name,
                        before=b.value,
                        after=f.value,
                        before_days_read=b.days_read,
                        after_days_read=f.days_read,
                    )
                    for k, b, f in zip(a.kpis, a.before, a.after, strict=True)
                ],
            )
            for a in found.accounts
        ],
    )


# --- technical audits (6.3.3) -----------------------------------------------------------------

IssueStatus = Literal["open", "fixed"]


class SiteAuditOut(BaseModel):
    id: UUID
    site_read_id: UUID = Field(description="The read of the site it audited (Research).")
    read_finished_at: datetime
    pages_audited: int = Field(description="Pages whose HTML was checked.")
    pages_unread: int = Field(
        description="Pages of the read with no HTML to check: refused, failed, answered an "
        "error, or without readable text."
    )
    sitemap_read: bool
    found: int = Field(description="Issues this read showed.")
    opened: int = Field(description="Of those, issues no earlier audit had open.")
    fixed: int = Field(description="Open issues this read no longer showed.")
    truncated: list[str] = Field(
        description="Kinds with more issues than are kept; none of their open issues closed."
    )
    created_at: datetime


class SiteAuditIssueOut(BaseModel):
    id: UUID
    kind: str
    severity: Literal["high", "medium", "low"]
    status: IssueStatus
    url: str = Field(description="The page it is on, as the read fetched it.")
    path: str = Field(description="The page's path on the site, to draft its fix as a change.")
    subject: str | None = Field(
        description="What it points to: a link's target, a redirect's destination, a "
        "canonical address, a page missing from the sitemaps."
    )
    detail: str
    first_audit_id: UUID
    last_audit_id: UUID
    fixed_audit_id: UUID | None
    fixed_at: datetime | None
    created_at: datetime


def _issue_out(row: SiteAuditIssue) -> SiteAuditIssueOut:
    return SiteAuditIssueOut(
        id=row.id,
        kind=row.kind,
        severity=row.severity,
        status=row.status,
        url=row.url,
        path=urlsplit(row.url).path or "/",
        subject=row.subject,
        detail=row.detail,
        first_audit_id=row.first_audit_id,
        last_audit_id=row.last_audit_id,
        fixed_audit_id=row.fixed_audit_id,
        fixed_at=row.fixed_at,
        created_at=row.created_at,
    )


@router.get("/brands/{brand_id}/sites/{site_id}/audits", response_model=list[SiteAuditOut])
async def list_site_audits(site_id: UUID, s: Read, maker: Maker) -> Any:
    """The site's technical audits, newest read first (at most 10). An audit is made when a
    read of the site (Research) finishes."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        rows = await site_audits.audits(session, site.id)
        return [SiteAuditOut.model_validate(r, from_attributes=True) for r in rows]


@router.get(
    "/brands/{brand_id}/sites/{site_id}/audit-issues", response_model=list[SiteAuditIssueOut]
)
async def list_site_audit_issues(
    site_id: UUID,
    s: Read,
    maker: Maker,
    status: Annotated[IssueStatus, Query()] = "open",
) -> Any:
    """The site's audit issues, most severe first (at most 500). An open issue is fixed
    when a later read checks its page again and no longer finds it; fixes are made as site
    changes."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        rows = await site_audits.issues(session, site.id, status)
        return [_issue_out(r) for r in rows]


# --- SEO proposals (6.3.4) ---------------------------------------------------------------


class SeoEvidenceOut(BaseModel):
    ref: str
    kind: Literal["audit_issue", "search", "query", "vitals"]
    text: str


class SeoPageFieldOut(BaseModel):
    name: str
    value: str = Field(description="As the CMS returned it when the proposals were asked for.")
    limit: int = Field(description="The longest value the agent may propose.")


class SeoPageOut(BaseModel):
    ref: str
    path: str
    kind: str
    fields: list[SeoPageFieldOut]
    evidence: list[SeoEvidenceOut]


class SeoProposedFieldOut(BaseModel):
    name: str
    value: str
    before: str


class SeoProposalOut(BaseModel):
    page_ref: str
    path: str | None
    fields: list[SeoProposedFieldOut]
    evidence: list[str] = Field(description="Refs of the evidence it answers.")
    rationale: str
    confidence: Literal["low", "medium", "high"]
    issues: list[str] = Field(description="Why it cannot be accepted, if anything.")
    warnings: list[str] = Field(description="What its checks flagged, for the person deciding.")
    status: Literal["pending", "accepted", "rejected"]
    change_id: UUID | None = None
    decided_by: UUID | None = None
    decided_at: datetime | None = None
    note: str | None = None


class SeoSuggestionOut(BaseModel):
    id: UUID
    site_id: UUID
    status: Literal["requested", "analysing", "answered", "failed"]
    requested_by: UUID
    pages: list[SeoPageOut]
    site_evidence: list[SeoEvidenceOut]
    agent_execution_id: UUID | None
    gaps: list[str]
    confidence: Literal["low", "medium", "high"] | None
    proposals: list[SeoProposalOut]
    reason: str | None
    data_realm: str
    created_at: datetime
    finished_at: datetime | None


class SeoAskIn(BaseModel):
    page_refs: list[str] | None = Field(
        default=None,
        max_length=10,
        description="The pages to look at; otherwise the pages the evidence is about.",
    )


class SeoRejectIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class SeoAcceptOut(BaseModel):
    suggestion: SeoSuggestionOut
    change: SiteChangeOut


def _seo_out(row: SeoSuggestion) -> SeoSuggestionOut:
    request = row.request
    return SeoSuggestionOut(
        id=row.id,
        site_id=row.site_id,
        status=row.status,
        requested_by=row.requested_by,
        pages=[SeoPageOut.model_validate(p) for p in request["pages"]],
        site_evidence=[SeoEvidenceOut.model_validate(e) for e in request["site_evidence"]],
        agent_execution_id=row.agent_execution_id,
        gaps=list(row.gaps),
        confidence=row.confidence,
        proposals=[SeoProposalOut.model_validate(p) for p in row.proposals],
        reason=row.reason,
        data_realm=row.data_realm,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


@router.post(
    "/brands/{brand_id}/sites/{site_id}/seo-suggestions",
    response_model=SeoSuggestionOut,
    status_code=202,
)
async def ask_seo_suggestions(site_id: UUID, body: SeoAskIn, s: Write, maker: Maker) -> Any:
    """Asks the SEO strategist for new titles and descriptions. The pages' fields are read
    from the CMS now and kept with what the audit, Search Console and Core Web Vitals say
    about them; the agent answers later. 422 ``no_evidence`` when nothing is known yet."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await seo.ask(
            session, s.ctx, site, page_refs=body.page_refs, today=datetime.now(UTC).date()
        )
        return _seo_out(row)


@router.get(
    "/brands/{brand_id}/sites/{site_id}/seo-suggestions", response_model=list[SeoSuggestionOut]
)
async def list_seo_suggestions(site_id: UUID, s: Read, maker: Maker) -> Any:
    """Newest first (at most 20)."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return [_seo_out(r) for r in await seo.listed(session, site)]


@router.get(
    "/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}",
    response_model=SeoSuggestionOut,
)
async def get_seo_suggestion(site_id: UUID, suggestion_id: UUID, s: Read, maker: Maker) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        return _seo_out(await seo.get(session, site, suggestion_id))


@router.post(
    "/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}/proposals/{index}/accept",
    response_model=SeoAcceptOut,
)
async def accept_seo_proposal(
    site_id: UUID, suggestion_id: UUID, index: int, s: Write, maker: Maker
) -> Any:
    """Drafts the proposal as a site change in the person's name, to check, review and
    publish like any other. 409 ``page_changed`` when the page reads differently now."""
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row, change = await seo.accept(
            session, s.ctx, site, suggestion_id, index, datetime.now(UTC)
        )
        return SeoAcceptOut(suggestion=_seo_out(row), change=_change_out(change))


@router.post(
    "/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}/proposals/{index}/reject",
    response_model=SeoSuggestionOut,
)
async def reject_seo_proposal(
    site_id: UUID, suggestion_id: UUID, index: int, body: SeoRejectIn, s: Write, maker: Maker
) -> Any:
    async with tenant_session(s.ctx, maker) as session:
        site = await sites.get(session, s.brand_id, site_id)
        row = await seo.reject(
            session, s.ctx, site, suggestion_id, index, body.note, datetime.now(UTC)
        )
        return _seo_out(row)
