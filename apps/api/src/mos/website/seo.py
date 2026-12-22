"""Titles and descriptions proposed by the SEO strategist (backlog 6.3.4).

A person asks for proposals for a site with a CMS account. The pages are chosen then: the
person's choice, or else the pages the latest audit found title or description issues on,
then the pages the site's Search Console accounts read (at most ten, never a protected page
or a kind the product does not change). Their fields are read from the CMS and kept with
the evidence about each page, as the agent's input: the audit's open issues, the page's
search numbers over the last 28 days read, its Core Web Vitals; and about the site: its top
search queries and the origin's Core Web Vitals. The evidence is what measurement and the
audit computed, written out; the agent never computes a number.

The outbox event starts the ``SeoSuggestion`` workflow, which runs ``d7.seo_strategist`` and
records its proposals here, each with the flags of its checks for the person who decides.
Nothing changes on the site: a person accepts a proposal into a site change draft in their
own name (``mos.website.changes``), which is checked, reviewed and published like any
other change. A proposal for a page that changed since it was made is refused. Every write
is audited.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import SeoEvidence, SeoField, SeoPage, SeoProposals, SeoRequest
from mos.agents.validation import validate
from mos.audit import service as audit
from mos.connectors.sdk import PageRead, Website
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.measurement import pages as page_kpis
from mos.measurement import search_queries
from mos.measurement.registry import registry as kpi_registry
from mos.measurement.values import MetricValue
from mos.outbox import service as outbox
from mos.tenancy.models import Brand
from mos.website import changes, page_numbers, sites, vitals
from mos.website.audit import issues as audit_issues
from mos.website.models import (
    MAX_SEO_PAGES,
    OPEN_SEO,
    SeoSuggestion,
    Site,
    SiteAuditIssue,
    SiteChange,
)

AGENT: Final = "d7.seo_strategist"
CONTRACT: Final = "website.seo_proposals@1"
REQUESTED: Final = "website.seo_suggestions_requested"
# Requests a site may have waiting or being analysed at once (each one costs a run).
MAX_OPEN: Final = 2
# The fields the agent may propose, with the longest value it may propose (what search
# results show, roughly; the CMS takes longer ones).
LIMITS: Final = {"title": 70, "meta_title": 60, "meta_description": 160, "excerpt": 300}
# Audit issues a new title or description fixes; pages with them are chosen first.
CONTENT_KINDS: Final = frozenset(
    {"missing_title", "duplicate_title", "missing_description", "duplicate_description"}
)
WINDOW_DAYS: Final = 28
# Search Console's numbers are final two days after; one more day for the daily sync.
SEARCH_LAG_DAYS: Final = 3
MAX_PAGE_ISSUES: Final = 10
MAX_QUERIES: Final = 20
NO_PAGES = "None of the site's pages can be changed by the product."
NO_EVIDENCE = (
    "Nothing is known about the site's pages yet: read the site for an audit, or link a "
    "Search Console account to the site."
)


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(
            403, "person_required", "a person asks for SEO proposals and decides on them"
        )
    return ctx.user_id


def _path(value: str) -> str:
    return value.rstrip("/") or "/"


def _url(site: Site, page: PageRead) -> str:
    return page.url or f"{site.base_url.rstrip('/')}{page.path}"


def _label(kind: str) -> str:
    return kind.replace("_", " ").capitalize()


def _day(day: date) -> str:
    """'22 Nov 2026', as the page shows days."""
    return f"{day.day} {day:%b %Y}"


# The page numbers' plain names, as the change page shows them (apps/web/lib/kpi-names.ts
# KPI_WORDS; a web test compares the two). Other numbers keep the registry's name.
PLAIN_NAMES: Final = {
    "page_clicks": "Clicks from Google to a page",
    "page_impressions": "Times a page was shown in Google",
    "page_ctr": "Click rate from Google to a page",
    "page_search_position": "A page's place in Google results",
    "landing_sessions": "Visits to landing pages",
    "landing_key_events": "Key actions from landing pages",
    "landing_key_event_rate": "Key actions per visit to a landing page",
}


def _name(key: str) -> str:
    kpi = kpi_registry().get(key)
    return PLAIN_NAMES.get(key) or (kpi.name if kpi is not None else key)


def _window_value(read: page_kpis.WindowValue, days: int) -> str:
    """A page number over the window; one with days missing says how many, in words."""
    if (read.value.status != "ok" or read.value.value is None) and read.days_read < days:
        missing = days - read.days_read
        has = "has" if missing == 1 else "have"
        return (
            f"{_name(read.value.kpi)}: not enough data yet "
            f"({missing} of these {days} days {has} no numbers)"
        )
    return _value(read.value)


def _value(value: MetricValue) -> str:
    name = _name(value.kpi)
    if value.status != "ok" or value.value is None:
        why = (value.reason or "no value").strip().rstrip(".")
        return f"{name}: unavailable ({why})"
    unit = {"percent": "%", "milliseconds": " ms"}.get(value.unit, "")
    return f"{name}: {value.value}{unit}"


@dataclass
class _Evidence:
    """What is known about the site's pages, keyed by path."""

    issues: dict[str, list[SiteAuditIssue]]
    search: dict[str, list[SeoEvidence]]
    speed: dict[str, list[SeoEvidence]]
    site: list[SeoEvidence]

    def of(self, path: str) -> list[SeoEvidence]:
        found = [
            SeoEvidence(
                ref=f"issue:{i.id}",
                kind="audit_issue",
                text=f"{_label(i.kind)} ({i.severity}): {i.detail}"[:600],
            )
            for i in self.issues.get(path, [])[:MAX_PAGE_ISSUES]
        ]
        return found + self.search.get(path, []) + self.speed.get(path, [])

    def rank(self, path: str) -> tuple[int, int, int]:
        content = sum(1 for i in self.issues.get(path, []) if i.kind in CONTENT_KINDS)
        return (-content, -len(self.search.get(path, [])), -len(self.issues.get(path, [])))


