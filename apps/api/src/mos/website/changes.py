"""Site changes (backlog 6.1.2, 6.1.3): versioned drafts of one page, checked, and decided
by a person other than the writer. Publishing them, with verification and rollback, is
``mos.website.publishing`` (6.1.4).

An update reads the page from the CMS when it is drafted and keeps it as it was (its fields,
the CMS's version marker and a hash): publishing later sends that marker so the CMS refuses
the change if someone edited the page since, and rollback writes the kept page back. A new
page gets the address its CMS gives pages of its kind. Either is refused with
``protected_zone`` when a zone covers the page (``mos.website.zones``), before anything
reaches the Action Gateway.

A change's text never changes: a newer draft for the same page supersedes the open one
(draft, in review or approved). Sending a draft for review runs its checks
(``mos.website.checks``); a person with ``content.approve`` who did not write it approves
it, which needs its newest checks passed, or rejects it with a note.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.brand.service import brand_rules
from mos.connectors.sdk import Account, Connector, PageRead, SiteConnector, Website
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.storage import ObjectStore
from mos.creative import claims
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.website import checks, sites, trend_pages, zones
from mos.website.models import CHANGE_OPEN, MAX_CHANGE_CLAIMS, Site, SiteChange

FIELDS: Final = ("title", "body", "excerpt", "meta_title", "meta_description", "canonical")
LIMITS: Final = {
    "title": 300,
    "body": 200_000,
    "excerpt": 2_000,
    "meta_title": 300,
    "meta_description": 1_000,
    "canonical": 2_000,
}
_SLUG: Final = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_SLUG: Final = 100
Decision = Literal["approved", "rejected"]


@dataclass(frozen=True)
class ChangeIn:
    fields: dict[str, str]
    # An update names the CMS's page; a new page its kind and slug.
    page_ref: str | None = None
    page_kind: str | None = None
    slug: str | None = None
    claim_ids: tuple[UUID, ...] = ()
    # A new page from approved content: set only by ``mos.website.from_content``.
    adaptation_id: UUID | None = None


def person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person drafts and decides site changes")
    return ctx.user_id


def fields_hash(fields: dict[str, str]) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _clean(raw: dict[str, str]) -> dict[str, str]:
    unknown = set(raw) - set(FIELDS)
    if unknown:
        raise ProblemError(
            422, "validation_failed", f"a change sets {', '.join(FIELDS)}, not {sorted(unknown)}"
        )
    out: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(value, str):
            raise ProblemError(422, "validation_failed", f"{key} is text")
        text = value if key == "body" else value.strip()
        if len(text) > LIMITS[key]:
            raise ProblemError(422, "validation_failed", f"{key} takes {LIMITS[key]} characters")
        out[key] = text
    return out


async def cms(session: AsyncSession, site: Site) -> tuple[IntegrationAccount, Website]:
    if site.status != "active":
        raise ProblemError(409, "site_archived", "the site is archived")
    if site.mode != "cms" or site.integration_account_id is None:
        raise ProblemError(
            409, "assisted_site", "the site has no CMS account; a person changes its pages"
        )
    account = await session.get(IntegrationAccount, site.integration_account_id)
    if account is None:
        raise not_found("integration account")
    website = integrations.connector_for(account.platform).profile.website
    if website is None:
        raise ProblemError(409, "not_a_cms", "the site's account cannot change pages")
    return account, website


async def read_page(
    session: AsyncSession, ctx: OrgContext, account: IntegrationAccount, ref: str
) -> PageRead:
    async def reading(connector: Connector, acct: Account) -> PageRead | None:
        return await cast("SiteConnector", connector).read_page(acct, ref)

    page = await integrations.read(session, ctx, account, reading)
    if page is None:
        raise ProblemError(404, "page_not_found", "the CMS has no such page on this site")
    return page


async def page_at(
    session: AsyncSession, ctx: OrgContext, account: IntegrationAccount, path: str
) -> PageRead | None:
    async def listing(connector: Connector, acct: Account) -> tuple[PageRead, ...]:
        return await cast("SiteConnector", connector).pages(acct)

    pages = await integrations.read(session, ctx, account, listing)
    return next((p for p in pages if p.path == path), None)


def _settable(website: Website, fields: dict[str, str]) -> None:
    other = sorted(set(fields) - set(website.fields))
    if other:
        raise ProblemError(
            422,
            "field_not_writable",
            f"{website.name or 'The CMS'} does not take {', '.join(other)} from the product",
        )


def _writable(website: Website, kind: str) -> None:
    if kind not in website.kinds:
        raise ProblemError(
            422,
            "kind_not_writable",
            f"{website.name or 'The CMS'} pages of kind {kind!r} are not changed by the product",
        )


async def _supersede_open(
    session: AsyncSession, ctx: OrgContext, site: Site, path: str, newer: UUID
) -> list[SiteChange]:
    """Marks the page's open change superseded by ``newer`` (not inserted yet: the foreign
    key is checked at commit), so the newer draft can take its place."""
    rows = list(
        await session.scalars(
            select(SiteChange)
            .where(
                SiteChange.site_id == site.id,
                SiteChange.path == path,
                SiteChange.status.in_(CHANGE_OPEN),
            )
            .with_for_update()
        )
    )
    now = datetime.now(UTC)
    for row in rows:
        row.status = "superseded"
        row.superseded_by_id = newer
        row.superseded_at = now
    if rows:
        await session.flush()
        for row in rows:
            await audit.record(
                session,
                ctx,
                "website.change_superseded",
                "site_change",
                row.id,
                {"superseded_by": str(newer)},
            )
    return rows


async def draft(session: AsyncSession, ctx: OrgContext, site: Site, body: ChangeIn) -> SiteChange:
    user = person(ctx)
    account, website = await cms(session, site)
    every = await sites.zones_of(session, site)
    proposed = _clean(body.fields)
    _settable(website, proposed)
    if len(body.claim_ids) > MAX_CHANGE_CLAIMS:
        raise ProblemError(422, "validation_failed", f"name at most {MAX_CHANGE_CLAIMS} claims")
    before: dict[str, Any] | None = None
    if body.page_ref is not None:
        page = await read_page(session, ctx, account, body.page_ref)
        path = zones.refuse_if_protected(every, page.kind, page.path)
        _writable(website, page.kind)
        # A blank field keeps the page's value. It used to drop the field, so a draft that
        # only "cleared" a title read as a change, and replaced the person's open draft.
        given = {k: v for k, v in proposed.items() if v}
        fields = {k: v for k, v in {**page.fields, **given}.items() if v}
        if fields == {k: v for k, v in page.fields.items() if v}:
            raise ProblemError(422, "nothing_changed", "the draft reads as the page does now")
        kind, page_kind, slug, page_ref = "update", page.kind, None, page.ref
        before = {
            "fields": dict(page.fields),
            "version": page.version,
            "url": page.url,
            "read_at": datetime.now(UTC).isoformat(),
        }
    else:
        page_kind = (body.page_kind or "").strip().lower()
        slug = (body.slug or "").strip()
        if not page_kind or not slug:
            raise ProblemError(
                422, "validation_failed", "name the page to change, or a new page's kind and slug"
            )
        if len(slug) > MAX_SLUG or not _SLUG.match(slug):
            raise ProblemError(
                422, "validation_failed", "a slug is lower-case letters and digits joined by -"
            )
        template = website.paths.get(page_kind, "/{slug}")
        path = zones.refuse_if_protected(every, page_kind, template.format(slug=slug))
        _writable(website, page_kind)
        fields = {k: v for k, v in proposed.items() if v}
        if not fields.get("title"):
            raise ProblemError(422, "validation_failed", "a new page needs a title")
        if await page_at(session, ctx, account, path) is not None:
            raise ProblemError(
                409, "page_exists", f"the site already has a page at {path}; change that page"
            )
        kind, page_ref = "new", None
    row = SiteChange(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=site.brand_id,
        site_id=site.id,
        kind=kind,
        page_kind=page_kind,
        page_ref=page_ref,
        path=path,
        slug=slug,
        fields=fields,
        claim_ids=list(dict.fromkeys(body.claim_ids)),
        adaptation_id=body.adaptation_id if kind == "new" else None,
        before=before,
        before_version=before["version"] if before else None,
        before_hash=fields_hash(before["fields"]) if before else None,
        status="draft",
        created_by=user,
        data_realm=site.data_realm,
    )
    superseded = await _supersede_open(session, ctx, site, path, row.id)
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "change_in_progress", "another change to this page was drafted at the same time"
        ) from None
    await audit.record(
        session,
        ctx,
        "website.change_drafted",
        "site_change",
        row.id,
        {
            "site_id": str(site.id),
            "kind": kind,
            "path": path,
            "superseded": [str(s.id) for s in superseded],
            **({"adaptation_id": str(row.adaptation_id)} if row.adaptation_id else {}),
        },
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, change_id: UUID) -> SiteChange:
    row = await session.get(SiteChange, change_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("site change")
    return row


async def listed(
    session: AsyncSession, site: Site, *, status: str | None = None
) -> list[SiteChange]:
    """Newest first."""
    query = select(SiteChange).where(SiteChange.site_id == site.id)
    if status is not None:
        query = query.where(SiteChange.status == status)
    rows = await session.scalars(query.order_by(SiteChange.created_at.desc(), SiteChange.id))
    return list(rows)


async def material(
    session: AsyncSession, store: ObjectStore, site: Site, row: SiteChange
) -> checks.Material:
    _, banned = await brand_rules(session, site.brand_id)
    named = list(row.claim_ids)
    today = await claims.today(session, site.brand_id)
    found = await claims.by_id(session, set(named))
    unusable = await claims.unusable(session, site.brand_id, named, planned_day=today, today=today)
    return checks.Material(
        fields=row.fields,
        domain=site.domain,
        banned_terms=banned,
        claim_ids=named,
        claim_texts={c.id: c.claim_text for c in found.values() if c.brand_id == site.brand_id},
        unusable={u.claim_id: u.reason for u in unusable},
        trend=await trend_pages.facts(session, store, site, row),
    )


async def check(
    session: AsyncSession,
    ctx: OrgContext,
    store: ObjectStore,
    site: Site,
    row: SiteChange,
    stage: str = "draft",
) -> dict[str, Any]:
    """Runs the checks on the change as it is and keeps the result on it."""
    result = checks.run(await material(session, store, site, row), stage)
    row.qa = result
    await session.flush()
    failed = [c["check"] for c in result["checks"] if c["outcome"] == "failed"]
    await audit.record(
        session,
        ctx,
        f"website.change_checks_{result['outcome']}",
        "site_change",
        row.id,
        {"stage": stage, "failed_checks": failed, "registry": result["registry"]},
    )
    return result


async def locked(session: AsyncSession, brand_id: UUID, change_id: UUID) -> SiteChange:
    row = await session.scalar(
        select(SiteChange)
        .where(SiteChange.id == change_id, SiteChange.brand_id == brand_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("site change")
    return row


async def submit(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, site: Site, change_id: UUID
) -> SiteChange:
    """Sends a draft for review: its checks run and are kept, failed or not, so the reviewer
    sees them; a failed one cannot be approved."""
    person(ctx)
    row = await locked(session, site.brand_id, change_id)
    if row.status != "draft":
        raise ProblemError(409, "not_a_draft", f"the change is {row.status}")
    # The zones may have grown since it was drafted.
    zones.refuse_if_protected(await sites.zones_of(session, site), row.page_kind, row.path)
    await check(session, ctx, store, site, row)
    row.status = "in_review"
    row.submitted_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.change_submitted",
        "site_change",
        row.id,
        {"qa": row.qa["outcome"] if row.qa else None},
    )
    return row


async def decide(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    change_id: UUID,
    decision: Decision,
    note: str | None = None,
) -> SiteChange:
    """A person other than its writer approves (newest checks passed) or rejects it."""
    user = person(ctx)
    row = await locked(session, site.brand_id, change_id)
    if row.status != "in_review":
        raise ProblemError(409, "not_in_review", f"the change is {row.status}")
    if row.created_by == user:
        raise ProblemError(
            403, "creator_cannot_review", "someone other than its writer decides a change"
        )
    text = (note or "").strip() or None
    if decision == "approved":
        zones.refuse_if_protected(await sites.zones_of(session, site), row.page_kind, row.path)
        if row.qa is None or row.qa.get("outcome") != "passed":
            raise ProblemError(
                409, "qa_not_passed", "its checks failed; draft a newer version that passes"
            )
    elif text is None:
        raise ProblemError(422, "validation_failed", "say why it is rejected")
    row.status = decision
    row.decided_by = user
    row.decided_at = datetime.now(UTC)
    row.decision_note = text
    await session.flush()
    await audit.record(
        session, ctx, f"website.change_{decision}", "site_change", row.id, {"note": text}
    )
    return row


async def in_review(session: AsyncSession, brand_id: UUID) -> list[SiteChange]:
    """The brand's changes in review on every site (archived sites too, as the site lists
    show them), oldest first: one query for the top bar's count, not one per site."""
    query = select(SiteChange).where(
        SiteChange.brand_id == brand_id, SiteChange.status == "in_review"
    )
    rows = await session.scalars(query.order_by(SiteChange.submitted_at, SiteChange.id))
    return list(rows)
