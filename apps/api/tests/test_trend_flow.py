"""From trend to page (backlog 6.9.2): a trend opportunity becomes a brief, master content, a
blog post and a new page of a site, through the steps any content takes. Going on does the
next step that needs no decision, as the person asking; every decision stays a person's.
Auto-live (6.9.3): after each approval the steps that follow are done in the name of the
person who started the page, and a page in review whose checks passed is asked to go live
in the SEO agent's name: at L4 it goes out, at L3 it waits for an approval, at L1 it waits
in review; a page over the daily quota waits."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select, text, update

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative.models import AdaptationProduction, ContentProduction
from mos.governance.models import ActionRequest
from mos.iam.permissions import permissions_for
from mos.measurement.models import MetricObservation
from mos.research.models import TrendSignal
from mos.website import checks, publishing, trend_flow
from mos.website.models import SiteChange
from tests.conftest import DbHandles
from tests.helpers import make_client, set_level, user_id_of
from tests.test_calendar import Team, problem, team
from tests.test_change_numbers import went_live
from tests.test_channel_adaptations import adapt
from tests.test_channel_adaptations import move as move_post
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written
from tests.test_publications import connect
from tests.test_search_query_reports import synced
from tests.test_site_publishing import send, site_at
from tests.test_trend_pages import outcomes, site_read, trend_opportunities
from tests.test_trends import weeks

pytestmark = pytest.mark.integration

TEXT = (
    "Flying to Kedarnath by helicopter takes eight minutes from the valley. This guide covers "
    "which helipads run in May and where to stay the night before."
)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def trend_opportunity(t: Team, test_db: DbHandles, store: S3ObjectStore) -> dict[str, Any]:
    """The emerging kedarnath search made into an opportunity."""
    await synced(test_db, store, {"org": t.org, "brand": t.brand}, weeks())
    found = await t.made("owner", "POST", "/trends/detect", {})
    trend = next(x for x in found["created"] if x["term"] == "kedarnath helicopter booking")
    return await t.made("owner", "POST", f"/trends/{trend['id']}/opportunity", {"relevance": "0.9"})


async def proceed(t: Team, opportunity: dict[str, Any], who: str = "marketer") -> Any:
    return await t.call(who, "POST", f"/opportunities/{opportunity['id']}/trend-page/proceed")


async def stage_after(t: Team, opportunity: dict[str, Any], who: str = "marketer") -> str:
    r = await proceed(t, opportunity, who)
    assert r.status_code == 200, r.text
    stage: str = r.json()["stage"]
    return stage


async def shown(t: Team, opportunity: dict[str, Any]) -> dict[str, Any]:
    return await t.made("viewer", "GET", f"/opportunities/{opportunity['id']}/trend-page", None)


async def finish_production(test_db: DbHandles, t: Team, model: Any, row_id: str) -> None:
    """The writer's workflow is not run here: the production stops and a person writes."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.scalar(select(model).where(model.id == UUID(row_id)))
        assert row is not None
        assert row.status == "requested"
        row.status, row.reason = "failed", "Written by a person in this test."
        row.finished_at = datetime.now(UTC)


async def flow(
    t: Team,
    test_db: DbHandles,
    opportunity: dict[str, Any],
    site: dict[str, Any],
    text: str = TEXT,
    title: str = "Kedarnath by helicopter",
) -> dict[str, Any]:
    """Starts the page and takes it through every person's decision up to the blog post's
    approval; the steps in between happen by themselves. Returns the page then."""
    path = f"/opportunities/{opportunity['id']}/trend-page"
    page = await t.made(
        "marketer", "POST", path, {"site_id": site["id"], "objective_id": t.objective}
    )
    assert await stage_after(t, opportunity) == "brief_review"
    approved = await move_brief(t, "approver", {"id": page["brief_id"]}, "approved")
    assert approved.status_code == 200, approved.text
    # Approved: the content is asked for at once, in the starter's name.
    now = await shown(t, opportunity)
    assert now["stage"] == "content_writing"
    await finish_production(test_db, t, ContentProduction, now["production_id"])
    master = await written(t, approved.json())
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    assert (await move_master(t, "approver", master, "approved")).status_code == 200
    now = await shown(t, opportunity)
    assert now["stage"] == "post_writing"
    await finish_production(test_db, t, AdaptationProduction, now["post_production_id"])
    return await post(t, opportunity, master, text, title)


