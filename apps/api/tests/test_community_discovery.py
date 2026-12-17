"""Finding threads in the communities the brand watches (backlog 6.8.2): each thread is kept
once per source, scored in code from the brand's topics, and a web page is read only where
its robots.txt allows."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.community import discovery
from mos.community.models import CommunityThread
from mos.community.relevance import Topics, score
from mos.core.db import OrgContext, tenant_session
from mos.research.fetch import PageFetcher
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_sources import RULES

RULES_OFF = {**RULES, "ai_replies_allowed": False}


def test_relevance_and_intent_are_scored_from_the_brand_topics() -> None:
    topics = Topics(("visa on arrival", "cheap flights"), ("Aero Saver",), ("travel",))
    asked = score(topics, "Visa  on Arrival for Bali", "Does anyone know? Aero Saver any good?")
    assert (asked.relevance, asked.intent) == (70, "asking")
    assert asked.matched == ("term:visa on arrival", "product:Aero Saver")
    both = score(topics, "", "cheap flights and visa on arrival, a travel diary.")
    assert (both.relevance, both.intent) == (65, "discussing")
    assert score(topics, "Desk setup", "Show your desk?").intent == "unrelated"
    # Whole words only: "travelling" is not "travel".
    assert score(topics, "", "travelling light").relevance == 0


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def added(t: Team, **fields: object) -> dict[str, object]:
    body = {
        "name": "r/travel",
        "platform": "reddit",
        "realm": "demo",
        "place": "travel",
        "terms": ["visa on arrival", "cheap flights"],
        "rules": RULES,
        **fields,
    }
    return await t.made("marketer", "POST", "/community-sources", body)


@pytest.mark.integration
async def test_the_same_thread_found_twice_is_kept_once(t: Team, test_db: DbHandles) -> None:
    product = {"sku": "VOA-1", "name": "Visa on arrival", "currency": "INR"}
    await t.made("marketer", "POST", "/products", product)
    source = await added(t)
    path = f"/community-sources/{source['id']}/discover"
    first = await t.made("marketer", "POST", path, {"days": 10})
    assert first["new"] > 0
    assert first["known"] == 0
    again = await t.made("marketer", "POST", path, {"days": 10})
    assert (again["new"], again["known"]) == (0, first["new"])

    threads = (await t.call("viewer", "GET", "/community-threads")).json()
    assert len(threads) == first["new"]
    assert len({th["platform_ref"] for th in threads}) == len(threads)
    ranks = [th["relevance"] for th in threads]
    assert ranks == sorted(ranks, reverse=True)
    top = threads[0]
    assert top["intent"] in ("asking", "discussing")
    assert "product:Visa on arrival" in top["matched"] or "term:cheap flights" in top["matched"]
    assert (top["score_rule"], top["data_realm"], top["page_read"]) == ("topics@1", "demo", False)
    assert {"unrelated"} <= {th["intent"] for th in threads}
    asking = (await t.call("viewer", "GET", "/community-threads?intent=asking")).json()
    assert asking
    assert all(th["intent"] == "asking" for th in asking)

    r = await t.call("viewer", "POST", path, {"days": 1})
    assert r.status_code == 403
    dismissed = await t.made(
        "marketer", "POST", f"/community-threads/{top['id']}/status", {"status": "dismissed"}
    )
    assert dismissed["status"] == "dismissed"
    await t.made("marketer", "POST", path, {"days": 10})  # read again: still dismissed
    assert (await t.call("viewer", "GET", f"/community-threads/{top['id']}")).json()[
        "status"
    ] == "dismissed"

    paused = await t.made(
        "marketer", "PATCH", f"/community-sources/{source['id']}", {"status": "paused"}
    )
    r = await t.call("marketer", "POST", path, {"days": 1})
    assert (paused["status"], r.status_code, r.json()["code"]) == ("paused", 409, "source_paused")

    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("community.thread%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == [
        "community.threads.found",
        "community.threads.found",
        "community.thread.decided",
        "community.threads.found",
    ]


@pytest.mark.integration
async def test_nothing_is_fetched_that_robots_txt_disallows(t: Team, test_db: DbHandles) -> None:
    source = await added(t, name="web", platform="web", place="forum.example", rules=RULES_OFF)
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /*/private$\n"
            return httpx.Response(200, content=body, headers={"content-type": "text/plain"})
        page = b"<html><body><p>Full thread: anyone know about visa on arrival?</p></body></html>"
        return httpx.Response(200, content=page, headers={"content-type": "text/html"})

    async def resolve(_host: str, _port: int) -> list[str]:
        return ["93.184.215.14"]

    pages = PageFetcher(lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), resolve)
    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        found = await discovery.discover(
            session, ctx, UUID(t.brand), UUID(str(source["id"])), days=10, pages=pages
        )
    assert found.pages_refused > 0
    assert found.pages_read > 0
    assert not [p for p in asked if p.endswith("/private")]
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = list(await session.scalars(select(CommunityThread).order_by(CommunityThread.url)))
    refused = [r for r in rows if r.url.endswith("/private")]
    assert refused
    assert all(not r.page_read for r in refused)
    assert all(r.page_note == "robots.txt does not allow reading this page" for r in refused)
    read = [r for r in rows if r.page_read]
    assert read
    assert all(r.text.startswith("Full thread") for r in read)


@pytest.mark.integration
async def test_another_organization_sees_no_thread(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    source = await added(t)
    await t.made("marketer", "POST", f"/community-sources/{source['id']}/discover", {"days": 3})
    (thread, *_) = (await t.call("viewer", "GET", "/community-threads")).json()
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/community-threads")).json() == []
    r = await other.call("viewer", "GET", f"/community-threads/{thread['id']}")
    assert r.status_code == 404
    r = await other.call(
        "marketer", "POST", f"/community-threads/{thread['id']}/status", {"status": "dismissed"}
    )
    assert r.status_code == 404
    r = await other.call("marketer", "POST", f"/community-sources/{source['id']}/discover", {})
    assert r.status_code == 404
