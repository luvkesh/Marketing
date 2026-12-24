"""Communities the brand watches (backlog 6.8.1): a person adds one on a platform with an
allowed reader, with its rules; a platform with no allowed reader in the realm asked for
refuses it; Stack Exchange never takes AI-written replies; another organization sees none."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration

RULES = {"links_allowed": False, "replies_welcome": True, "ai_replies_allowed": True}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def source(**fields: Any) -> dict[str, Any]:
    return {
        "name": "r/travel",
        "platform": "reddit",
        "realm": "demo",
        "place": "travel",
        "terms": ["visa on arrival", "  Visa  on arrival", "cheap flights"],
        "rules": {**RULES, "note": "No self-promotion on weekdays.", "daily_reply_cap": 2},
        **fields,
    }


async def test_a_person_adds_a_community_with_its_rules(t: Team, test_db: DbHandles) -> None:
    made = await t.made("marketer", "POST", "/community-sources", source())
    assert (made["platform"], made["reader"], made["data_realm"]) == (
        "reddit",
        "simulated_reddit",
        "demo",
    )
    assert made["terms"] == ["visa on arrival", "cheap flights"]  # kept once
    assert (made["links_allowed"], made["replies_welcome"], made["ai_replies_allowed"]) == (
        False,
        True,
        True,
    )
    assert (made["daily_reply_cap"], made["status"]) == (2, "active")
    assert made["rules_set_by"] == made["created_by"]

    # The same name again is refused; a viewer cannot add one.
    again = await t.call("marketer", "POST", "/community-sources", source())
    assert (again.status_code, again.json()["code"]) == (409, "name_taken")
    r = await t.call("viewer", "POST", "/community-sources", source(name="other"))
    assert r.status_code == 403

    changed = await t.made(
        "owner",
        "PATCH",
        f"/community-sources/{made['id']}",
        {"rules": {**RULES, "ai_replies_allowed": False}, "status": "paused"},
    )
    assert (changed["ai_replies_allowed"], changed["status"]) == (False, "paused")
    assert changed["rules_note"] is None
    assert changed["rules_set_by"] != made["rules_set_by"]  # the owner set them last
    listed = (await t.call("viewer", "GET", "/community-sources")).json()
    assert [s["id"] for s in listed] == [made["id"]]

    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.execute(
                select(AuditEvent.action, AuditEvent.data)
                .where(AuditEvent.action.like("community.source.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert [a for a, _ in events] == ["community.source.added", "community.source.changed"]
    assert events[1][1]["before"]["ai_replies_allowed"] is True
    assert events[1][1]["after"]["status"] == "paused"


async def test_no_allowed_reader_no_source(t: Team) -> None:
    platforms = (await t.call("viewer", "GET", "/community-platforms")).json()
    by = {(p["platform"], p["realm"]): p for p in platforms}
    live_reddit = by[("reddit", "live")]
    assert live_reddit["available"] is False
    assert "Reddit to approve" in live_reddit["missing"]
    assert by[("reddit", "demo")]["posting"] == "api"
    assert by[("stackexchange", "demo")]["ai_replies"] is False

    # No live Reddit reader exists until Reddit approves the app: the source is refused.
    r = await t.call("marketer", "POST", "/community-sources", source(realm="live"))
    assert (r.status_code, r.json()["code"]) == (422, "no_read_connector")
    assert (await t.call("viewer", "GET", "/community-sources")).json() == []


async def test_what_to_read_is_checked(t: Team) -> None:
    bad = [
        source(place="not a subreddit!"),
        source(platform="discord", place="travel"),
        source(platform="hackernews", place="news", name="hn"),
        source(platform="hackernews", place=None, terms=[], name="hn"),
        source(platform="unknown"),
    ]
    for body in bad:
        r = await t.call("marketer", "POST", "/community-sources", body)
        assert r.status_code == 422, (body, r.text)
    hn = await t.made(
        "marketer",
        "POST",
        "/community-sources",
        source(platform="hackernews", place=None, terms=["travel apps"], name="hn"),
    )
    assert hn["place"] is None
    r = await t.call("marketer", "PATCH", f"/community-sources/{hn['id']}", {"terms": []})
    assert r.status_code == 422
    discord = await t.made(
        "marketer",
        "POST",
        "/community-sources",
        source(platform="discord", place="123456789012345678/223456789012345678", name="d"),
    )
    assert discord["reader"] == "simulated_discord"


async def test_a_blank_name_is_refused_and_r_slash_is_dropped(t: Team) -> None:
    r = await t.call("marketer", "POST", "/community-sources", source(name="   "))
    assert (r.status_code, r.json()["title"]) == (422, "give the community a name")
    made = await t.made("marketer", "POST", "/community-sources", source(place="r/rajasthan"))
    assert made["place"] == "rajasthan"
    r = await t.call(
        "marketer", "POST", "/community-sources", source(name="x", place="r/not valid")
    )
    assert r.status_code == 422
    assert 'for example "travel"' in r.json()["title"]


async def test_stack_exchange_never_takes_ai_written_replies(t: Team) -> None:
    body = source(platform="stackexchange", place="travel/visas", name="se")
    r = await t.call("marketer", "POST", "/community-sources", body)
    assert (r.status_code, r.json()["code"]) == (422, "ai_replies_banned")
    made = await t.made(
        "marketer",
        "POST",
        "/community-sources",
        {**body, "rules": {**RULES, "ai_replies_allowed": False}},
    )
    r = await t.call("marketer", "PATCH", f"/community-sources/{made['id']}", {"rules": RULES})
    assert (r.status_code, r.json()["code"]) == (422, "ai_replies_banned")


async def test_another_organization_sees_no_source(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    made = await t.made("marketer", "POST", "/community-sources", source())
    other = await team(client, test_db)
    assert (await other.call("viewer", "GET", "/community-sources")).json() == []
    r = await other.call("viewer", "GET", f"/community-sources/{made['id']}")
    assert r.status_code == 404
    r = await other.call("marketer", "PATCH", f"/community-sources/{made['id']}", {"terms": ["x"]})
    assert r.status_code == 404
    # Its organization's id with this brand's id in the path finds nothing either.
    r = await client.get(
        f"/api/v1/orgs/{other.org}/brands/{t.brand}/community-sources",
        headers=auth(other.subs["viewer"]),
    )
    assert r.status_code in (403, 404) or r.json() == []