async def _search(
    session: AsyncSession, site: Site, pages: Iterable[PageRead], today: date
) -> dict[str, list[SeoEvidence]]:
    """Each page's numbers from each linked account that reads it, over the last 28 days
    its numbers are final for."""
    end = today - timedelta(days=SEARCH_LAG_DAYS)
    window = (end - timedelta(days=WINDOW_DAYS - 1), end)
    found: dict[str, list[SeoEvidence]] = {}
    accounts = await page_numbers.accounts(session, site)
    for page in pages:
        for n, row in enumerate(accounts, start=1):
            address = page_numbers.page_of(row, _url(site, page))
            if (
                address is None
                or address not in (row.tracked_urls or ())
                or row.data_source_id is None
            ):
                continue
            kpis = page_numbers.kpis_of(row)
            if not kpis:
                continue
            values = await page_kpis.page_windows(
                session,
                site.brand_id,
                data_source_id=row.data_source_id,
                url=address,
                kpis=kpis,
                windows=[window],
                today=today,
            )
            shown = "; ".join(_window_value(v, WINDOW_DAYS) for v in values[0])
            days = f"{_day(window[0])} to {_day(window[1])}"
            text = f"Numbers from {row.display_name}, {WINDOW_DAYS} days from {days}: {shown}."
            found.setdefault(_path(page.path), []).append(
                SeoEvidence(ref=f"search:{page.ref}:{n}", kind="search", text=text[:600])
            )
    return found


async def _speed(
    session: AsyncSession, site: Site, today: date
) -> tuple[dict[str, list[SeoEvidence]], list[SeoEvidence]]:
    """Field Core Web Vitals of each page the site's vitals account tracks, and the origin's."""
    read = await vitals.read(session, site, today)
    pages: dict[str, list[SeoEvidence]] = {}
    origin: list[SeoEvidence] = []
    for address in read.addresses:
        path = _path(urlsplit(address.url).path or "/")
        for reading in address.field:
            ok = [v for v in reading.values if v.status == "ok"]
            if not ok:
                continue
            days = (
                f"28 days to {reading.as_of.isoformat()}" if reading.as_of else "the last 28 days"
            )
            where = "the whole site" if address.kind == "origin" else "this page"
            text = (
                f"Core Web Vitals of {where}, field data for {reading.form_factor}, {days}: "
                + "; ".join(_value(v) for v in ok)
                + "."
            )
            ref = f"vitals:{address.kind}:{path}:{reading.form_factor}"
            item = SeoEvidence(ref=ref[:160], kind="vitals", text=text[:600])
            if address.kind == "origin":
                origin.append(item)
            else:
                pages.setdefault(path, []).append(item)
    return pages, origin


