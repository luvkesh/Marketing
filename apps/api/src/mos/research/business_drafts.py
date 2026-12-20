"""The business profiler's setup answers (owner's ask 2026-12-20: setup reads the website and
fills in the forms, the person only edits).

When the scan of a read of the brand's own site finishes (``mos.research.brand_scan``) and the
business has not answered setup's business questions yet, ``after_scan`` records a request and
its outbox event starts the ``BusinessDraft`` workflow. That runs ``d2.business_profiler`` on
the read's pages with what the scan read in code, and ``record_answer`` keeps its answer here.
Setup shows the answers filled in, marked as written by the AI team, for the person to edit
and save; nothing here is saved to the business profile, and competitor ideas are only shown.
Without an active profiler version nothing is requested and setup keeps the answers code read.
Reading public pages changes nothing outside, so this is not an Action Gateway action. Every
write is audited.
"""

from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import BusinessProfileProposal, BusinessProfileRequest, SitePage
from mos.agents.registry import registry
from mos.audit import service as audit
from mos.brand import service as brand_service
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.outbox import service as outbox
from mos.research.models import (
    OPEN_PROFILE_DRAFT,
    BrandScan,
    ResearchBusinessDraft,
    ResearchCapture,
    ResearchSiteRead,
    ResearchSource,
)
from mos.tenancy.models import Brand

PROFILER: Final = "d2.business_profiler"
REQUESTED: Final = "research.business_draft_requested"
MAX_PAGES: Final = 30
# The countries setup offers as markets (apps/web/lib/onboarding.ts COUNTRIES, same order).
SETUP_COUNTRIES: Final = ("IN", "AE", "SA", "QA", "OM", "KW", "BH", "SG", "GB", "US", "CA", "AU")
# How a flag the agent's checks raised reads to the person checking its answers.
_WARNINGS: Final = {
    "uncited": "It quotes no page for these answers: check them against your site.",
    "unsupported_number": "It has a number that its quotes do not contain: {detail}.",
}


def profiler_active() -> bool:
    return registry().get(PROFILER) is not None


async def _pages(session: AsyncSession, site_read_id: UUID) -> list[ResearchSource]:
    """The read's captured pages, in reading order."""
    rows = await session.scalars(
        select(ResearchSource)
        .join(ResearchCapture, ResearchCapture.source_id == ResearchSource.id)
        .where(ResearchCapture.site_read_id == site_read_id, ResearchCapture.status == "captured")
        .order_by(ResearchCapture.created_at, ResearchCapture.id)
        .limit(MAX_PAGES)
    )
    return list(rows)


async def _answered(session: AsyncSession, brand_id: UUID) -> bool:
    """Whether the business already answered setup's business questions."""
    profile = await brand_service.current_profile(session, brand_id)
    return bool(profile is not None and profile.content.get("business_category"))


