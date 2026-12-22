"""Titles and descriptions proposed by the SEO strategist (backlog 6.3.4): the pages and the
evidence about them are kept when a person asks, the agent's proposals are checked, and a
person accepts one into a site change draft, never onto the site. A scripted model stands in
for the agent's model; the fake web from test_research_fetch for the site the audit reads."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.agents.contracts import SeoProposals, SeoRequest
from mos.agents.definition import AgentDefinition
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, seo_suggestion
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import SeoSuggestionReport, SeoSuggestionRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import SeoSuggestionWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.research import capture as captures
from mos.research import site as site_reads
from mos.website import audit as site_audits
from mos.website import seo
from mos.website.models import SeoSuggestion
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_publications import connect
from tests.test_reply_workflow import settings, temporal_client  # noqa: F401 (fixtures)
from tests.test_research_fetch import FakeWeb
from tests.test_site_publishing import site_at

INPUT = re.compile(r'<input contract="website.seo_request@1">\n(.*)\n</input>', re.S)
HTML = "text/html; charset=utf-8"
# The pages of a WordPress twin's site (simulated/website.py), as its public address shows
# them: a title and no description. The about page links to a page that is gone.
PAGES = {
    "/": "Home",
    "/about": "About us",
    "/flights-to-goa": "Flights to Goa",
    "/blog/monsoon-getaways": "Five monsoon getaways",
}


class Strategist:
    """Proposes a description for the first three pages it is given, citing each page's
    first evidence; the second one names a year that nothing given states."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        proposals = []
        for n, page in enumerate(given["pages"][:3]):
            text = f"Everything about {page['path'].strip('/') or 'home'}, planned for you."
            if n == 1:
                text = "Families have planned trips with us since 2012."
            proposals.append(
                {
                    "page_ref": page["ref"],
                    "fields": [{"name": "meta_description", "value": text}],
                    "evidence": [page["evidence"][0]["ref"]],
                    "rationale": "The page has no description.",
                    "confidence": "medium",
                }
            )
        answer = {
            "proposals": proposals,
            "gaps": ["No query data per page."],
            "confidence": "medium",
        }
        return done(json.dumps(answer))


def strategists(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "website_seo" / "d7.seo_strategist.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_strategist(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the SEO strategist active."""
    real = [d for d in registry.registry().versions() if d.id != seo.AGENT]
    agents = registry.Registry(real + strategists())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


def services(provider: Strategist) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


def html(title: str, links: tuple[str, ...] = ()) -> bytes:
    body = "".join(f'<a href="{href}">a link</a>' for href in links)
    return (
        f"<html><head><title>{title}</title></head><body><p>Text.</p>{body}</body></html>".encode()
    )


def public_site(host: str) -> FakeWeb:
    web = FakeWeb()
    web.site(host, robots=f"User-agent: *\nSitemap: https://{host}/sitemap.xml\n")
    listed = [*PAGES, "/team-2019"]
    urls = "".join(f"<url><loc>https://{host}{p}</loc></url>" for p in listed)
    web.text(
        host,
        "/sitemap.xml",
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
        "application/xml",
    )
    for path, title in PAGES.items():
        links = ("/team-2019",) if path == "/about" else ()
        web.text(host, path, html(title, links), HTML)
    return web


async def audited(t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any]) -> None:
    """What the SiteRead and SiteAudit workflows do, without Temporal."""
    read = await queued(
        t, "owner", "/research/site-reads", {"domain": site["domain"], "confirm": True}
    )
    org, read_id = UUID(t.org), UUID(read["id"])
    fetcher = public_site(site["domain"]).fetcher()
    for capture_id in await site_reads.discover(test_db.app_maker, fetcher, org, read_id, store):
        await captures.capture(test_db.app_maker, store, fetcher, org, capture_id)
    await site_reads.finish(test_db.app_maker, org, read_id)
    assert await site_audits.audit_read(test_db.app_maker, store, org, read_id) is not None


async def searched(t: Team, site: dict[str, Any]) -> dict[str, Any]:
    """A Search Console twin for the site's domain, linked to the site, reading the Goa page
    for the 28 days the proposals look at."""
    search = await connect(t, "simulated_search_console", site["domain"])
    linked = {"account_ids": [search["id"]]}
    await t.made("owner", "PUT", f"/sites/{site['id']}/page-accounts", linked)
    pages = {"urls": [f"https://{site['domain']}/flights-to-goa"]}
    await t.made("owner", "PUT", f"/integrations/{search['id']}/pages", pages)
    end = datetime.now(UTC).date() - timedelta(days=seo.SEARCH_LAG_DAYS)
    window = {
        "resource": "page_search",
        "window_start": (end - timedelta(days=27)).isoformat(),
        "window_end": end.isoformat(),
    }
    await t.made("owner", "POST", f"/integrations/{search['id']}/sync", window)
    return search