async def _queries(session: AsyncSession, site: Site) -> list[SeoEvidence]:
    """The top queries of the brand's latest search query report of the site's realm."""
    report = next(
        (
            r
            for r in await search_queries.reports(session, site.brand_id, limit=20)
            if r.data_realm == site.data_realm
        ),
        None,
    )
    if report is None:
        return []
    period = f"{report.period_start.isoformat()} to {report.period_end.isoformat()}"
    out: list[SeoEvidence] = []
    for n, row in enumerate(report.rows[:MAX_QUERIES], start=1):
        rates = []
        if row.get("ctr") is not None:
            rates.append(f"click-through rate {row['ctr']}%")
        if row.get("position") is not None:
            rates.append(f"average position {row['position']}")
        mark = row.get("branded")
        branded = "" if mark is None else (" (branded)" if mark else " (not branded)")
        text = (
            f'Search query "{row["query"]}", {period}: {row["impressions"]} impressions, '
            f"{row['clicks']} clicks" + "".join(f", {r}" for r in rates) + f"{branded}."
        )
        out.append(SeoEvidence(ref=f"query:{n}", kind="query", text=text[:600]))
    return out


async def _evidence(
    session: AsyncSession, site: Site, pages: list[PageRead], today: date
) -> _Evidence:
    by_path: dict[str, list[SiteAuditIssue]] = {}
    for issue in await audit_issues(session, site.id, "open"):
        by_path.setdefault(_path(urlsplit(issue.url).path or "/"), []).append(issue)
    speed, origin = await _speed(session, site, today)
    return _Evidence(
        by_path,
        await _search(session, site, pages, today),
        speed,
        await _queries(session, site) + origin,
    )


def _fields(website: Website, page: PageRead) -> list[SeoField]:
    return [
        SeoField(name=name, value=(page.fields.get(name) or "")[:5_000], limit=limit)
        for name, limit in LIMITS.items()
        if name in website.fields
    ]


async def _choose(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    website: Website,
    refs: list[str] | None,
) -> list[PageRead]:
    """The live pages the product may change, as the person chose them or all of them."""
    listed = [
        p.read
        for p in await sites.pages(session, ctx, site)
        if p.protected_by is None and p.read.kind in website.kinds and p.read.status == "live"
    ]
    if not refs:
        return listed
    known = {p.ref: p for p in listed}
    chosen = list(dict.fromkeys(refs))
    unknown = [r for r in chosen if r not in known]
    if unknown:
        raise ProblemError(
            422,
            "page_not_changeable",
            "the product does not change these pages (not on the site, not live, or protected)",
            unknown,
        )
    return [known[r] for r in chosen]


async def ask(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    *,
    page_refs: list[str] | None,
    today: date,
) -> SeoSuggestion:
    """Records a person's request with the pages' fields and the evidence about them."""
    who = _person(ctx)
    if page_refs is not None and len(page_refs) > MAX_SEO_PAGES:
        raise ProblemError(422, "validation_failed", f"choose at most {MAX_SEO_PAGES} pages")
    account, website = await changes.cms(session, site)
    del account
    fields_known = [name for name in LIMITS if name in website.fields]
    if not fields_known:
        raise ProblemError(
            409, "no_seo_fields", f"{website.name or 'The CMS'} takes no title or description"
        )
    waiting = await session.scalar(
        select(func.count())
        .select_from(SeoSuggestion)
        .where(SeoSuggestion.site_id == site.id, SeoSuggestion.status.in_(OPEN_SEO))
    )
    if (waiting or 0) >= MAX_OPEN:
        raise ProblemError(
            409, "too_many_requests", f"at most {MAX_OPEN} requests are analysed at once"
        )
    pages = await _choose(session, ctx, site, website, page_refs)
    if not pages:
        raise ProblemError(422, "no_pages", NO_PAGES)
    known = await _evidence(session, site, pages, today)
    if not page_refs:
        pages = sorted(
            (p for p in pages if known.of(_path(p.path))),
            key=lambda p: (*known.rank(_path(p.path)), p.path),
        )[:MAX_SEO_PAGES]
    given = [
        SeoPage(
            ref=p.ref,
            path=p.path,
            kind=p.kind,
            fields=_fields(website, p),
            evidence=known.of(_path(p.path)),
        )
        for p in pages
    ]
    if not given or not (any(p.evidence for p in given) or known.site):
        raise ProblemError(422, "no_evidence", NO_EVIDENCE)
    brand = await session.get(Brand, site.brand_id)
    if brand is None:
        raise not_found("brand")
    request = SeoRequest(
        brand_name=brand.name,
        language=brand.default_language,
        site=site.base_url,
        pages=given,
        site_evidence=known.site[:40],
    )
    row = SeoSuggestion(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=site.brand_id,
        site_id=site.id,
        status="requested",
        requested_by=who,
        request=request.model_dump(mode="json"),
        pages=len(given),
        gaps=[],
        proposals=[],
        data_realm=site.data_realm,
    )
    session.add(row)
    await session.flush()
    data = {
        "brand_id": str(site.brand_id),
        "site_id": str(site.id),
        "pages": len(given),
        "chosen": page_refs is not None,
    }
    await audit.record(session, ctx, "website.seo_requested", "seo_suggestion", row.id, data)
    await outbox.emit(
        session, ctx, REQUESTED, "seo_suggestion", row.id, data, brand_id=site.brand_id
    )
    return row


