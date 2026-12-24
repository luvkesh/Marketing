"""The campaign tree (backlog 3.4.1): sub-campaigns run inside their parent's dates, the tree
is at most four levels and has no cycles; links are checked; status moves follow the rules;
campaigns stay inside their organization and brand."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text

from mos.planning.campaigns import MAX_DEPTH
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration

YEAR = {"start_date": "2027-01-01", "end_date": "2027-12-31"}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Team:
    def __init__(self, client: AsyncClient, org: str, brand: str, **subs: str) -> None:
        self.client, self.org, self.brand = client, org, brand
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"
        self.subs = subs

    async def call(self, who: str, method: str, path: str, body: Any = None) -> Response:
        return await self.client.request(
            method, f"{self.base}{path}", json=body, headers=auth(self.subs[who])
        )

    async def campaign(self, name: str, **fields: Any) -> dict[str, Any]:
        body = {"name": name, "campaign_type": "seasonal", **YEAR, **fields}
        r = await self.call("marketer", "POST", "/campaigns", body)
        assert r.status_code == 201, r.text
        out: dict[str, Any] = r.json()
        return out

    async def move(self, campaign: str, status: str, reason: str | None = None) -> Response:
        body = {"status": status, "reason": reason}
        return await self.call("marketer", "POST", f"/campaigns/{campaign}/status", body)


async def team(client: AsyncClient, test_db: DbHandles) -> Team:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    owner_id = await user_id_of(client, owner)
    subs = {"owner": owner}
    for role in ("marketer", "approver", "viewer"):
        subs[role], _ = await add_member(test_db, UUID(org["id"]), owner_id, role)
    return Team(client, org["id"], brand, **subs)


def problem(r: Response) -> tuple[int, str]:
    return r.status_code, r.json().get("code", "")


async def test_the_tree_keeps_children_inside_their_parent(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    year = await t.campaign("Year of travel", campaign_type="always_on")
    monsoon = await t.campaign(
        "Monsoon getaways", parent_id=year["id"], start_date="2027-06-01", end_date="2027-09-30"
    )
    flight = await t.campaign(
        "Kerala flight", parent_id=monsoon["id"], start_date="2027-07-01", end_date="2027-07-31"
    )
    spring = await t.campaign("Spring sale", start_date="2027-03-01", end_date="2027-03-31")
    assert (flight["status"], flight["data_realm"], flight["parent_id"]) == (
        "planned",
        "live",
        monsoon["id"],
    )

    listed = (await t.call("viewer", "GET", "/campaigns")).json()
    assert [(c["name"], c["depth"]) for c in listed] == [
        ("Year of travel", 0),
        ("Monsoon getaways", 1),
        ("Kerala flight", 2),
        ("Spring sale", 0),
    ]

    # A child runs inside its parent's dates; an open-ended child cannot sit under a dated one.
    late = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Late",
            "campaign_type": "promotion",
            "parent_id": monsoon["id"],
            "start_date": "2027-09-01",
            "end_date": "2027-10-15",
        },
    )
    assert problem(late) == (422, "outside_parent_dates")
    # The refusal names the parent's dates, so the person need not look them up.
    assert late.json()["detail"] == {
        "start_date": "2027-06-01",
        "end_date": "2027-09-30",
        "name": "Monsoon getaways",
    }
    endless = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Endless",
            "campaign_type": "other",
            "parent_id": monsoon["id"],
            "start_date": "2027-07-01",
        },
    )
    assert problem(endless) == (422, "outside_parent_dates")
    # Shrinking a parent around its children is refused until the children move.
    shrink = await t.call(
        "marketer", "PATCH", f"/campaigns/{monsoon['id']}", {"end_date": "2027-06-30"}
    )
    assert problem(shrink) == (422, "children_outside_dates")
    backwards = await t.call(
        "marketer", "PATCH", f"/campaigns/{spring['id']}", {"end_date": "2027-02-01"}
    )
    assert problem(backwards) == (422, "invalid_period")

    # No cycles, and at most four levels.
    cycle = await t.call(
        "marketer", "PATCH", f"/campaigns/{year['id']}", {"parent_id": flight["id"]}
    )
    assert problem(cycle) == (422, "campaign_cycle")
    parent = flight
    for level in range(4, MAX_DEPTH + 1):
        parent = await t.campaign(f"Level {level}", parent_id=parent["id"], **_july())
    too_deep = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "Too deep", "campaign_type": "other", "parent_id": parent["id"], **_july()},
    )
    assert problem(too_deep) == (422, "too_deep")
    # Moving a whole branch under another campaign counts the branch's own levels.
    under = await t.call(
        "marketer", "PATCH", f"/campaigns/{year['id']}", {"parent_id": spring["id"]}
    )
    assert problem(under) == (422, "too_deep")

    renamed = await t.call(
        "marketer",
        "PATCH",
        f"/campaigns/{spring['id']}",
        {"name": "Spring fares", "description": None, "kpi_keys": ["roas", "cpa"]},
    )
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["kpi_keys"]) == ("Spring fares", ["roas", "cpa"])
    nulled = await t.call("marketer", "PATCH", f"/campaigns/{spring['id']}", {"name": None})
    assert problem(nulled) == (422, "validation_failed")
    assert await audit_actions(test_db, t.org, spring["id"]) == [
        "campaign.created",
        "campaign.updated",
    ]


def _july() -> dict[str, str]:
    return {"start_date": "2027-07-01", "end_date": "2027-07-31"}


async def test_links_are_checked(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    unknown = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "x", "campaign_type": "launch", **YEAR, "kpi_keys": ["roas", "happiness"]},
    )
    assert problem(unknown) == (422, "unknown_kpi")
    assert "happiness" in unknown.text

    goal = await t.call(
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
    linked = await t.campaign("Linked", objective_ids=[goal.json()["id"]], kpi_keys=["roas"])
    assert linked["objective_ids"] == [goal.json()["id"]]
    twice = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "x", "campaign_type": "launch", **YEAR, "kpi_keys": ["roas", "roas"]},
    )
    assert problem(twice) == (422, "duplicate_link")

    # Only an approved strategy version can be linked.
    draft = await t.call(
        "marketer",
        "POST",
        "/strategies",
        {"period_start": "2027-01-01", "period_end": "2027-12-31", "title": "t", "summary": "s"},
    )
    strategy = draft.json()["id"]
    early = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "x", "campaign_type": "launch", **YEAR, "strategy_id": strategy},
    )
    assert problem(early) == (422, "strategy_not_approved")
    await t.call("marketer", "POST", f"/strategies/{strategy}/status", {"status": "in_review"})
    approved = await t.call(
        "approver", "POST", f"/strategies/{strategy}/status", {"status": "approved"}
    )
    assert approved.status_code == 200, approved.text
    planned = await t.campaign("Planned", strategy_id=strategy)
    assert planned["strategy_id"] == strategy


async def test_status_moves(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    parent = await t.campaign("Festive season")
    child = await t.campaign(
        "Diwali flight", parent_id=parent["id"], start_date="2027-10-01", end_date="2027-11-10"
    )

    assert problem(await t.move(parent["id"], "completed")) == (409, "invalid_transition")
    # A sub-campaign goes live only under a live parent.
    assert problem(await t.move(child["id"], "active")) == (409, "parent_not_active")
    assert (await t.move(parent["id"], "active")).json()["status"] == "active"
    assert (await t.move(child["id"], "active")).json()["status"] == "active"

    # A parent is finished only after its children.
    assert problem(await t.move(parent["id"], "cancelled", "Budget cut")) == (
        409,
        "children_running",
    )
    assert problem(await t.move(child["id"], "on_hold")) == (422, "reason_required")
    held = await t.move(child["id"], "on_hold", "Waiting for the new fares")
    assert (held.json()["status"], held.json()["status_reason"]) == (
        "on_hold",
        "Waiting for the new fares",
    )
    resumed = await t.move(child["id"], "active")
    assert (resumed.json()["status"], resumed.json()["status_reason"]) == ("active", None)
    assert (await t.move(child["id"], "completed")).json()["status"] == "completed"
    done = await t.call(
        "marketer", "PATCH", f"/campaigns/{child['id']}", {"name": "Diwali flight (final)"}
    )
    assert problem(done) == (409, "campaign_finished")
    cancelled = await t.move(parent["id"], "cancelled", "Budget cut")
    assert cancelled.json()["status"] == "cancelled"
    # Nothing new goes under a finished campaign.
    under = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "x", "campaign_type": "other", "parent_id": parent["id"], **YEAR},
    )
    assert problem(under) == (422, "parent_finished")

    cancelled_only = await t.call("viewer", "GET", "/campaigns?status=cancelled")
    assert [c["name"] for c in cancelled_only.json()] == ["Festive season"]
    assert await audit_actions(test_db, t.org, child["id"]) == [
        "campaign.created",
        "campaign.status_changed",
        "campaign.status_changed",
        "campaign.status_changed",
        "campaign.status_changed",
    ]


async def test_campaigns_stay_inside_their_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, other = await team(client, test_db), await team(client, test_db)
    made = await t.campaign("Ours")
    theirs = await other.campaign("Theirs")

    # Another organization's campaign cannot be a parent, read, edited or moved.
    foreign = await t.call(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "x", "campaign_type": "other", "parent_id": theirs["id"], **YEAR},
    )
    assert problem(foreign) == (422, "parent_not_found")
    for path in ("/campaigns", f"/campaigns/{made['id']}"):
        r = await t.client.get(f"{t.base}{path}", headers=auth(other.subs["owner"]))
        assert r.status_code in (403, 404)
    assert (await other.call("owner", "GET", f"/campaigns/{made['id']}")).status_code == 404
    cross_move = await other.call(
        "marketer", "POST", f"/campaigns/{made['id']}/status", {"status": "active"}
    )
    assert cross_move.status_code == 404
    cross_edit = await other.call("marketer", "PATCH", f"/campaigns/{made['id']}", {"name": "x"})
    assert cross_edit.status_code == 404

    # Another brand of the same organization does not see them.
    second = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    other_brand = f"/api/v1/orgs/{t.org}/brands/{second.json()['id']}"
    listed = await t.client.get(f"{other_brand}/campaigns", headers=auth(t.subs["owner"]))
    assert listed.json() == []
    single = await t.client.get(
        f"{other_brand}/campaigns/{made['id']}", headers=auth(t.subs["owner"])
    )
    assert single.status_code == 404

    # Viewers read; they do not plan.
    assert (await t.call("viewer", "GET", f"/campaigns/{made['id']}")).status_code == 200
    viewer = await t.call(
        "viewer", "POST", "/campaigns", {"name": "x", "campaign_type": "other", **YEAR}
    )
    assert viewer.status_code == 403
    viewer_move = await t.call(
        "viewer", "POST", f"/campaigns/{made['id']}/status", {"status": "active"}
    )
    assert viewer_move.status_code == 403


async def audit_actions(test_db: DbHandles, org: str, entity: str) -> list[str]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action FROM audit_event WHERE organization_id = :o AND entity_id = :e "
                "ORDER BY seq"
            ),
            {"o": org, "e": entity},
        )
        return [r[0] for r in rows]


async def test_new_dates_must_hold_every_post_and_all_its_posts_are_listed(
    client: AsyncClient, test_db: DbHandles
) -> None:
    from tests.test_calendar import team as planning_team

    t = await planning_team(client, test_db)
    made = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {
            "name": "Cricket season",
            "campaign_type": "seasonal",
            "start_date": "2027-01-01",
            "end_date": "2027-03-31",
            "objective_ids": [t.objective],
            "kpi_keys": ["engaged_sessions"],
        },
    )
    cid = made["id"]
    early = (await t.plan(campaign_id=cid, planned_local="2027-01-05T10:00:00")).json()
    late = (
        await t.plan(campaign_id=cid, topic="Final", planned_local="2027-03-28T16:30:00")
    ).json()

    # Shrinking the dates would leave a post outside: refused, naming it.
    shrink = await t.call("marketer", "PATCH", f"/campaigns/{cid}", {"end_date": "2027-01-31"})
    assert problem(shrink) == (422, "posts_outside_dates")
    assert "28 Mar 2027" in shrink.json()["title"]
    assert shrink.json()["detail"] == [{"id": late["id"], "topic": "Final", "day": "2027-03-28"}]
    moved = await t.call("marketer", "PATCH", f"/campaigns/{cid}", {"start_date": "2027-01-10"})
    assert problem(moved) == (422, "posts_outside_dates")
    # Other edits, and dates that still hold every post, are fine.
    ok = await t.call("marketer", "PATCH", f"/campaigns/{cid}", {"end_date": "2027-03-28"})
    assert ok.status_code == 200, ok.text
    # A cancelled post does not hold the dates.
    assert (await t.move(late, "cancelled", "Season postponed")).status_code == 200
    ok = await t.call("marketer", "PATCH", f"/campaigns/{cid}", {"end_date": "2027-01-31"})
    assert ok.status_code == 200, ok.text

    # Every linked entry, whatever its day or status: what cancelling the campaign looks at.
    listed = await t.call("viewer", "GET", f"/campaigns/{cid}/entries")
    assert listed.status_code == 200
    assert [(e["id"], e["status"]) for e in listed.json()] == [
        (early["id"], "planned"),
        (late["id"], "cancelled"),
    ]
    other = await planning_team(client, test_db)
    assert (await other.call("owner", "GET", f"/campaigns/{cid}/entries")).status_code == 404
    r = await t.client.get(f"{t.base}/campaigns/{cid}/entries", headers=auth(other.subs["owner"]))
    assert r.status_code in (403, 404)