async def post(
    t: Team, opportunity: dict[str, Any], master: dict[str, Any], text: str, title: str
) -> dict[str, Any]:
    """A blog post version written, checked and approved; what follows happens by itself."""
    copy = {"title": title, "description": text[:150], "text": text}
    r = await adapt(t, master, channel="website", format="blog_post", copy=copy)
    assert r.status_code == 201, r.text
    assert (await move_post(t, "marketer", r.json(), "in_qa")).status_code == 200
    assert (await shown(t, opportunity))["stage"] == "post_review"
    assert (await move_post(t, "approver", r.json(), "approved")).status_code == 200
    return {**await shown(t, opportunity), "master": master}


async def change_of(t: Team, site: dict[str, Any], page: dict[str, Any]) -> dict[str, Any]:
    return await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{page['site_change_id']}", None
    )


async def read_site(
    t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any]
) -> None:
    other = f"https://{site['domain']}/blog/goa"
    await site_read(t, test_db, store, site["domain"], {other: "Goa beaches in the winter."})


async def owner_ctx(t: Team) -> OrgContext:
    owner = await user_id_of(t.client, t.subs["owner"])
    return OrgContext(
        UUID(t.org),
        "user",
        owner,
        user_id=owner,
        role="owner",
        permissions=permissions_for("owner"),
    )


async def level(t: Team, test_db: DbHandles, n: int) -> None:
    ctx = await owner_ctx(t)
    async with tenant_session(ctx, test_db.app_maker) as s:
        await set_level(s, ctx, n, department="website_seo")


@pytest.fixture
def seo_agent(monkeypatch: pytest.MonkeyPatch) -> str:
    """The real definitions, with the SEO agent's version 2 (delegated
    ``website.publish_new_page``) active as its live eval would make it."""
    source = registry.DEFINITIONS_DIR / "website_seo" / "d7.seo_strategist.v2.yaml"
    v2 = AgentDefinition.model_validate({**yaml.safe_load(source.read_text()), "status": "active"})
    real = [d for d in registry.registry().versions() if d.id != trend_flow.AGENT]
    agents = registry.Registry([*real, v2])
    monkeypatch.setattr(trend_flow, "agent_registry", lambda: agents)
    monkeypatch.setattr(publishing, "agent_registry", lambda: agents)
    return v2.ref