async def get(session: AsyncSession, site: Site, suggestion_id: UUID) -> SeoSuggestion:
    row = await session.get(SeoSuggestion, suggestion_id)
    if row is None or row.site_id != site.id:
        raise not_found("suggestion")
    return row


async def listed(session: AsyncSession, site: Site, *, limit: int = 20) -> list[SeoSuggestion]:
    """Newest first."""
    rows = await session.scalars(
        select(SeoSuggestion)
        .where(SeoSuggestion.site_id == site.id)
        .order_by(SeoSuggestion.created_at.desc(), SeoSuggestion.id.desc())
        .limit(limit)
    )
    return list(rows)


def agent_input(row: SeoSuggestion) -> SeoRequest:
    return SeoRequest.model_validate(row.request)


async def _locked(session: AsyncSession, suggestion_id: UUID) -> SeoSuggestion:
    row = await session.get(SeoSuggestion, suggestion_id, with_for_update=True)
    if row is None:
        raise not_found("suggestion")
    return row


async def start(
    session: AsyncSession, ctx: OrgContext, suggestion_id: UUID, instance_id: UUID
) -> SeoSuggestion:
    row = await _locked(session, suggestion_id)
    if row.status != "requested":
        raise ProblemError(409, "not_requested", "the request is already being analysed")
    row.status = "analysing"
    row.workflow_instance_id = instance_id
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.seo_analysing",
        "seo_suggestion",
        row.id,
        {"site_id": str(row.site_id), "workflow_instance_id": str(instance_id)},
    )
    return row


async def record_answer(
    session: AsyncSession,
    ctx: OrgContext,
    suggestion_id: UUID,
    execution_id: UUID,
    output: SeoProposals,
    now: datetime,
) -> SeoSuggestion:
    """Keeps the agent's proposals, each waiting for a person, with its checks' findings
    run again here: flags are warnings for the person who decides, and a proposal with a
    blocking issue (the agent's run refuses those already) cannot be accepted."""
    row = await _locked(session, suggestion_id)
    if row.status not in OPEN_SEO:
        raise ProblemError(409, "suggestion_closed", "the request is already answered or failed")
    request = agent_input(row)
    found = validate(CONTRACT, output, request)
    pages = {p.ref: p for p in request.pages}
    proposals = []
    for n, proposal in enumerate(output.proposals):
        at = f"proposals[{n}]"
        mine = [i for i in found if i.path == at or i.path.startswith(f"{at}.")]
        page = pages.get(proposal.page_ref)
        before = {f.name: f.value for f in page.fields} if page is not None else {}
        proposals.append(
            {
                "page_ref": proposal.page_ref,
                "path": page.path if page is not None else None,
                "fields": [
                    {"name": f.name, "value": f.value.strip(), "before": before.get(f.name, "")}
                    for f in proposal.fields
                ],
                "evidence": list(proposal.evidence),
                "rationale": proposal.rationale,
                "confidence": proposal.confidence,
                "issues": [f"{i.code}: {i.detail}" for i in mine if i.severity == "block"],
                "warnings": [f"{i.code}: {i.detail}" for i in mine if i.severity == "flag"],
                "status": "pending",
            }
        )
    row.status = "answered"
    row.agent_execution_id = execution_id
    row.gaps = list(output.gaps)
    row.confidence = output.confidence
    row.proposals = proposals
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.seo_answered",
        "seo_suggestion",
        row.id,
        {
            "site_id": str(row.site_id),
            "agent_execution_id": str(execution_id),
            "proposals": len(proposals),
            "confidence": output.confidence,
        },
    )
    return row