async def ready(t: Team, test_db: DbHandles, store: S3ObjectStore) -> dict[str, Any]:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    await audited(t, test_db, store, site)
    await searched(t, site)
    return site


async def queued(t: Team, who: str, path: str, body: Any) -> dict[str, Any]:
    r = await t.call(who, "POST", path, body)
    assert r.status_code == 202, r.text
    out: dict[str, Any] = r.json()
    return out


async def rows(t: Team, path: str) -> list[dict[str, Any]]:
    r = await t.call("viewer", "GET", path)
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


def base(site: dict[str, Any]) -> str:
    return f"/sites/{site['id']}/seo-suggestions"


async def answered(
    t: Team, test_db: DbHandles, suggestion_id: str, provider: Strategist
) -> tuple[str, str | None]:
    """The workflow's steps, without Temporal."""
    ctx = system(t)
    request = SeoSuggestionRequest(org_id=UUID(t.org), suggestion_id=UUID(suggestion_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await seo_suggestion.prepare(session, ctx, request, f"test/{uuid4()}")
    if step.next == "done":
        return step.status, step.reason
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session, ctx, services(provider), step.task_id, final_attempt=True
        )
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await seo_suggestion.record(session, ctx, request, step.task_id)
    return step.status, step.reason


# --- the agent's output checks ---------------------------------------------------------------


def test_proposals_are_for_the_pages_and_fields_given_within_limits() -> None:
    given = SeoRequest.model_validate(
        {
            "brand_name": "Skyline",
            "language": "en-IN",
            "site": "https://skyline.example",
            "pages": [
                {
                    "ref": "1",
                    "path": "/goa",
                    "kind": "page",
                    "fields": [
                        {"name": "title", "value": "Goa from ₹4,999", "limit": 20},
                        {"name": "meta_description", "value": "", "limit": 160},
                    ],
                    "evidence": [{"ref": "issue:a", "kind": "audit_issue", "text": "Missing"}],
                },
                {
                    "ref": "2",
                    "path": "/about",
                    "kind": "page",
                    "fields": [{"name": "title", "value": "About", "limit": 70}],
                },
            ],
            "site_evidence": [{"ref": "query:1", "kind": "query", "text": "goa trips: 900 clicks"}],
        }
    )

    def proposal(ref: str, fields: list[dict[str, str]], evidence: list[str]) -> dict[str, Any]:
        return {
            "page_ref": ref,
            "fields": fields,
            "evidence": evidence,
            "rationale": "It had 900 clicks and 4 stars.",
            "confidence": "low",
        }

    output = SeoProposals.model_validate(
        {
            "proposals": [
                proposal(
                    "1",
                    [
                        {"name": "title", "value": "Goa holidays, 20% off"},
                        {"name": "title", "value": "Again"},
                        {"name": "body", "value": "New body"},
                        {"name": "meta_description", "value": "   "},
                    ],
                    ["issue:a", "issue:a", "vitals:x"],
                ),
                proposal("1", [{"name": "title", "value": "Twice"}], ["issue:a"]),
                proposal("9", [{"name": "title", "value": "Unknown"}], ["query:1"]),
                proposal(
                    "2",
                    [{"name": "title", "value": "About  "}],
                    ["query:1"],
                ),
            ],
            "confidence": "low",
        }
    )
    found = [
        (i.code, i.severity, i.path, i.detail)
        for i in validate("website.seo_proposals@1", output, given)
    ]
    assert found == [
        ("duplicate_page", "block", "proposals[1]", "1"),
        ("unknown_page", "block", "proposals[2]", "9"),
        ("duplicate_evidence", "block", "proposals[0].evidence[1]", "issue:a"),
        ("unknown_evidence", "block", "proposals[0].evidence[2]", "vitals:x"),
        ("too_long", "block", "proposals[0].fields[0]", "21 > 20"),
        ("duplicate_field", "block", "proposals[0].fields[1]", "title"),
        ("field_not_writable", "block", "proposals[0].fields[2]", "body"),
        ("empty_value", "block", "proposals[0].fields[3]", "meta_description"),
        # 900 is in the evidence it may cite; 4 is in nothing given.
        ("unsupported_number", "flag", "proposals[0].rationale", "4"),
        ("unchanged", "block", "proposals[3].fields[0]", "title"),
        ("unsupported_number", "flag", "proposals[3].rationale", "4"),
    ]
    fits = SeoProposals.model_validate(
        {
            "proposals": [
                proposal("1", [{"name": "title", "value": "Goa, 20% off"}], ["issue:a"]),
                proposal(
                    "2", [{"name": "title", "value": "About Skyline since 2012"}], ["query:1"]
                ),
            ],
            "confidence": "low",
        }
    )
    found = [
        (i.code, i.severity, i.path, i.detail)
        for i in validate("website.seo_proposals@1", fits, given)
    ]
    # A discount the page does not state is a claim nobody checked.
    assert found == [
        ("unsupported_figure", "block", "proposals[0].fields[0].value", "20%"),
        ("unsupported_number", "flag", "proposals[0].rationale", "4"),
        ("unsupported_number", "flag", "proposals[1].fields[0].value", "2012"),
        ("unsupported_number", "flag", "proposals[1].rationale", "4"),
    ]


def test_the_agent_is_active_with_an_eval_set() -> None:
    from mos.agents import evaluation

    definition = next(d for d in registry.registry().versions() if d.id == seo.AGENT)
    assert (definition.status, definition.department) == ("active", "website_seo")
    assert definition.tools_allowed == ("guidelines.read",)
    cases = evaluation.eval_sets()[seo.AGENT].cases
    assert len(cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in cases)


# --- asking, proposing, deciding ---------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.usefixtures("active_strategist")
async def test_proposals_answer_the_evidence_and_become_site_change_drafts(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await ready(t, test_db, s3_store)
    assert (await t.call("viewer", "POST", base(site), {})).status_code == 403
    asked = await queued(t, "marketer", base(site), {})
    assert asked["status"] == "requested"
    # Pages with title or description issues first, then the ones Search Console reads; never
    # a protected page (the cart, checkout and account pages).
    pages = asked["pages"]
    assert [p["path"] for p in pages] == [
        "/flights-to-goa",
        "/about",
        "/",
        "/blog/monsoon-getaways",
    ]
    goa, about = pages[0], pages[1]
    assert [f["name"] for f in goa["fields"]] == [
        "title",
        "meta_title",
        "meta_description",
        "excerpt",
    ]
    assert {f["name"]: (f["value"], f["limit"]) for f in goa["fields"]}["title"] == (
        "Flights to Goa",
        70,
    )
    # The audit's open issues, most severe first, then the page's numbers.
    assert [e["kind"] for e in goa["evidence"]] == ["audit_issue", "audit_issue", "search"]
    assert goa["evidence"][0]["text"] == (
        "Missing description (medium): The page has no meta description."
    )
    numbers = goa["evidence"][2]["text"]
    assert numbers.startswith(f"Numbers from {site['domain']}, 28 days from ")
    assert "Click rate from Google to a page: " in numbers
    # Days as words, as the page shows them, and one full stop at the end.
    assert re.search(
        r"28 days from \d{1,2} [A-Z][a-z]{2} \d{4} to \d{1,2} [A-Z][a-z]{2} \d{4}: ", numbers
    )
    assert ".)." not in numbers
    assert [e["kind"] for e in about["evidence"]] == ["audit_issue"] * 3
    assert about["evidence"][0]["text"].startswith("Broken link (high): The page links to")

    provider = Strategist()
    assert await answered(t, test_db, asked["id"], provider) == ("answered", None)
    assert provider.inputs[0]["pages"] == pages
    shown = await t.made("viewer", "GET", f"{base(site)}/{asked['id']}", None)
    assert (shown["status"], shown["confidence"], shown["gaps"]) == (
        "answered",
        "medium",
        ["No query data per page."],
    )
    first, second, _ = shown["proposals"]
    assert (first["path"], first["status"], first["warnings"], first["issues"]) == (
        "/flights-to-goa",
        "pending",
        [],
        [],
    )
    assert first["fields"] == [
        {
            "name": "meta_description",
            "value": "Everything about flights-to-goa, planned for you.",
            "before": "",
        }
    ]
    # A year nothing given states is flagged for the person who decides.
    assert second["warnings"] == ["unsupported_number: 2012"]

    # Accepting drafts a site change in the person's name; nothing goes to the site.
    url = f"{base(site)}/{asked['id']}/proposals"
    accepted = await t.made("marketer", "POST", f"{url}/0/accept", None)
    change = accepted["change"]
    assert (change["status"], change["kind"], change["path"]) == (
        "draft",
        "update",
        "/flights-to-goa",
    )
    assert change["fields"]["meta_description"] == first["fields"][0]["value"]
    assert change["fields"]["title"] == "Flights to Goa"
    assert accepted["suggestion"]["proposals"][0]["change_id"] == change["id"]
    again = await t.call("marketer", "POST", f"{url}/0/accept")
    assert problem(again) == (409, "already_decided")
    rejected = await t.made("marketer", "POST", f"{url}/1/reject", {"note": "We started in 2014."})
    assert (rejected["proposals"][1]["status"], rejected["proposals"][1]["note"]) == (
        "rejected",
        "We started in 2014.",
    )
    assert (await t.call("viewer", "POST", f"{url}/2/reject", {})).status_code == 403
    assert problem(await t.call("marketer", "POST", f"{url}/7/accept")) == (404, "not_found")

    # A page that reads differently now than when the agent was asked is not drafted.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(SeoSuggestion, UUID(asked["id"]))
        assert row is not None
        moved = [dict(p) for p in row.proposals]
        moved[2]["fields"] = [{**moved[2]["fields"][0], "before": "An older description"}]
        row.proposals = moved
    changed = await t.call("marketer", "POST", f"{url}/2/accept")
    assert problem(changed) == (409, "page_changed")
    drafts = await rows(t, f"/sites/{site['id']}/changes")
    assert [c["id"] for c in drafts] == [change["id"]]

    async with tenant_session(system(t), test_db.app_maker) as session:
        audited_rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_id == UUID(asked["id"]))
            .order_by(AuditEvent.seq)
        )
        actions = [e.action for e in audited_rows]
    assert actions == [
        "website.seo_requested",
        "website.seo_analysing",
        "website.seo_answered",
        "website.seo_proposal_accepted",
        "website.seo_proposal_rejected",
    ]
    assert [s["id"] for s in await rows(t, base(site))] == [asked["id"]]