async def requests_of(t: Team, test_db: DbHandles, change_id: str) -> list[ActionRequest]:
    """The gateway requests of a change's attempts, oldest first."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        change = await s.get(SiteChange, UUID(change_id))
        assert change is not None
        rows = await s.scalars(
            select(ActionRequest)
            .where(ActionRequest.idempotency_key.like(f"site-change:{change_id}:%"))
            .order_by(ActionRequest.created_at)
        )
        # The attempts' own requests, not the follow-ups after publishing.
        return [r for r in rows if r.idempotency_key.rsplit(":", 1)[-1].isdigit()]


async def test_a_trend_becomes_a_live_page_step_by_step(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    opportunity = await trend_opportunity(t, test_db, s3_store)
    start = {"site_id": site["id"], "objective_id": t.objective}
    path = f"/opportunities/{opportunity['id']}/trend-page"
    assert (await t.call("viewer", "POST", path, start)).status_code == 403
    assert (await t.call("approver", "POST", path, start)).status_code == 403
    page = await t.made("marketer", "POST", path, start)
    assert (page["stage"], page["next_step"], page["topic"]) == (
        "brief_draft",
        "send the brief for review",
        "kedarnath helicopter booking",
    )
    assert page["evidence"] == opportunity["description"]
    assert page["site_id"] == site["id"]
    assert problem(await t.call("marketer", "POST", path, start)) == (409, "page_exists")
    entry = await t.made("viewer", "GET", f"/calendar-entries/{page['calendar_entry_id']}", None)
    assert (entry["channel"], entry["format"], entry["opportunity_id"], entry["kpi_key"]) == (
        "website",
        "blog_post",
        opportunity["id"],
        "page_clicks",
    )
    planned = await t.made("viewer", "GET", f"/opportunities/{opportunity['id']}", None)
    assert planned["status"] == "planned"
    brief = await t.made("viewer", "GET", f"/briefs/{page['brief_id']}", None)
    assert brief["key_messages"] == [
        "Answers what people search for: “kedarnath helicopter booking”"
    ]
    assert opportunity["description"] in brief["notes"]

    # The brief goes for review; another person decides; then content is asked for by
    # itself, in the starter's name.
    assert await stage_after(t, opportunity) == "brief_review"
    assert problem(await proceed(t, opportunity)) == (409, "waiting")
    approved = await move_brief(t, "approver", {"id": page["brief_id"]}, "approved")
    assert approved.status_code == 200, approved.text
    now = await shown(t, opportunity)
    assert now["stage"] == "content_writing"
    assert problem(await proceed(t, opportunity)) == (409, "waiting")
    # The writer stopped: going on asks again.
    await finish_production(test_db, t, ContentProduction, now["production_id"])
    assert (await shown(t, opportunity))["stage"] == "content_to_write"
    assert await stage_after(t, opportunity) == "content_writing"
    await finish_production(
        test_db, t, ContentProduction, (await shown(t, opportunity))["production_id"]
    )
    master = await written(t, approved.json())
    assert (await shown(t, opportunity))["stage"] == "content_writing"
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    assert (await shown(t, opportunity))["stage"] == "content_review"
    assert (await move_master(t, "approver", master, "approved")).status_code == 200

    # The blog post is asked for by itself, then written and approved; the page is then
    # drafted and sent for review by itself. Its checks run, the trend page's too: the site
    # was not read, so repeats cannot be ruled out.
    now = await shown(t, opportunity)
    assert now["stage"] == "post_writing"
    await finish_production(test_db, t, AdaptationProduction, now["post_production_id"])
    unread = await post(t, opportunity, master, TEXT, "Kedarnath by helicopter")
    assert unread["stage"] == "page_checks_failed"
    assert outcomes(await change_of(t, site, unread))["not_near_duplicate"][0] == "failed"
    assert problem(await proceed(t, opportunity)) == (409, "waiting")

    await read_site(t, test_db, s3_store, site)
    page = await post(t, opportunity, master, TEXT, "Kedarnath by helicopter")
    # At L1 the page waits in review for a person.
    assert (page["stage"], page["site_change_status"], page["path"]) == (
        "page_review",
        "in_review",
        "/blog/kedarnath-by-helicopter",
    )
    checked = await change_of(t, site, page)
    assert {k: v[0] for k, v in outcomes(checked).items()} == {
        "not_near_duplicate": "passed",
        "not_cannibalizing": "passed",
        "trend_quota": "passed",
    }
    decided = await t.call(
        "approver",
        "POST",
        f"/sites/{site['id']}/changes/{page['site_change_id']}/decision",
        {"decision": "approved"},
    )
    assert decided.status_code == 200, decided.text

    # Publishing needs actions.execute and goes through the gateway like any change.
    assert problem(await proceed(t, opportunity, "approver"))[0] == 403
    assert await stage_after(t, opportunity) == "going_live"
    assert await send(t, test_db, s3_store, page["site_change_id"]) == "published"
    live = await shown(t, opportunity)
    assert live["stage"] == "live"
    assert live["url"] == f"{site['base_url']}/blog/kedarnath-by-helicopter"
    assert live["verified_at"] is not None
    listed = (await t.call("viewer", "GET", "/trend-pages")).json()
    assert [(p["id"], p["stage"]) for p in listed] == [(live["id"], "live")]
    asked = await requests_of(t, test_db, page["site_change_id"])
    assert [(r.requester_type, r.decision) for r in asked] == [("user", "allow")]


async def test_at_l4_a_page_in_quota_goes_live_and_the_next_one_waits(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    seo_agent: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # One trend page a day here, and the goa page (position 8.0) not on page one.
    monkeypatch.setattr(checks, "TREND_QUOTA", 1)
    monkeypatch.setattr(checks, "PAGE_ONE", Decimal(5))
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    await read_site(t, test_db, s3_store, site)
    found = await trend_opportunities(t, test_db, s3_store)
    await level(t, test_db, 4)

    # In quota: asked in the agent's name and allowed as routine; no person approved it.
    page = await flow(t, test_db, found["kedarnath"]["opportunity"], site)
    assert page["stage"] == "going_live"
    change = await change_of(t, site, page)
    assert (change["status"], change["decided_by"]) == ("queued", None)
    assert await send(t, test_db, s3_store, page["site_change_id"]) == "published"
    assert (await shown(t, found["kedarnath"]["opportunity"]))["stage"] == "live"
    asked = await requests_of(t, test_db, page["site_change_id"])
    assert [(r.requester_type, r.requester_ref, r.decision) for r in asked] == [
        ("agent", seo_agent, "allow")
    ]

    # The next one is over the quota: it waits and nothing is asked.
    goa = found["goa"]["opportunity"]
    over = await flow(t, test_db, goa, site, "Goa in the rain, beach by beach.", "Goa in July")
    assert over["stage"] == "over_quota"
    assert over["next_step"] == "draft the page again and send it for review"
    assert await requests_of(t, test_db, over["site_change_id"]) == []
    # Once the quota allows, going on drafts it again and it goes live.
    monkeypatch.setattr(checks, "TREND_QUOTA", 2)
    assert await stage_after(t, goa) == "going_live"
    again = await shown(t, goa)
    assert again["site_change_id"] != over["site_change_id"]
    assert await send(t, test_db, s3_store, again["site_change_id"]) == "published"


async def test_below_l4_a_trend_page_waits_for_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, seo_agent: str
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    await read_site(t, test_db, s3_store, site)
    found = await trend_opportunities(t, test_db, s3_store)
    await level(t, test_db, 3)
    page = await flow(t, test_db, found["kedarnath"]["opportunity"], site)
    # At L3 it is asked, and the gateway holds it for a person's approval.
    assert page["stage"] == "going_live"
    assert await send(t, test_db, s3_store, page["site_change_id"]) == "awaiting_approval"
    asked = await requests_of(t, test_db, page["site_change_id"])
    assert [(r.requester_type, r.decision) for r in asked] == [("agent", "needs_approval")]


async def test_a_faded_trend_page_with_no_clicks_is_proposed_for_an_update(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, seo_agent: str
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    await read_site(t, test_db, s3_store, site)
    found = await trend_opportunities(t, test_db, s3_store)
    await level(t, test_db, 4)
    opportunity = found["kedarnath"]["opportunity"]
    page = await flow(t, test_db, opportunity, site)
    assert await send(t, test_db, s3_store, page["site_change_id"]) == "published"
    search = await connect(t, "simulated_search_console", site["domain"])
    linked = {"account_ids": [search["id"]]}
    await t.made("owner", "PUT", f"/sites/{site['id']}/page-accounts", linked)

    # Live 40 days ago, the days after not read yet: unknown is not zero.
    day = datetime.now(UTC).date() - timedelta(days=40)
    await went_live(test_db, page["site_change_id"], day)
    assert (await shown(t, opportunity))["stage"] == "live"

    # Read, and no clicks in the 28 days after it went live.
    window = {
        "resource": "page_search",
        "window_start": (day + timedelta(days=1)).isoformat(),
        "window_end": (day + timedelta(days=28)).isoformat(),
    }
    await t.made("owner", "POST", f"/integrations/{search['id']}/sync", window)
    url = (await shown(t, opportunity))["url"]
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            update(MetricObservation)
            .where(
                MetricObservation.metric_key == "page_clicks", MetricObservation.entity_id == url
            )
            .values(value=0)
        )
    faded = await shown(t, opportunity)
    assert faded["stage"] == "faded"
    assert faded["next_step"] is None
    assert faded["waiting"] == (
        "The trend for “kedarnath helicopter booking” faded (not found again since the page "
        f"went live on {day}) and the page got no clicks from {day + timedelta(days=1)} to "
        f"{day + timedelta(days=28)}. Rewrite it for what people search for now, or mark it "
        "noindex in the CMS."
    )

    # The same search found trending again since: not faded.
    async with tenant_session(system(t), test_db.app_maker) as s:
        old = await s.get(TrendSignal, UUID(found["kedarnath"]["trend"]["id"]))
        assert old is not None
        shift = datetime.now(UTC).date() - old.current_end
        fields = {
            c.key: getattr(old, c.key)
            for c in TrendSignal.__table__.columns
            if c.key
            not in ("id", "computed_at", "status", "status_changed_by", "status_changed_at")
        }
        for name in ("current_start", "current_end", "previous_start", "previous_end"):
            fields[name] = fields[name] + shift
        s.add(TrendSignal(**fields))
    assert (await shown(t, opportunity))["stage"] == "live"


def test_the_routine_rule_and_the_quota_stage() -> None:
    def row(**fields: Any) -> SiteChange:
        base: dict[str, Any] = {
            "kind": "new",
            "page_kind": "post",
            "qa": {"outcome": "passed", "checks": []},
            "status": "in_review",
        }
        return SiteChange(**{**base, **fields})

    assert publishing.routine(row())
    assert not publishing.routine(row(page_kind="page"))
    assert not publishing.routine(row(kind="update"))
    assert not publishing.routine(row(qa={"outcome": "failed", "checks": []}))
    assert not publishing.routine(row(qa=None))

    def failed(*names: str) -> dict[str, Any]:
        found = [{"check": n, "outcome": "failed"} for n in names]
        return {"outcome": "failed", "checks": [*found, {"check": "x", "outcome": "passed"}]}

    assert trend_flow._change_stage(row(qa=failed("trend_quota"))) == "over_quota"
    assert trend_flow._change_stage(row(qa=failed("trend_quota", "not_near_duplicate"))) == (
        "page_checks_failed"
    )
    assert trend_flow._change_stage(row()) == "page_review"
    assert trend_flow.live_agent() is None  # v2 is a draft until its live eval


async def test_only_a_trend_opportunity_gets_a_trend_page(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    topic = await t.made(
        "marketer", "POST", "/opportunities", {"topic": "Hill stations", "objective_ids": []}
    )
    start = {"site_id": site["id"], "objective_id": t.objective}
    r = await t.call("marketer", "POST", f"/opportunities/{topic['id']}/trend-page", start)
    assert problem(r) == (422, "not_a_trend")
    opportunity = await trend_opportunity(t, test_db, s3_store)
    # The opportunity names no objective and none is given.
    path = f"/opportunities/{opportunity['id']}/trend-page"
    r = await t.call("marketer", "POST", path, {"site_id": site["id"]})
    assert problem(r) == (422, "objective_needed")
    r = await t.call(
        "marketer", "POST", path, {"site_id": str(uuid4()), "objective_id": t.objective}
    )
    assert r.status_code == 404
    assert (await t.call("viewer", "GET", path)).status_code == 404
    assert (await t.call("viewer", "GET", "/trend-pages")).json() == []