async def mark_failed(
    session: AsyncSession, ctx: OrgContext, suggestion_id: UUID, reason: str, now: datetime
) -> SeoSuggestion:
    """The agent could not run or gave no usable answer: a person may ask again."""
    row = await _locked(session, suggestion_id)
    if row.status not in OPEN_SEO:
        return row
    row.status = "failed"
    row.reason = reason[:1000]
    row.finished_at = now
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.seo_failed",
        "seo_suggestion",
        row.id,
        {"site_id": str(row.site_id), "reason": row.reason},
    )
    return row


async def _pending(
    session: AsyncSession, site: Site, suggestion_id: UUID, index: int
) -> tuple[SeoSuggestion, dict[str, Any]]:
    row = await session.get(SeoSuggestion, suggestion_id, with_for_update=True)
    if row is None or row.site_id != site.id:
        raise not_found("suggestion")
    if not 0 <= index < len(row.proposals):
        raise not_found("proposal")
    proposal = row.proposals[index]
    if proposal["status"] != "pending":
        raise ProblemError(
            409, "already_decided", f"this proposal was already {proposal['status']}"
        )
    return row, proposal


def _decided(
    row: SeoSuggestion, index: int, who: UUID, now: datetime, **fields: Any
) -> dict[str, Any]:
    proposal = dict(row.proposals[index]) | fields
    proposal |= {"decided_by": str(who), "decided_at": now.isoformat()}
    # A new list, so the JSONB column is written.
    row.proposals = [proposal if i == index else p for i, p in enumerate(row.proposals)]
    return proposal


async def accept(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    suggestion_id: UUID,
    index: int,
    now: datetime,
) -> tuple[SeoSuggestion, SiteChange]:
    """Drafts the proposal as a site change in the person's name. Refused when the page's
    proposed fields read differently now than when the agent was asked (409 page_changed):
    the proposal answered a page that is no longer there."""
    who = _person(ctx)
    row, proposal = await _pending(session, site, suggestion_id, index)
    if proposal.get("issues"):
        raise ProblemError(
            422, "proposal_has_issues", "this proposal cannot be accepted", proposal["issues"]
        )
    fields = {f["name"]: f["value"] for f in proposal["fields"]}
    change = await changes.draft(
        session, ctx, site, changes.ChangeIn(fields=fields, page_ref=proposal["page_ref"])
    )
    now_fields = (change.before or {}).get("fields", {})
    moved = sorted(
        f["name"] for f in proposal["fields"] if (now_fields.get(f["name"]) or "") != f["before"]
    )
    if moved:
        # The session is rolled back with this error: no draft is kept.
        raise ProblemError(
            409,
            "page_changed",
            "the page changed since the proposal was made; ask for new proposals",
            moved,
        )
    _decided(row, index, who, now, status="accepted", change_id=str(change.id))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.seo_proposal_accepted",
        "seo_suggestion",
        row.id,
        {"site_id": str(site.id), "proposal": index, "change_id": str(change.id)},
    )
    return row, change


async def reject(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    suggestion_id: UUID,
    index: int,
    note: str | None,
    now: datetime,
) -> SeoSuggestion:
    who = _person(ctx)
    row, _ = await _pending(session, site, suggestion_id, index)
    kept = note.strip()[:500] if note and note.strip() else None
    _decided(row, index, who, now, status="rejected", note=kept)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "website.seo_proposal_rejected",
        "seo_suggestion",
        row.id,
        {"site_id": str(site.id), "proposal": index, "note": kept is not None},
    )
    return row
