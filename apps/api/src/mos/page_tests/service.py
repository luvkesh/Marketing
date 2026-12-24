"""Landing page tests (growth backlog EG.3, G.3.1 to G.3.4).

A person tests one live page of a brand's site (the original) against one to three
variants. Each variant is a new page of the same site, drafted here as a site change from
the original's text: Google's guidance for testing pages asks for a canonical link from
each variant to the original, a temporary (302) redirect when one is used, and no
cloaking. Where the CMS writes the canonical link the variant carries it; none of the
supported CMSs does (WordPress, Shopify and Webflow take no canonical from the product),
so a person sets it in the CMS (an SEO plugin's setting) and the start reads the variant's
public page to check it (``page_test_canonical@1``). The variant is checked, reviewed and
published as any site change, as ``website.publish_new_page`` through the Action Gateway;
this module never publishes.

The test's KPI is a conversion share from the registry over the sessions that began on a
page (``landing_key_event_rate``: key events per 100 sessions, read from Google Analytics
page by page). A test with no KPI, or with one that is not such a share, is refused. The
sessions each page needs come from the experiment design code (``mos.experiments.design``,
over ``mos.measurement.stats``) when it starts, for the number of pages it then has.

Starting needs every variant live and verified, with the original as its canonical address;
the original's page is then read by the site's page accounts as the variants already are.
How visitors are split is the CMS's or the ad's (the final URL of each ad), never decided
here.

Results (``page-test@1``) are computed in code from measurement's page observations: per
page, sessions and key events from one account over the days since the start, each variant
against the original by a two-proportion test with Holm's adjustment at the test's alpha.
Fewer sessions than the design needs on any page is ``inconclusive``; a missing day or
input is ``unavailable`` with the reason, never a smaller count.

Ending keeps the results as they were read. A winner can be accepted only when the results
name it, and only by a person who did not create the test: its text is drafted as a site
change of the original (reviewed and published as any change). Every published variant is
taken off the site by a rollback through the gateway.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import Account, Connector, PublicPage, SiteConnector
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.core.timezones import known_zone
from mos.experiments import design
from mos.integrations import service as integrations
from mos.measurement import pages as measurement
from mos.measurement import stats
from mos.measurement.engine import unavailable
from mos.measurement.registry import KpiDefinition, registry
from mos.measurement.values import MetricValue
from mos.page_tests.models import MAX_DAYS, MAX_VARIANTS, MIN_DAYS, PageTest, PageTestVariant
from mos.tenancy.models import Brand
from mos.website import changes, page_facts, page_numbers, publishing, sites, zones
from mos.website.models import CHANGE_OPEN, Site, SiteChange

METHOD: Final = "page-test@1"
SESSIONS: Final = "landing_sessions"
KEY_EVENTS: Final = "landing_key_events"
DEFAULT_KPI: Final = "landing_key_event_rate"
# A variant's page change, in the words the Website page uses, for messages people read.
_CHANGE_WORDS: Final = {
    "draft": "still a draft",
    "in_review": "in review",
    "approved": "approved but not published yet",
    "rejected": "rejected",
    "superseded": "replaced by another draft of its page",
    "queued": "on its way to the site",
    "awaiting_approval": "waiting for approval",
    "unknown": "being checked on the site",
    "published": "published but has no address yet",
    "failed": "failed to publish",
    "rolled_back": "rolled back",
}
Conclusion = Literal[
    "not_started", "unavailable", "inconclusive", "variant_better", "no_difference"
]


class TestIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    hypothesis: str = Field(min_length=1, max_length=4000)
    site_id: UUID
    page_ref: str = Field(min_length=1, max_length=200, description="The CMS's page to test.")
    kpi_key: str | None = Field(default=None, max_length=64)
    baseline: Decimal = Field(description="Key events per 100 sessions now, in percent.")
    minimum_detectable_effect: Decimal = Field(description="In percentage points.")
    alpha: Decimal = Decimal("0.05")
    power: Decimal = Decimal("0.8")
    max_days: int = Field(default=28, ge=MIN_DAYS, le=MAX_DAYS)


class VariantIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    slug: str = Field(min_length=1, max_length=100)
    # What differs from the original; the rest is copied from it.
    fields: dict[str, str] = Field(default_factory=dict)


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person runs page tests")
    return ctx.user_id


def conversion_kpi(key: str | None) -> KpiDefinition:
    """The registry KPI that judges a page test: a share of the sessions that began on a
    page. 422 ``kpi_required`` without one, ``not_a_conversion_kpi`` for any other."""
    if not key:
        raise ProblemError(
            422, "kpi_required", f"a page test needs a conversion KPI ({DEFAULT_KPI})"
        )
    kpi = registry().get(key)
    if kpi is None:
        raise ProblemError(422, "unknown_kpi", f"the registry has no KPI {key!r}")
    comparison = design.comparison_of(kpi)
    if (
        comparison.test != "two_proportions"
        or comparison.trials != SESSIONS
        or key not in measurement.PAGE_KPIS
    ):
        raise ProblemError(
            422,
            "not_a_conversion_kpi",
            f"{key} is not a share of the sessions that began on a page; use {DEFAULT_KPI}",
        )
    return kpi


def _plan(row: PageTest, pages: int) -> design.Plan:
    kpi = registry().get(row.kpi_key, row.kpi_version)
    if kpi is None:  # pragma: no cover (versions are never removed)
        raise LookupError(row.kpi_key)
    try:
        return design.plan(
            kpi,
            design.Inputs(
                baseline=Decimal(row.baseline),
                baseline_sd=None,
                minimum_detectable_effect=Decimal(row.minimum_detectable_effect),
                alpha=Decimal(row.alpha),
                power=Decimal(row.power),
                arms=pages,
                stopping_rule="fixed_horizon",
                interim_looks=None,
            ),
        )
    except design.DesignError as exc:
        raise ProblemError(422, exc.code, str(exc)) from None


async def create(session: AsyncSession, ctx: OrgContext, site: Site, body: TestIn) -> PageTest:
    user = _person(ctx)
    kpi = conversion_kpi(body.kpi_key)
    account, _ = await changes.cms(session, site)
    page = await changes.read_page(session, ctx, account, body.page_ref)
    if page.status != "live" or not page.url:
        raise ProblemError(409, "page_not_live", "only a live page of the site is tested")
    # Cart, checkout, account and legal pages (and the person's own zones) are never tested:
    # the start would track them and an accepted winner would draft their text elsewhere.
    zones.refuse_if_protected(await sites.zones_of(session, site), page.kind, page.path)
    row = PageTest(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=site.brand_id,
        site_id=site.id,
        name=body.name.strip(),
        hypothesis=body.hypothesis.strip(),
        original_ref=page.ref,
        original_kind=page.kind,
        original_path=page.path,
        original_url=page.url,
        kpi_key=kpi.key,
        kpi_version=kpi.version,
        baseline=body.baseline,
        minimum_detectable_effect=body.minimum_detectable_effect,
        alpha=body.alpha,
        power=body.power,
        max_days=body.max_days,
        status="draft",
        created_by=user,
        data_realm=site.data_realm,
    )
    # The design must plan for the smallest test (the original and one variant).
    _plan(row, 2)
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "page_test.created",
        "page_test",
        row.id,
        {"site_id": str(site.id), "original_url": row.original_url, "kpi": kpi.ref},
    )
    return row


async def get(session: AsyncSession, brand_id: UUID, test_id: UUID) -> PageTest:
    row = await session.get(PageTest, test_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("page test")
    return row


async def _locked(session: AsyncSession, brand_id: UUID, test_id: UUID) -> PageTest:
    row = await session.get(PageTest, test_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("page test")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[PageTest]:
    rows = await session.scalars(
        select(PageTest)
        .where(PageTest.brand_id == brand_id)
        .order_by(PageTest.created_at.desc(), PageTest.id.desc())
        .limit(200)
    )
    return list(rows)


async def variants_of(session: AsyncSession, test_id: UUID) -> list[PageTestVariant]:
    rows = await session.scalars(
        select(PageTestVariant)
        .where(PageTestVariant.page_test_id == test_id)
        .order_by(PageTestVariant.position)
    )
    return list(rows)


async def _site(session: AsyncSession, row: PageTest) -> Site:
    site = await session.get(Site, row.site_id)
    if site is None:  # pragma: no cover (a composite FK holds it)
        raise not_found("site")
    return site


async def add_variant(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, test_id: UUID, body: VariantIn
) -> tuple[PageTestVariant, SiteChange]:
    """Drafts a variant as a new page of the site: the original's text with the changes
    given, and the original as its canonical address."""
    _person(ctx)
    row = await _locked(session, brand_id, test_id)
    if row.status != "draft":
        raise ProblemError(409, "test_started", "variants are added before the test starts")
    existing = await variants_of(session, row.id)
    name = body.name.strip()
    found = await _changes_of(session, existing)
    # A variant whose page draft was rejected or replaced can never go live: adding a
    # variant of the same name drafts its page again in its place.
    redo = next(
        (
            v
            for v in existing
            if v.name == name and found[v.site_change_id].status in _CHANGE_CLOSED
        ),
        None,
    )
    if redo is None and any(v.name == name for v in existing):
        raise ProblemError(409, "variant_exists", "another variant has this name")
    if redo is None and len(existing) >= MAX_VARIANTS:
        raise ProblemError(422, "too_many_variants", f"a test has at most {MAX_VARIANTS} variants")
    canonical = body.fields.get("canonical")
    if canonical is not None and canonical != row.original_url:
        raise ProblemError(
            422,
            "canonical_is_original",
            "a variant's canonical address is the original page's: leave it out",
        )
    site = await _site(session, row)
    account, website = await changes.cms(session, site)
    original = await changes.read_page(session, ctx, account, row.original_ref)
    fields = {**dict(original.fields), **body.fields}
    # Where the CMS writes the canonical link, the variant carries it; elsewhere a person
    # sets it in the CMS (an SEO plugin's setting) and the start checks the public page.
    if "canonical" in website.fields:
        fields["canonical"] = row.original_url
    else:
        fields.pop("canonical", None)
    await _refuse_taken_path(session, row, site, website.paths, body.slug)
    change = await changes.draft(
        session,
        ctx,
        site,
        changes.ChangeIn(fields=fields, page_kind=row.original_kind, slug=body.slug),
    )
    if redo is not None:
        variant = redo
        variant.site_change_id = change.id
    else:
        variant = PageTestVariant(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=row.brand_id,
            page_test_id=row.id,
            position=len(existing) + 1,
            name=name,
            site_change_id=change.id,
        )
        session.add(variant)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "page_test.variant_added",
        "page_test",
        row.id,
        {"variant_id": str(variant.id), "site_change_id": str(change.id), "path": change.path},
    )
    return variant, change


# A variant's page change that can no longer be published.
_CHANGE_CLOSED: Final = ("rejected", "superseded")


async def _refuse_taken_path(
    session: AsyncSession,
    row: PageTest,
    site: Site,
    paths: Mapping[str, str],
    slug: str | None,
) -> None:
    """409 ``path_in_use`` when an open change of the site already drafts the variant's
    address. Drafting over it would quietly replace that draft (another test's variant, or
    a person's page), which then never goes live."""
    clean = (slug or "").strip()
    if not clean:
        return  # the draft itself refuses a missing slug
    template = paths.get(row.original_kind, "/{slug}")
    try:
        path = zones.normalized(template.format(slug=clean))
    except ProblemError:
        return  # the draft refuses it with its own reason
    other = await session.scalar(
        select(SiteChange).where(
            SiteChange.site_id == site.id,
            SiteChange.path == path,
            SiteChange.status.in_(CHANGE_OPEN),
        )
    )
    if other is None:
        return
    held = await session.scalar(
        select(PageTestVariant).where(PageTestVariant.site_change_id == other.id)
    )
    test = await session.get(PageTest, held.page_test_id) if held is not None else None
    if held is not None and test is not None:
        whose = (
            f"version {held.name} of this test"
            if test.id == row.id
            else f"version {held.name} of the test \u201c{test.name}\u201d"
        )
    else:
        whose = "another open change on the Website page"
    raise ProblemError(
        409, "path_in_use", f"the address {path} is already used by {whose}; pick another"
    )


async def _changes_of(
    session: AsyncSession, variants: list[PageTestVariant]
) -> dict[UUID, SiteChange]:
    if not variants:
        return {}
    rows = await session.scalars(
        select(SiteChange).where(SiteChange.id.in_([v.site_change_id for v in variants]))
    )
    return {r.id: r for r in rows}


def canonical_problem(row: PageTest, change: SiteChange, served: list[str]) -> str | None:
    """Why a variant cannot run (``page_test_canonical@1``), or None: it must be a new page
    of the original's site whose public page names the original, and only it, as its
    canonical address."""
    if change.kind != "new" or change.site_id != row.site_id:
        return "it is not a new page of the original's site"
    if served != [row.original_url]:
        shown = (
            f"shows the canonical address {', '.join(served)}"
            if served
            else "names no canonical address"
        )
        return (
            f"its public page {shown}; set it to"
            f" {row.original_url} in your CMS (an SEO plugin's canonical setting) and start again"
        )
    return None


async def served_canonicals(
    session: AsyncSession, ctx: OrgContext, site: Site, change: SiteChange
) -> list[str]:
    """The canonical links the variant's public page serves, read by the CMS connector and
    parsed in a limited child process (``mos.website.page_facts``)."""
    account, _ = await changes.cms(session, site)

    async def fetching(connector: Connector, acct: Account) -> PublicPage:
        return await cast("SiteConnector", connector).fetch_public(acct, change.path)

    public = await integrations.read(session, ctx, account, fetching)
    if public.status_code != 200:
        return []
    try:
        facts = await page_facts.read(public.body.encode(), public.url)
    except page_facts.FactsError:
        return []
    return list(dict.fromkeys(facts.canonicals))


async def start(session: AsyncSession, ctx: OrgContext, brand_id: UUID, test_id: UUID) -> PageTest:
    user = _person(ctx)
    row = await _locked(session, brand_id, test_id)
    if row.status != "draft":
        raise ProblemError(409, "test_started", f"the test is {row.status}")
    variants = await variants_of(session, row.id)
    if not variants:
        raise ProblemError(422, "no_variants", "add a variant before starting the test")
    found = await _changes_of(session, variants)
    site = await _site(session, row)
    for v in variants:
        change = found[v.site_change_id]
        if change.status in _CHANGE_CLOSED:
            raise ProblemError(
                409,
                "variant_not_live",
                f"variant {v.name} is {_CHANGE_WORDS[change.status]}: add version {v.name}"
                " again to draft its page afresh, then publish it",
            )
        if change.status != "published" or change.url is None:
            raise ProblemError(
                409,
                "variant_not_live",
                f"variant {v.name} is {_CHANGE_WORDS.get(change.status, 'not published')}: "
                "publish it before the test starts",
            )
        why = canonical_problem(row, change, await served_canonicals(session, ctx, site, change))
        if why is not None:
            raise ProblemError(409, "variant_not_canonical", f"variant {v.name}: {why}")
    plan = _plan(row, 1 + len(variants))
    now = datetime.now(UTC)
    row.status = "running"
    row.started_at = now
    row.started_by = user
    row.required_sessions = plan.required_per_arm
    row.sample_size_method = plan.method
    await session.flush()
    since = now.astimezone(await brand_zone(session, row.brand_id)).date()
    await page_numbers.track_page(session, ctx, site, row.original_url, since)
    await audit.record(
        session,
        ctx,
        "page_test.started",
        "page_test",
        row.id,
        {
            "variants": [str(v.id) for v in variants],
            "required_sessions": plan.required_per_arm,
            "method": plan.method,
            "check": "page_test_canonical@1",
        },
    )
    return row


# --- results --------------------------------------------------------------------------------


@dataclass(frozen=True)
class PageResult:
    variant_id: UUID | None  # None: the original
    name: str
    url: str | None
    sessions: MetricValue
    key_events: MetricValue
    rate: MetricValue
    p_value: float | None = None
    adjusted_p_value: float | None = None
    difference: float | None = None  # percentage points against the original


@dataclass(frozen=True)
class Results:
    window: tuple[date, date] | None
    required_sessions: int | None
    conclusion: Conclusion
    reason: str | None
    winner_variant_id: UUID | None
    account_id: UUID | None
    pages: list[PageResult] = field(default_factory=list)
    method: str = METHOD

    def as_json(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "window": [d.isoformat() for d in self.window] if self.window else None,
            "required_sessions": self.required_sessions,
            "conclusion": self.conclusion,
            "reason": self.reason,
            "winner_variant_id": str(self.winner_variant_id) if self.winner_variant_id else None,
            "account_id": str(self.account_id) if self.account_id else None,
            "pages": [
                {
                    "variant_id": str(p.variant_id) if p.variant_id else None,
                    "name": p.name,
                    "url": p.url,
                    "sessions": p.sessions.value,
                    "key_events": p.key_events.value,
                    "rate": p.rate.value,
                    "p_value": p.p_value,
                    "adjusted_p_value": p.adjusted_p_value,
                    "difference": p.difference,
                }
                for p in self.pages
            ],
        }


def _kpi(key: str) -> KpiDefinition:
    kpi = registry().get(key)
    if kpi is None:  # pragma: no cover (the registry ships these KPIs)
        raise LookupError(key)
    return kpi


def _count(value: MetricValue) -> int | None:
    return None if value.status != "ok" or value.value is None else int(Decimal(value.value))


def _empty(conclusion: Conclusion, reason: str, row: PageTest) -> Results:
    return Results(None, row.required_sessions, conclusion, reason, None, None)


def full_days(
    started_at: datetime, ended_at: datetime | None, zone: ZoneInfo, today: date, max_days: int
) -> tuple[date, date]:
    """The days the test counts, in the brand's time zone (the one its numbers are read in):
    from the first whole day after the start (the start day itself when it began at
    midnight) to yesterday, at most ``max_days``, and never the day it ended. A day before the
    variants were live would mix the original's visits from before the test into it."""
    start = started_at.astimezone(zone)
    first = start.date()
    if start.time() != time(0):
        first += timedelta(days=1)
    last = min(today - timedelta(days=1), first + timedelta(days=max_days - 1))
    if ended_at is not None:
        last = min(last, ended_at.astimezone(zone).date() - timedelta(days=1))
    return first, last


async def brand_zone(session: AsyncSession, brand_id: UUID) -> ZoneInfo:
    brand = await session.get(Brand, brand_id)
    return known_zone(brand.timezone if brand else "UTC")


async def results(session: AsyncSession, row: PageTest, today: date) -> Results:
    """The test's numbers since it started, and what they say (see the module docstring)."""
    if row.started_at is None or row.required_sessions is None:
        return _empty("not_started", "The test has not started.", row)
    zone = await brand_zone(session, row.brand_id)
    first, last = full_days(row.started_at, row.ended_at, zone, today, row.max_days)
    if last < first:
        return _empty("unavailable", "No full day has passed since the test started.", row)
    window = (first, last)
    site = await _site(session, row)
    kpis = [_kpi(SESSIONS), _kpi(KEY_EVENTS), _kpi(row.kpi_key)]
    account = next(
        (
            a
            for a in await page_numbers.accounts(session, site)
            if {SESSIONS, KEY_EVENTS} <= {k.key for k in page_numbers.kpis_of(a)}
            and a.data_source_id is not None
        ),
        None,
    )
    if account is None or account.data_source_id is None:
        return _empty(
            "unavailable",
            "No Google Analytics account that reads this site's pages is linked to the site.",
            row,
        )
    variants = await variants_of(session, row.id)
    found = await _changes_of(session, variants)
    entries: list[tuple[UUID | None, str, str | None]] = [(None, "Original", row.original_url)]
    entries += [(v.id, v.name, found[v.site_change_id].url) for v in variants]
    pages: list[PageResult] = []
    for variant_id, name, url in entries:
        address = page_numbers.page_of(account, url) if url else None
        if address is None:
            values = [
                unavailable(k, "This page has no address the account reads.", [], {}) for k in kpis
            ]
        else:
            (values,) = (
                [w.value for w in ws]
                for ws in await measurement.page_windows(
                    session,
                    row.brand_id,
                    data_source_id=account.data_source_id,
                    url=address,
                    kpis=kpis,
                    windows=[window],
                    today=today,
                )
            )
        pages.append(PageResult(variant_id, name, url, values[0], values[1], values[2]))
    missing = next(
        (p for p in pages if _count(p.sessions) is None or _count(p.key_events) is None), None
    )
    if missing is not None:
        reason = missing.sessions.reason or missing.key_events.reason or "Not read yet."
        return Results(
            window,
            row.required_sessions,
            "unavailable",
            f"{missing.name}: {reason}",
            None,
            account.id,
            pages,
        )
    counts = [(_count(p.key_events) or 0, _count(p.sessions) or 0) for p in pages]
    if any(events > sessions for events, sessions in counts):
        return Results(
            window,
            row.required_sessions,
            "unavailable",
            "A page has more key events than sessions, so the share cannot be compared.",
            None,
            account.id,
            pages,
        )
    if min(sessions for _, sessions in counts) < row.required_sessions:
        return Results(
            window,
            row.required_sessions,
            "inconclusive",
            f"Too few sessions yet: each page needs {row.required_sessions:,}.",
            None,
            account.id,
            pages,
        )
    alpha = float(row.alpha)
    base_events, base_sessions = counts[0]
    try:
        tests = [
            stats.two_proportion_test(base_events, base_sessions, e, n, alpha=alpha)
            for e, n in counts[1:]
        ]
    except ValueError as exc:
        return Results(
            window, row.required_sessions, "unavailable", str(exc), None, account.id, pages
        )
    holm = stats.holm_adjust([t.p_value for t in tests], alpha=alpha)
    better = 1 if _kpi(row.kpi_key).direction == "higher_is_better" else -1
    out = [pages[0]]
    winners: list[tuple[float, UUID]] = []
    for page, test, adjusted, rejected in zip(
        pages[1:], tests, holm.adjusted, holm.rejected, strict=True
    ):
        diff = test.difference.estimate * 100
        out.append(
            PageResult(
                page.variant_id,
                page.name,
                page.url,
                page.sessions,
                page.key_events,
                page.rate,
                test.p_value,
                adjusted,
                diff,
            )
        )
        if rejected and diff * better > 0 and page.variant_id is not None:
            winners.append((diff * better, page.variant_id))
    if winners:
        winner = max(winners)[1]
        return Results(
            window, row.required_sessions, "variant_better", None, winner, account.id, out
        )
    return Results(
        window,
        row.required_sessions,
        "no_difference",
        "No variant did better than the original by more than chance.",
        None,
        account.id,
        out,
    )


# --- ending ---------------------------------------------------------------------------------


async def end(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    test_id: UUID,
    accept_variant_id: UUID | None,
    today: date,
) -> PageTest:
    """Ends a running test: keeps its results, drafts the accepted winner onto the original
    and asks for every published variant to be taken off the site."""
    user = _person(ctx)
    row = await _locked(session, brand_id, test_id)
    if row.status != "running":
        raise ProblemError(409, "not_running", f"the test is {row.status}")
    read = await results(session, row, today)
    variants = await variants_of(session, row.id)
    found = await _changes_of(session, variants)
    site = await _site(session, row)
    winner_change: SiteChange | None = None
    if accept_variant_id is not None:
        if user == row.created_by:
            raise ProblemError(
                403,
                "creator_cannot_accept",
                "a person who did not create the test accepts its winner",
            )
        if read.conclusion != "variant_better" or read.winner_variant_id != accept_variant_id:
            raise ProblemError(
                409, "not_the_winner", "only the variant the results name as better is accepted"
            )
        chosen = next(v for v in variants if v.id == accept_variant_id)
        copied = {
            k: v for k, v in (found[chosen.site_change_id].fields or {}).items() if k != "canonical"
        }
        winner_change = await changes.draft(
            session, ctx, site, changes.ChangeIn(fields=copied, page_ref=row.original_ref)
        )
    now = datetime.now(UTC)
    row.status = "ended"
    row.ended_at = now
    row.ended_by = user
    row.conclusion = read.as_json()
    row.winner_variant_id = accept_variant_id
    row.winner_change_id = winner_change.id if winner_change else None
    await session.flush()
    removed: list[str] = []
    for v in variants:
        change = found[v.site_change_id]
        if change.status != "published":
            continue
        asked = await publishing.request_rollback(
            session, ctx, site, change.id, f"page-test:{row.id}:remove:{v.id}"
        )
        v.removal_change_id = asked.change.id
        removed.append(str(change.id))
    await session.flush()
    await audit.record(
        session,
        ctx,
        "page_test.ended",
        "page_test",
        row.id,
        {
            "conclusion": read.conclusion,
            "winner_variant_id": str(accept_variant_id) if accept_variant_id else None,
            "winner_change_id": str(winner_change.id) if winner_change else None,
            "removed": removed,
        },
    )
    return row
