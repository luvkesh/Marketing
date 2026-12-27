"""From trend to page (backlog 6.9.2): a trend opportunity becomes a brief, then master
content, then a ``website/blog_post`` adaptation, then a new page of one of the brand's
sites, using the steps that exist for any content.

A person starts it (``start``) for an opportunity of kind ``trend`` that is new or accepted:
code plans a calendar entry for a blog post on the site (the opportunity is then planned),
and drafts its brief from the trend: the search as topic and key message, the trend's
numbers in the notes with how the page is checked. ``trend_page`` keeps the entry, the site
and who started it; nothing else about it is stored, so its stage (``progress``) is always
read from the rows it leads to and cannot drift from them.

``proceed`` does the next step that needs no decision, in the name of the person who asks
and with their permissions as they are then:

- a draft brief is sent for review;
- an approved brief gets master content written (``mos.creative.production``: the
  copywriter, given the search to answer in the brief, and the Brand Guardian);
- approved master content gets its blog post written (``mos.creative.adaptation_production``);
- an approved blog post whose newest QA passed is drafted as a new page of the site
  (``mos.website.from_content``) and sent for review, so the change checks run;
- an approved page is queued to publish (``actions.execute``), through the Action Gateway
  like any change.

Every decision stays a person's, as for any content: approving the brief, the master
content, the blog post and the page, each by someone other than its writer. ``proceed``
never approves anything and is refused (409 ``waiting``) while a person has to decide.

Auto-live (backlog 6.9.3). Once a person approves the brief, the content or the blog post,
``after_approval`` does the steps that follow in the name of the person who started the
page (with their permissions as they are then), up to the page in review. When a page sent
for review (by it or by ``proceed``) passed its checks, the brand's autonomy level for
``website.publish_new_page`` (website_seo, website) is at least L2 and the SEO agent has an
active version delegated that action, the page is
asked to go live in the agent's name (``publishing.request_live``) without a person's
approval of the change: the gateway decides, in code. At L4 a new blog post whose checks
passed is routine and goes out; at L2 and L3 it waits for a person's approval in the
approvals queue; at L1, or without the agent, it waits in review for a person as any page.
The site's daily quota of trend pages is one of the page's checks (``trend_quota@1``): a
page over it fails them, waits (stage ``over_quota``), and is drafted again by ``proceed``
once the quota allows.

A live trend page whose trend faded and that got no clicks in the 28 days after it went
live (``faded``) is proposed for an update or ``noindex`` (stage ``faded``), for a person:
the product never changes a page's robots rules, and an update is a new site change.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.registry import registry as agent_registry
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.storage import ObjectStore
from mos.creative import adaptation_production, briefs, production
from mos.creative.models import (
    OPEN_PRODUCTION,
    AdaptationProduction,
    ChannelAdaptation,
    ContentBrief,
    ContentProduction,
    MasterContent,
)
from mos.governance import service as governance
from mos.iam import service as iam
from mos.opportunities import service as opportunities
from mos.opportunities.models import ContentOpportunity
from mos.planning import calendar
from mos.planning.models import CalendarEntry
from mos.research.models import TrendSignal
from mos.research.trends import sentence
from mos.tenancy.models import Brand
from mos.website import changes, from_content, page_numbers, publishing, sites
from mos.website.models import IN_FLIGHT, Site, SiteChange, TrendPage

CHANNEL: Final = "website"
FORMAT: Final = "blog_post"
DEFAULT_KPI: Final = "page_clicks"
CLICKS: Final = "page_clicks"
# The agent a trend page goes live in the name of, under the brand's autonomy setting.
AGENT: Final = "d7.seo_strategist"
LIVE_ACTION: Final = "website.publish_new_page"
# Lowest level at which a page is asked to go live without a person's approval of the
# change (L2 and L3 then wait for an approval in the approvals queue; L1 is advisory).
AUTO_FROM_LEVEL: Final = 2
QUOTA_CHECK: Final = "trend_quota"
MAX_LISTED: Final = 200
# A stage and what it waits for. "next" stages are what ``proceed`` does; the others wait
# for a person's decision or for a writer at work.
STAGES: Final = (
    "brief_draft",
    "brief_review",
    "brief_rejected",
    "content_to_write",
    "content_writing",
    "content_review",
    "post_to_write",
    "post_writing",
    "post_review",
    "page_to_draft",
    "page_draft",
    "page_review",
    "page_checks_failed",
    "over_quota",
    "page_rejected",
    "page_approved",
    "going_live",
    "live",
    "page_failed",
    "taken_down",
    "faded",
    "cancelled",
)
# Stages ``proceed`` moves on, each with what it does.
NEXT_STEPS: Final = {
    "brief_draft": "send the brief for review",
    "content_to_write": "have the content written",
    "post_to_write": "have the blog post written",
    "page_to_draft": "draft the page and send it for review",
    "page_draft": "send the page for review",
    "page_approved": "publish the page",
    "page_failed": "draft the page again and send it for review",
    "over_quota": "draft the page again and send it for review",
}
# What ``after_approval`` does by itself; publishing is asked separately (``_go_live``).
AUTO_STEPS: Final = ("content_to_write", "post_to_write", "page_to_draft", "page_draft")
_WAITING: Final = {
    "brief_review": "A person other than its writer approves or rejects the brief.",
    "brief_rejected": "The brief was rejected: write a new version of it.",
    "content_writing": "The writer is at work on the content.",
    "content_review": "A person other than its writer approves or rejects the content.",
    "post_writing": "The writer is at work on the blog post.",
    "post_review": "A person other than its writer approves or rejects the blog post.",
    "page_review": "A person other than its writer approves or rejects the page.",
    "page_checks_failed": "The page failed its checks: write a new version of the blog post.",
    "page_rejected": "The page was rejected: write a new version of the blog post.",
    "going_live": "The page is on its way to the site.",
    "live": "The page is live.",
    "taken_down": "The page was taken off the site.",
    "cancelled": "The calendar entry was cancelled.",
}


@dataclass(frozen=True)
class StartIn:
    site_id: UUID
    objective_id: UUID | None = None
    kpi_key: str = DEFAULT_KPI
    # Wall-clock time in the brand's time zone; None: the next full hour.
    planned_local: datetime | None = None
    audience_segment_id: UUID | None = None


@dataclass(frozen=True)
class Progress:
    page: TrendPage
    opportunity: ContentOpportunity
    stage: str
    # What ``proceed`` does now, or None while it waits (``waiting`` says on what).
    next_step: str | None
    waiting: str | None
    brief: ContentBrief | None = None
    production: ContentProduction | None = None
    master: MasterContent | None = None
    post_production: AdaptationProduction | None = None
    post: ChannelAdaptation | None = None
    change: SiteChange | None = None


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person makes a page from a trend")
    return ctx.user_id


def _needs(ctx: OrgContext, permission: str) -> None:
    if permission not in ctx.permissions:
        raise ProblemError(403, "forbidden", f"this step needs '{permission}'")


def _brand_access(ctx: OrgContext, brand_id: UUID) -> None:
    """The AI team works as the person who asked only while they may still work on the
    brand (an owner can narrow a member's brands after they asked)."""
    if ctx.brand_ids is not None and brand_id not in ctx.brand_ids:
        raise ProblemError(
            403,
            "brand_access_lost",
            "The person who asked no longer works on this brand, so the AI team waits"
            " for someone who does to carry on.",
        )


def _evidence(signal: TrendSignal) -> str:
    """The trend's numbers for the brief's notes, without its growth percentage: the brief's
    figure check allows a percentage only from an approved claim (``figures_from_claims``)."""
    if signal.kind == "rising":
        return (
            f"Search Console showed “{signal.term}” {signal.current_value} times from "
            f"{signal.current_start} to {signal.current_end}, against "
            f"{signal.previous_value} times the week before."
        )
    return sentence(signal)


def brief_values(opportunity: ContentOpportunity, signal: TrendSignal | None) -> dict[str, object]:
    """The first brief of a trend page, from the trend (see the module docstring)."""
    term = signal.term if signal is not None else opportunity.topic
    evidence = _evidence(signal) if signal is not None else ""
    notes = (
        f"A page for a trend in the site's own search numbers. {evidence}".strip() + "\n\n"
        f"Write it for people searching “{term}”: say what the page answers in the title and "
        "the first paragraph, then answer it. Every figure, price or promise needs an "
        "approved claim. Before it goes out, the page is checked against the site's own "
        "pages for repeats."
    )
    return {
        "topic": opportunity.topic,
        "key_messages": [f"Answers what people search for: “{term}”"[:300]],
        "notes": notes,
    }


async def _opportunity(
    session: AsyncSession, brand_id: UUID, opportunity_id: UUID
) -> ContentOpportunity:
    row = await session.scalar(
        select(ContentOpportunity)
        .where(ContentOpportunity.id == opportunity_id, ContentOpportunity.brand_id == brand_id)
        .with_for_update()
    )
    if row is None:
        raise not_found("opportunity")
    return row


async def _objective(session: AsyncSession, opportunity: ContentOpportunity) -> UUID:
    links = (await opportunities.links_of(session, [opportunity.id])).get(opportunity.id)
    if links is None or not links.objective_ids:
        raise ProblemError(
            422, "objective_needed", "the opportunity names no objective; give one for the page"
        )
    return links.objective_ids[0]


def _next_hour(brand: Brand) -> datetime:
    now = datetime.now(calendar.zone(brand)).replace(tzinfo=None)
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


async def start(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, opportunity_id: UUID, body: StartIn
) -> TrendPage:
    """Plans the page and drafts its brief (see the module docstring). One per opportunity
    (409 ``page_exists``)."""
    who = _person(ctx)
    _needs(ctx, "creative.write")
    opportunity = await _opportunity(session, brand_id, opportunity_id)
    if opportunity.kind != "trend" or opportunity.trend_signal_id is None:
        raise ProblemError(422, "not_a_trend", "only a trend opportunity becomes a trend page")
    existing = await session.scalar(
        select(TrendPage.id).where(TrendPage.opportunity_id == opportunity.id)
    )
    if existing is not None:
        raise ProblemError(
            409, "page_exists", "this trend already has a page", {"trend_page_id": str(existing)}
        )
    if opportunity.status not in ("new", "accepted"):
        raise ProblemError(
            409, f"opportunity_{opportunity.status}", f"the opportunity is {opportunity.status}"
        )
    site = await sites.get(session, brand_id, body.site_id)
    if site.status != "active":
        raise ProblemError(409, "site_archived", "the site is archived")
    _, website = await changes.cms(session, site)
    if "post" not in website.kinds:
        raise ProblemError(422, "no_blog", "the site's CMS takes no blog posts")
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    signal = await session.get(TrendSignal, opportunity.trend_signal_id)
    entry = await calendar.create(
        session,
        ctx,
        brand_id,
        calendar.Fields(
            topic=opportunity.topic,
            brief=None,
            objective_id=body.objective_id or await _objective(session, opportunity),
            kpi_key=body.kpi_key,
            campaign_id=None,
            pillar_key=None,
            audience_segment_id=body.audience_segment_id,
            opportunity_id=opportunity.id,
            channel=CHANNEL,
            format=FORMAT,
            planned_local=body.planned_local or _next_hour(brand),
        ),
        reason="A page for a trend",
    )
    if entry.data_realm == "demo" and site.data_realm != "demo":
        raise ProblemError(422, "realm_mismatch", "a page made on demo data goes to a demo site")
    now = datetime.now(UTC)
    if opportunity.status == "new":
        await opportunities.set_status(
            session, ctx, brand_id, opportunity.id, status="accepted", reason=None, now=now
        )
    await opportunities.set_status(
        session, ctx, brand_id, opportunity.id, status="planned", reason=None, now=now
    )
    page = TrendPage(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        opportunity_id=opportunity.id,
        site_id=site.id,
        calendar_entry_id=entry.id,
        started_by=who,
        data_realm=entry.data_realm,
    )
    session.add(page)
    await session.flush()
    brief = await briefs.create(
        session, ctx, brand_id, entry.id, values=brief_values(opportunity, signal)
    )
    await audit.record(
        session,
        ctx,
        "website.trend_page_started",
        "trend_page",
        page.id,
        {
            "brand_id": str(brand_id),
            "opportunity_id": str(opportunity.id),
            "site_id": str(site.id),
            "calendar_entry_id": str(entry.id),
            "brief_id": str(brief.id),
        },
    )
    return page


async def get(session: AsyncSession, brand_id: UUID, opportunity_id: UUID) -> TrendPage:
    row = await session.scalar(
        select(TrendPage).where(
            TrendPage.opportunity_id == opportunity_id, TrendPage.brand_id == brand_id
        )
    )
    if row is None:
        raise not_found("trend page")
    return row


async def listed(session: AsyncSession, brand_id: UUID) -> list[TrendPage]:
    rows = await session.scalars(
        select(TrendPage)
        .where(TrendPage.brand_id == brand_id)
        .order_by(TrendPage.created_at.desc(), TrendPage.id)
        .limit(MAX_LISTED)
    )
    return list(rows)


async def _newest_brief(session: AsyncSession, entry_id: UUID) -> ContentBrief | None:
    found: ContentBrief | None = await session.scalar(
        select(ContentBrief)
        .where(ContentBrief.calendar_entry_id == entry_id)
        .order_by(ContentBrief.version.desc())
        .limit(1)
    )
    return found


async def _newest_master(session: AsyncSession, brief_id: UUID) -> MasterContent | None:
    found: MasterContent | None = await session.scalar(
        select(MasterContent)
        .where(MasterContent.brief_id == brief_id)
        .order_by(MasterContent.version.desc())
        .limit(1)
    )
    return found


async def _newest_production(session: AsyncSession, brief_id: UUID) -> ContentProduction | None:
    found: ContentProduction | None = await session.scalar(
        select(ContentProduction)
        .where(ContentProduction.brief_id == brief_id)
        .order_by(ContentProduction.created_at.desc(), ContentProduction.id.desc())
        .limit(1)
    )
    return found


async def _newest_post(session: AsyncSession, master_id: UUID) -> ChannelAdaptation | None:
    found: ChannelAdaptation | None = await session.scalar(
        select(ChannelAdaptation)
        .where(
            ChannelAdaptation.master_content_id == master_id,
            ChannelAdaptation.channel == CHANNEL,
            ChannelAdaptation.format == FORMAT,
        )
        .order_by(ChannelAdaptation.version.desc())
        .limit(1)
    )
    return found


async def _newest_post_production(
    session: AsyncSession, master_id: UUID
) -> AdaptationProduction | None:
    found: AdaptationProduction | None = await session.scalar(
        select(AdaptationProduction)
        .where(AdaptationProduction.master_content_id == master_id)
        .order_by(AdaptationProduction.created_at.desc(), AdaptationProduction.id.desc())
        .limit(1)
    )
    return found


async def _newest_change(
    session: AsyncSession, page: TrendPage, post_id: UUID
) -> SiteChange | None:
    found: SiteChange | None = await session.scalar(
        select(SiteChange)
        .where(
            SiteChange.adaptation_id == post_id,
            SiteChange.site_id == page.site_id,
            SiteChange.status != "superseded",
        )
        .order_by(SiteChange.created_at.desc(), SiteChange.id.desc())
        .limit(1)
    )
    return found


def _change_stage(change: SiteChange | None) -> str:
    if change is None:
        return "page_to_draft"
    if change.status == "in_review":
        if change.qa is not None and change.qa.get("outcome") == "passed":
            return "page_review"
        failed = {
            c["check"] for c in (change.qa or {}).get("checks", []) if c["outcome"] == "failed"
        }
        return "over_quota" if failed == {QUOTA_CHECK} else "page_checks_failed"
    return {
        "draft": "page_draft",
        "approved": "page_approved",
        "rejected": "page_rejected",
        "published": "live",
        "failed": "page_failed",
        "rolled_back": "taken_down",
    }.get(change.status, "going_live" if change.status in IN_FLIGHT else "page_to_draft")


async def progress(session: AsyncSession, page: TrendPage) -> Progress:
    """Where the page is, read from the rows it leads to (see the module docstring)."""
    opportunity = await session.get(ContentOpportunity, page.opportunity_id)
    assert opportunity is not None  # noqa: S101 (foreign key)
    found: dict[str, object] = {}

    def at(stage: str, waiting: str | None = None) -> Progress:
        return Progress(
            page,
            opportunity,
            stage,
            NEXT_STEPS.get(stage),
            None if stage in NEXT_STEPS else (waiting or _WAITING[stage]),
            **found,  # type: ignore[arg-type]
        )

    entry = await session.get(CalendarEntry, page.calendar_entry_id)
    if entry is None or entry.status == "cancelled":
        return at("cancelled")
    brief = await _newest_brief(session, page.calendar_entry_id)
    found["brief"] = brief
    if brief is None or brief.status == "rejected":
        return at("brief_rejected")
    if brief.status != "approved":
        return at("brief_draft" if brief.status == "draft" else "brief_review")

    master = await _newest_master(session, brief.id)
    made = await _newest_production(session, brief.id)
    found |= {"master": master, "production": made}
    if made is not None and made.status in OPEN_PRODUCTION:
        return at("content_writing")
    if master is None or master.status in ("rejected", "superseded"):
        if made is not None and made.status == "failed":
            return at("content_to_write", made.reason)
        return at("content_to_write")
    if master.status == "draft":
        return at("content_writing")
    if master.status == "in_qa":
        return at("content_review")

    post = await _newest_post(session, master.id)
    post_made = await _newest_post_production(session, master.id)
    found |= {"post": post, "post_production": post_made}
    if post_made is not None and post_made.status in OPEN_PRODUCTION:
        return at("post_writing")
    if post is None or post.status in ("rejected", "superseded"):
        return at("post_to_write")
    if post.status == "draft":
        return at("post_writing")
    if post.status == "in_qa":
        return at("post_review")

    change = await _newest_change(session, page, post.id)
    found["change"] = change
    stage = _change_stage(change)
    if stage == "live" and change is not None:
        why = await faded(session, page, opportunity, change, datetime.now(UTC).date())
        if why is not None:
            return at("faded", why)
    return at(stage, change.reason if change is not None and stage == "going_live" else None)


async def faded(
    session: AsyncSession,
    page: TrendPage,
    opportunity: ContentOpportunity,
    change: SiteChange,
    today: date,
) -> str | None:
    """Why a live trend page is proposed for an update or ``noindex``, if it is (backlog
    6.9.3): its trend faded (no trend for the same search was found for a window ending
    after the page went live) and every Search Console account that reads the page counted
    no clicks in the 28 days after it went live. Clicks not read yet, or no account reading
    the page, are unknown, not zero: no proposal then."""
    site = await sites.get(session, page.brand_id, page.site_id)
    numbers = await page_numbers.numbers(session, site, change, today)
    if numbers.went_live_on is None or numbers.after is None:
        return None
    clicks = [
        value.value
        for account in numbers.accounts
        for kpi, value in zip(account.kpis, account.after, strict=True)
        if kpi.key == CLICKS
    ]
    if not clicks or any(c.status != "ok" or c.value is None for c in clicks):
        return None
    if any(Decimal(c.value) > 0 for c in clicks if c.value is not None):
        return None
    signal = await session.get(TrendSignal, opportunity.trend_signal_id)
    term = signal.term if signal is not None else opportunity.topic
    renewed = await session.scalar(
        select(TrendSignal.id)
        .where(
            TrendSignal.brand_id == page.brand_id,
            TrendSignal.term == term,
            TrendSignal.current_end > numbers.went_live_on,
        )
        .limit(1)
    )
    if renewed is not None:
        return None
    start, end = numbers.after
    return (
        f"The trend for “{term}” faded (not found again since the page went live on "
        f"{numbers.went_live_on}) and the page got no clicks from {start} to {end}. "
        "Rewrite it for what people search for now, or mark it noindex in the CMS."
    )


async def proceed(
    session: AsyncSession, ctx: OrgContext, store: ObjectStore, page: TrendPage
) -> Progress:
    """Does the next step that needs no decision (see the module docstring), as ``ctx``."""
    _person(ctx)
    _brand_access(ctx, page.brand_id)
    now = datetime.now(UTC)
    current = await progress(session, page)
    if current.next_step is None:
        raise ProblemError(409, "waiting", current.waiting or "nothing to do now")
    stage = current.stage
    site: Site | None = None
    if stage.startswith("page_") or stage == "over_quota":
        site = await sites.get(session, page.brand_id, page.site_id)
    if stage == "brief_draft":
        assert current.brief is not None  # noqa: S101 (its stage)
        await briefs.move(
            session, ctx, page.brand_id, current.brief.id, target="in_review", note=None, now=now
        )
    elif stage == "content_to_write":
        assert current.brief is not None  # noqa: S101 (its stage)
        await production.request(session, ctx, page.brand_id, current.brief.id)
    elif stage == "post_to_write":
        assert current.master is not None  # noqa: S101 (its stage)
        await adaptation_production.request(
            session,
            ctx,
            page.brand_id,
            current.master.id,
            [adaptation_production.TargetIn(CHANNEL, FORMAT)],
        )
    elif stage in ("page_to_draft", "page_failed", "page_draft", "over_quota"):
        assert site is not None  # noqa: S101 (its stage)
        assert current.post is not None  # noqa: S101 (its stage)
        _needs(ctx, "creative.write")
        change = current.change
        if stage != "page_draft" or change is None:
            change = await from_content.draft(session, ctx, site, current.post.id)
        await changes.submit(session, ctx, store, site, change.id)
        checked = await progress(session, page)
        if checked.stage == "page_review" and await _go_live(session, ctx, page, checked):
            await audit.record(
                session,
                ctx,
                "website.trend_page_sent_live",
                "trend_page",
                page.id,
                {"brand_id": str(page.brand_id), "site_change_id": str(change.id)},
            )
    elif stage == "page_approved":
        assert site is not None  # noqa: S101 (its stage)
        assert current.change is not None  # noqa: S101 (its stage)
        _needs(ctx, "actions.execute")
        await publishing.request_publish(
            session, ctx, site, current.change.id, f"trend-page:{page.id}:{current.change.id}"
        )
    await audit.record(
        session,
        ctx,
        "website.trend_page_proceeded",
        "trend_page",
        page.id,
        {"brand_id": str(page.brand_id), "stage": stage, "step": current.next_step},
    )
    return await progress(session, page)


def live_agent() -> str | None:
    """The SEO agent's active version, if it is delegated ``website.publish_new_page``."""
    agents = agent_registry()
    definition = agents.get(AGENT)
    if definition is None or LIVE_ACTION not in agents.delegated(definition.ref):
        return None
    return definition.ref


async def _go_live(
    session: AsyncSession, ctx: OrgContext, page: TrendPage, current: Progress
) -> bool:
    """Asks for a page in review whose checks passed to go live in the agent's name, when
    the brand's level allows it and the agent is there (see the module docstring)."""
    agent = live_agent()
    if agent is None or current.change is None:
        return False
    level = await governance.resolve_autonomy(
        session, page.brand_id, publishing.DEPARTMENT, publishing.CHANNEL, LIVE_ACTION
    )
    if level < AUTO_FROM_LEVEL:
        return False
    site = await sites.get(session, page.brand_id, page.site_id)
    await publishing.request_live(
        session,
        ctx,
        site,
        current.change.id,
        agent_ref=agent,
        starter=page.started_by,
        idempotency_key=f"trend-page:{page.id}:{current.change.id}:live",
    )
    return True


async def after_approval(
    session: AsyncSession, store: ObjectStore, brand_id: UUID, calendar_entry_id: UUID
) -> Progress | None:
    """After a person approved a brief, content or blog post of this entry: when it plans a
    trend page, the steps that follow, as its starter (see the module docstring). Done in a
    savepoint, so the approval stands when a step is refused; the refusal is audited
    (``website.trend_page_held``) and the page waits for ``proceed``."""
    page = await session.scalar(
        select(TrendPage).where(
            TrendPage.calendar_entry_id == calendar_entry_id, TrendPage.brand_id == brand_id
        )
    )
    if page is None:
        return None
    ctx = OrgContext(page.organization_id, "system", None)
    try:
        async with session.begin_nested():
            starter = await iam.context_for(session, page.organization_id, page.started_by)
            current = await progress(session, page)
            while current.stage in AUTO_STEPS:
                current = await proceed(session, starter, store, page)
    except ProblemError as exc:
        await audit.record(
            session,
            ctx,
            "website.trend_page_held",
            "trend_page",
            page.id,
            {"brand_id": str(brand_id), "code": exc.code, "reason": exc.title[:300]},
        )
    return await progress(session, page)
