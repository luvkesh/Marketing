"""From trend to page (backlog 6.9.2): a trend opportunity becomes a brief, master content, a
blog post and a new page of a site, through the steps any content takes. Going on does the
next step that needs no decision, as the person asking; every decision stays a person's."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.creative.models import AdaptationProduction, ContentProduction
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt
from tests.test_channel_adaptations import move as move_post
from tests.test_content_briefs import move as move_brief
from tests.test_master_content import move as move_master
from tests.test_master_content import written
from tests.test_search_query_reports import synced
from tests.test_site_publishing import send, site_at
from tests.test_trend_pages import outcomes, site_read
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

    # The brief goes for review; another person decides.
    assert await stage_after(t, opportunity) == "brief_review"
    waiting = await proceed(t, opportunity)
    assert problem(waiting) == (409, "waiting")
    approved = await move_brief(t, "approver", {"id": page["brief_id"]}, "approved")
    assert approved.status_code == 200, approved.text

    # Approved: the content is asked for, then written (here by a person) and approved.
    assert await stage_after(t, opportunity) == "content_writing"
    now = await shown(t, opportunity)
    await finish_production(test_db, t, ContentProduction, now["production_id"])
    assert (await shown(t, opportunity))["stage"] == "content_to_write"
    master = await written(t, approved.json())
    assert (await shown(t, opportunity))["stage"] == "content_writing"
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    assert (await shown(t, opportunity))["stage"] == "content_review"
    assert (await move_master(t, "approver", master, "approved")).status_code == 200

    # The blog post is asked for, then written and approved.
    assert (await shown(t, opportunity))["stage"] == "post_to_write"
    assert await stage_after(t, opportunity) == "post_writing"
    await finish_production(
        test_db, t, AdaptationProduction, (await shown(t, opportunity))["post_production_id"]
    )
    copy = {"title": "Kedarnath by helicopter", "description": TEXT[:150], "text": TEXT}
    r = await adapt(t, master, channel="website", format="blog_post", copy=copy)
    assert r.status_code == 201, r.text
    assert (await move_post(t, "marketer", r.json(), "in_qa")).status_code == 200
    assert (await shown(t, opportunity))["stage"] == "post_review"
    assert (await move_post(t, "approver", r.json(), "approved")).status_code == 200

    # The page is drafted and sent for review: its checks run, the trend page's too (the
    # site was not read, so repeats cannot be ruled out); another person approves.
    assert (await shown(t, opportunity))["stage"] == "page_to_draft"
    assert await stage_after(t, opportunity) == "page_checks_failed"
    unread = await shown(t, opportunity)
    failed = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{unread['site_change_id']}", None
    )
    assert outcomes(failed)["not_near_duplicate"][0] == "failed"
    assert problem(await proceed(t, opportunity)) == (409, "waiting")
    other = f"https://{site['domain']}/blog/goa"
    await site_read(t, test_db, s3_store, site["domain"], {other: "Goa beaches in the winter."})
    r = await adapt(t, master, channel="website", format="blog_post", copy=copy)
    assert r.status_code == 201, r.text
    assert (await move_post(t, "marketer", r.json(), "in_qa")).status_code == 200
    assert (await move_post(t, "approver", r.json(), "approved")).status_code == 200
    assert (await shown(t, opportunity))["stage"] == "page_to_draft"
    assert await stage_after(t, opportunity) == "page_review"
    page = await shown(t, opportunity)
    checked = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{page['site_change_id']}", None
    )
    assert {k: v[0] for k, v in outcomes(checked).items()} == {
        "not_near_duplicate": "passed",
        "not_cannibalizing": "passed",
        "trend_quota": "passed",
    }
    assert (page["site_change_status"], page["path"]) == (
        "in_review",
        "/blog/kedarnath-by-helicopter",
    )
    change = {"id": page["site_change_id"]}
    decided = await t.call(
        "approver",
        "POST",
        f"/sites/{site['id']}/changes/{change['id']}/decision",
        {"decision": "approved"},
    )
    assert decided.status_code == 200, decided.text

    # Publishing needs actions.execute and goes through the gateway like any change.
    assert problem(await proceed(t, opportunity, "approver"))[0] == 403
    assert await stage_after(t, opportunity) == "going_live"
    assert await send(t, test_db, s3_store, change["id"]) == "published"
    live = await shown(t, opportunity)
    assert live["stage"] == "live"
    assert live["url"] == f"{site['base_url']}/blog/kedarnath-by-helicopter"
    assert live["verified_at"] is not None
    listed = (await t.call("viewer", "GET", "/trend-pages")).json()
    assert [(p["id"], p["stage"]) for p in listed] == [(live["id"], "live")]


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
