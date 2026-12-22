"""Work that waits for a person's yes outside the Action Gateway (Home, top bar, Approvals):
briefs in review, strategies in review and month plans, each saying whether the caller may
decide it. The writer is never offered their own work, except under ADR-030."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub
from tests.test_calendar import Team, team
from tests.test_content_briefs import entry, ready

pytestmark = pytest.mark.integration

PILLARS = [{"key": "hills", "name": "Hill stations"}]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def waiting(t: Team, who: str) -> list[dict[str, Any]]:
    r = await t.call(who, "GET", "/waiting-decisions")
    assert r.status_code == 200, r.text
    rows: list[dict[str, Any]] = r.json()
    return rows


async def strategy_in_review(t: Team, who: str = "marketer") -> dict[str, Any]:
    body = {"period_start": "2027-03-01", "period_end": "2027-03-31", "title": "March plan"}
    made = await t.made(who, "POST", "/strategies", {**body, "summary": "s", "pillars": PILLARS})
    return await t.made(who, "POST", f"/strategies/{made['id']}/status", {"status": "in_review"})


async def test_a_brief_and_a_strategy_wait_for_the_approver_not_for_their_writer(
    t: Team,
) -> None:
    assert await waiting(t, "approver") == []
    b = await ready(t, await entry(t))
    s = await strategy_in_review(t)

    seen = {(w["kind"], w["id"]): w for w in await waiting(t, "approver")}
    assert set(seen) == {("brief", b["id"]), ("strategy", s["id"])}
    assert seen[("brief", b["id"])]["title"] == "Monsoon hill-station guide"
    assert seen[("brief", b["id"])]["brief_id"] == b["id"]
    assert seen[("strategy", s["id"])]["title"] == "March plan"
    assert all(w["you_may_decide"] and not w["yours"] for w in seen.values())

    # The writer sees their own work as theirs, waiting for someone else.
    own = await waiting(t, "marketer")
    assert {w["kind"] for w in own} == {"brief", "strategy"}
    assert all(w["yours"] and not w["you_may_decide"] for w in own)
    assert not any(w["you_may_self_approve"] for w in own)

    # A viewer may read it but decides nothing.
    assert not any(w["you_may_decide"] for w in await waiting(t, "viewer"))

    # Once decided, it waits for nobody.
    await t.made("approver", "POST", f"/briefs/{b['id']}/status", {"status": "approved"})
    await t.made("approver", "POST", f"/strategies/{s['id']}/status", {"status": "approved"})
    assert await waiting(t, "approver") == []


async def test_a_one_person_team_may_approve_its_own_work(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    solo = Team(client, org["id"], brand, owner=owner, marketer=owner)
    goal = await solo.made(
        "owner",
        "POST",
        "/objectives",
        {
            "name": "Revenue",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
        },
    )
    solo.objective = goal["id"]
    b = await ready(solo, await entry(solo), who="owner")
    s = await strategy_in_review(solo, who="owner")
    rows = {w["id"]: w for w in await waiting(solo, "owner")}
    assert set(rows) == {b["id"], s["id"]}
    for w in rows.values():
        assert (w["yours"], w["you_may_self_approve"], w["you_may_decide"]) == (True, True, True)


async def test_waiting_work_stays_inside_its_organization(client: AsyncClient, t: Team) -> None:
    await ready(t, await entry(t))
    stranger = new_sub()
    other = await new_org(client, stranger)
    other_brand = await first_brand(client, stranger, other["id"])
    # Another organization's own list is empty, and this brand is not reachable from it.
    mine = await client.get(
        f"/api/v1/orgs/{other['id']}/brands/{other_brand}/waiting-decisions",
        headers=auth(stranger),
    )
    assert (mine.status_code, mine.json()) == (200, [])
    theirs = await client.get(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}/waiting-decisions", headers=auth(stranger)
    )
    assert theirs.status_code in (403, 404)
    crossed = await client.get(
        f"/api/v1/orgs/{other['id']}/brands/{t.brand}/waiting-decisions", headers=auth(stranger)
    )
    assert crossed.status_code in (403, 404)