@pytest.mark.integration
@pytest.mark.usefixtures("active_strategist")
async def test_the_person_may_choose_the_pages(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await ready(t, test_db, s3_store)
    refs = {p["path"]: p["ref"] for p in await rows(t, f"/sites/{site['id']}/pages")}
    chosen = await queued(t, "marketer", base(site), {"page_refs": [refs["/about"]]})
    assert [p["path"] for p in chosen["pages"]] == ["/about"]
    cart = await t.call("marketer", "POST", base(site), {"page_refs": [refs["/cart"]]})
    assert problem(cart) == (422, "page_not_changeable")
    # Two requests wait at once at most.
    await queued(t, "marketer", base(site), {})
    assert problem(await t.call("marketer", "POST", base(site), {})) == (409, "too_many_requests")


@pytest.mark.integration
async def test_without_evidence_or_an_active_agent_nothing_is_proposed(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = await site_at(t, f"wp-{uuid4().hex[:8]}")
    assert problem(await t.call("marketer", "POST", base(bare), {})) == (422, "no_evidence")
    blog = {"name": "Blog", "base_url": f"https://blog-{uuid4().hex[:6]}.example"}
    assisted = await t.made("owner", "POST", "/sites", blog)
    assert problem(await t.call("marketer", "POST", base(assisted), {})) == (409, "assisted_site")

    # Without an active SEO strategist the request fails, saying so.
    real = [d for d in registry.registry().versions() if d.id != seo.AGENT]
    agents = registry.Registry(real + strategists(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    site = await ready(t, test_db, s3_store)
    asked = await queued(t, "marketer", base(site), {})
    status, reason = await answered(t, test_db, asked["id"], Strategist())
    assert (status, reason) == ("failed", seo_suggestion.NO_AGENT)
    shown = await t.made("viewer", "GET", f"{base(site)}/{asked['id']}", None)
    assert (shown["status"], shown["proposals"]) == ("failed", [])


@pytest.mark.integration
async def test_other_organizations_see_no_proposals(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await ready(t, test_db, s3_store)
    asked = await queued(t, "marketer", base(site), {})
    other = await team(client, test_db)
    mine = f"/sites/{site['id']}/seo-suggestions"
    assert problem(await other.call("viewer", "GET", mine)) == (404, "not_found")
    assert problem(await other.call("viewer", "GET", f"{mine}/{asked['id']}")) == (404, "not_found")
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await session.get(SeoSuggestion, UUID(asked["id"])) is None


@pytest.mark.temporal
@pytest.mark.usefixtures("active_strategist")
async def test_the_relay_starts_the_proposals_and_they_wait_for_people(
    temporal_client: Client,  # noqa: F811
    settings: Settings,  # noqa: F811
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    site = await ready(t, test_db, s3_store)
    await drain(relay_maker)
    asked = await queued(t, "marketer", base(site), {})
    request = SeoSuggestionRequest(org_id=UUID(t.org), suggestion_id=UUID(asked["id"]))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(Strategist()),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    agents = build_worker(temporal_client, settings, "agents", deps)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                SeoSuggestionWorkflow.run, request.workflow_id
            )
            report: SeoSuggestionReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert (report.status, report.reason) == ("answered", None)
    shown = await t.made("viewer", "GET", f"{base(site)}/{asked['id']}", None)
    assert [p["status"] for p in shown["proposals"]] == ["pending"] * 3
    # Nothing was drafted: a person accepts a proposal.
    assert await rows(t, f"/sites/{site['id']}/changes") == []