async def after_scan(
    session: AsyncSession, ctx: OrgContext, scan: BrandScan
) -> ResearchBusinessDraft | None:
    """Asks the profiler for setup answers after a scan, when setup still needs them: the
    scan found pages, the business has no answers yet, no request is open and the profiler
    has an active version. None when nothing was asked."""
    if scan.status != "scanned" or not profiler_active():
        return None
    if await _answered(session, scan.brand_id):
        return None
    read = await session.get(ResearchSiteRead, scan.site_read_id)
    if read is None or not await _pages(session, read.id):
        return None
    row = ResearchBusinessDraft(
        organization_id=scan.organization_id,
        brand_id=scan.brand_id,
        site_read_id=read.id,
        status="requested",
        requested_by=read.requested_by,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:  # one is open for the brand, or this read was asked already
        return None
    data = {"brand_id": str(scan.brand_id), "site_read_id": str(read.id)}
    await audit.record(
        session, ctx, "research.business_draft_requested", "research_business_draft", row.id, data
    )
    await outbox.emit(
        session, ctx, REQUESTED, "research_business_draft", row.id, data, brand_id=scan.brand_id
    )
    return row


async def latest(session: AsyncSession, brand_id: UUID) -> ResearchBusinessDraft | None:
    return await session.scalar(
        select(ResearchBusinessDraft)
        .where(ResearchBusinessDraft.brand_id == brand_id)
        .order_by(ResearchBusinessDraft.created_at.desc(), ResearchBusinessDraft.id.desc())
        .limit(1)
    )


async def get(session: AsyncSession, draft_id: UUID) -> ResearchBusinessDraft:
    row = await session.get(ResearchBusinessDraft, draft_id)
    if row is None:
        raise not_found("business draft")
    return row


async def profiler_input(
    session: AsyncSession, row: ResearchBusinessDraft
) -> BusinessProfileRequest:
    """The read's pages (described, not their text), what the scan read in code and the
    Instagram username setup was given."""
    brand = await session.get(Brand, row.brand_id)
    read = await session.get(ResearchSiteRead, row.site_read_id)
    if brand is None or read is None:
        raise not_found("brand")
    pages = await _pages(session, row.site_read_id)
    if not pages:
        raise ProblemError(422, "no_pages", "no page of the site could be read")
    scan = await session.scalar(select(BrandScan).where(BrandScan.site_read_id == read.id))
    found: dict[str, Any] = scan.found if scan is not None else {}
    profile = await brand_service.current_profile(session, row.brand_id)
    content = profile.content if profile is not None else {}

    def text(key: str) -> str | None:
        item = found.get(key)
        value = item.get("text") if isinstance(item, dict) else None
        return str(value)[:500] if value else None

    def words(key: str, limit: int) -> list[str]:
        items = found.get(key) or []
        return [str(i)[:100] for i in items if isinstance(i, str)][:limit]

    products = [str(p.get("name"))[:200] for p in found.get("products") or [] if p.get("name")]
    return BusinessProfileRequest.model_validate(
        {
            "brand_name": brand.name,
            "domain": read.domain,
            "instagram": content.get("instagram"),
            "pages": [
                SitePage(
                    source_id=p.id,
                    title=p.title[:300],
                    url=(p.url or "")[:2000],
                    retrieved_at=p.retrieved_at,
                )
                for p in pages
            ],
            "site_name": text("name"),
            "tagline": text("tagline"),
            "description": text("description"),
            "product_names": products[:30],
            "kinds": words("kinds", 10),
            "languages": words("languages", 10),
            "countries": words("countries", 10),
            "offered_countries": list(SETUP_COUNTRIES),
        }
    )


async def _locked(session: AsyncSession, draft_id: UUID) -> ResearchBusinessDraft:
    row = await session.get(ResearchBusinessDraft, draft_id, with_for_update=True)
    if row is None:
        raise not_found("business draft")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, draft_id: UUID, instance_id: UUID
) -> ResearchBusinessDraft:
    row = await _locked(session, draft_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the answers are already being drafted")
    row.status = "drafting"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.business_draft_started",
        "research_business_draft",
        row.id,
        {"brand_id": str(row.brand_id), "workflow_instance_id": str(instance_id)},
    )
    return row


def _warnings(issues: list[dict[str, Any]]) -> list[str]:
    found = []
    for issue in issues:
        template = _WARNINGS.get(str(issue.get("code")))
        if template is not None:
            found.append(template.format(detail=issue.get("detail", "")))
    return list(dict.fromkeys(found))


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    draft_id: UUID,
    execution_id: UUID,
    output: BusinessProfileProposal,
    issues: list[dict[str, Any]],
    now: datetime,
) -> ResearchBusinessDraft:
    """Keeps the agent's answer for setup to show. ``issues`` are the run's validation
    issues; its flags become warnings (blocking ones never reach here)."""
    row = await _locked(session, draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        raise ProblemError(409, "business_draft_closed", "the request is already answered")
    cited = {c.source_id for c in output.citations}
    sources = {
        s.id: s
        for s in await session.scalars(
            select(ResearchSource).where(
                ResearchSource.id.in_(cited), ResearchSource.brand_id == row.brand_id
            )
        )
    }
    kept = output.model_dump(mode="json")
    kept["citations"] = [
        {
            "source_id": str(c.source_id),
            "quote": c.quote,
            "title": source.title if (source := sources.get(c.source_id)) else None,
            "url": source.url if source else None,
        }
        for c in output.citations
    ]
    kept["warnings"] = _warnings(issues)
    row.status = "proposed"
    row.agent_execution_id = execution_id
    row.proposal = kept
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.business_draft_proposed",
        "research_business_draft",
        row.id,
        {
            "brand_id": str(row.brand_id),
            "agent_execution_id": str(execution_id),
            "answered": sorted(k for k, v in kept.items() if v and k not in ("summary", "gaps")),
            "competitors": len(output.competitors),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, draft_id: UUID, reason: str, now: datetime
) -> ResearchBusinessDraft:
    """The agent could not run or gave no usable answer: setup keeps what code read."""
    row = await _locked(session, draft_id)
    if row.status not in OPEN_PROFILE_DRAFT:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.business_draft_failed",
        "research_business_draft",
        row.id,
        {"brand_id": str(row.brand_id), "reason": row.reason},
    )
    return row
