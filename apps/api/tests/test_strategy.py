"""Marketing strategy versions (backlog 3.4.1): approving needs ``strategy.approve`` and a
person other than the author; an approved version is immutable; a new version supersedes
it; versions stay inside their organization and brand."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.planning import strategy as svc
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration

Q1 = {"period_start": "2027-01-01", "period_end": "2027-03-31"}
YEAR = {"period_start": "2027-01-01", "period_end": "2027-12-31"}
PILLARS = [
    {"key": "destinations", "name": "Destinations", "mix_target_pct": 60},
    {"key": "travel_tips", "name": "Travel tips", "mix_target_pct": 40},
]


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Team:
    def __init__(self, client: AsyncClient, org: str, brand: str, **subs: str) -> None:
        self.client, self.org, self.brand = client, org, brand
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"
        self.subs = subs

    async def call(self, who: str, method: str, path: str, body: Any = None) -> Any:
        return await self.client.request(
            method, f"{self.base}{path}", json=body, headers=auth(self.subs[who])
        )

    async def draft(self, who: str = "marketer", **overrides: Any) -> dict[str, Any]:
        body = {**Q1, "title": "Q1 plan", "summary": "Lead with monsoon-season planning."}
        body.update(overrides)
        r = await self.call(who, "POST", "/strategies", body)
        assert r.status_code == 201, r.text
        out: dict[str, Any] = r.json()
        return out

    async def move(self, who: str, strategy: str, status: str, note: str | None = None) -> Any:
        body = {"status": status, "note": note}
        return await self.call(who, "POST", f"/strategies/{strategy}/status", body)


async def team(client: AsyncClient, test_db: DbHandles) -> Team:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    owner_id = await user_id_of(client, owner)
    subs = {"owner": owner}
    for role in ("marketer", "approver", "viewer"):
        subs[role], _ = await add_member(test_db, UUID(org["id"]), owner_id, role)
    return Team(client, org["id"], brand, **subs)


async def test_a_strategy_is_approved_by_someone_who_did_not_write_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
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
    made = await t.draft(pillars=PILLARS, objective_ids=[goal.json()["id"]])
    assert (made["status"], made["version"], made["data_realm"]) == ("draft", 1, "live")
    assert [p["key"] for p in made["pillars"]] == ["destinations", "travel_tips"]

    # Only a reviewed version can be approved.
    early = await t.move("approver", made["id"], "approved")
    assert (early.status_code, early.json()["code"]) == (409, "invalid_transition")
    submitted = await t.move("marketer", made["id"], "in_review")
    assert submitted.json()["status"] == "in_review"
    assert submitted.json()["submitted_at"]

    # A marketer cannot approve; nor can the author, whatever their role.
    denied = await t.move("marketer", made["id"], "approved")
    assert (denied.status_code, denied.json()["code"]) == (403, "forbidden")
    mine = await t.draft("owner", **YEAR, title="2027 plan")
    await t.move("owner", mine["id"], "in_review")
    own = await t.move("owner", mine["id"], "approved")
    assert (own.status_code, own.json()["code"]) == (403, "creator_cannot_approve")

    approved = await t.move("approver", made["id"], "approved", "Agreed in the planning review.")
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert (body["status"], body["review_note"]) == ("approved", "Agreed in the planning review.")
    assert body["approved_by_id"] == str(await user_id_of(client, t.subs["approver"]))
    events = await audit_actions(test_db, t.org, made["id"])
    assert events == ["strategy.drafted", "strategy.submitted", "strategy.approved"]


async def audit_actions(test_db: DbHandles, org: str, entity: str) -> list[str]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action FROM audit_event WHERE organization_id = :o AND entity_id = :e "
                "ORDER BY seq"
            ),
            {"o": UUID(org), "e": UUID(entity)},
        )
        return [r[0] for r in rows]


async def test_an_approved_version_never_changes_and_a_new_one_supersedes_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    v1 = await t.draft(pillars=PILLARS)
    await t.move("marketer", v1["id"], "in_review")
    await t.move("approver", v1["id"], "approved")

    edit = await t.call("marketer", "PATCH", f"/strategies/{v1['id']}", {"title": "Changed"})
    assert (edit.status_code, edit.json()["code"]) == (409, "strategy_not_draft")
    back = await t.move("approver", v1["id"], "draft", "Reopen it")
    assert back.json()["code"] == "invalid_transition"
    # Not even the database lets the app change it.
    with pytest.raises(DBAPIError, match="cannot be changed"):
        async with tenant_session(
            OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None), test_db.app_maker
        ) as session:
            await session.execute(
                text("UPDATE marketing_strategy SET summary = 'x' WHERE id = :s"),
                {"s": UUID(v1["id"])},
            )

    v2 = await t.call("marketer", "POST", "/strategies/copy", {"from_id": v1["id"]})
    assert v2.status_code == 201, v2.text
    v2 = v2.json()
    assert (v2["version"], v2["based_on_id"], v2["status"]) == (2, v1["id"], "draft")
    assert v2["pillars"] == v1["pillars"]
    again = await t.call("marketer", "POST", "/strategies", {**Q1, "title": "x", "summary": "y"})
    assert (again.status_code, again.json()["code"]) == (409, "strategy_in_progress")
    edited = await t.call(
        "marketer", "PATCH", f"/strategies/{v2['id']}", {"summary": "Add a pilgrimage pillar."}
    )
    assert edited.json()["summary"] == "Add a pilgrimage pillar."
    await t.move("marketer", v2["id"], "in_review")
    await t.move("approver", v2["id"], "approved")

    old = (await t.call("viewer", "GET", f"/strategies/{v1['id']}")).json()
    assert (old["status"], old["superseded_by_id"]) == ("superseded", v2["id"])
    assert old["summary"] == v1["summary"]
    current = await t.call("viewer", "GET", "/strategies/current?on=2027-02-15")
    assert [s["id"] for s in current.json()] == [v2["id"]]
    listed = await t.call(
        "viewer", "GET", "/strategies?period_start=2027-01-01&period_end=2027-03-31"
    )
    assert [(s["version"], s["status"]) for s in listed.json()] == [
        (2, "approved"),
        (1, "superseded"),
    ]
    assert await audit_actions(test_db, t.org, v1["id"]) == [
        "strategy.drafted",
        "strategy.submitted",
        "strategy.approved",
        "strategy.superseded",
    ]


async def test_a_version_goes_back_to_draft_with_a_note_unless_its_author_takes_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    made = await t.draft()
    await t.move("marketer", made["id"], "in_review")
    silent = await t.move("approver", made["id"], "draft")
    assert (silent.status_code, silent.json()["code"]) == (422, "note_required")
    returned = await t.move("approver", made["id"], "draft", "Tie each pillar to an objective.")
    assert (returned.json()["status"], returned.json()["review_note"]) == (
        "draft",
        "Tie each pillar to an objective.",
    )
    await t.move("marketer", made["id"], "in_review")
    withdrawn = await t.move("marketer", made["id"], "draft")
    assert withdrawn.json()["status"] == "draft"
    viewer = await t.move("viewer", made["id"], "in_review")
    assert viewer.status_code == 403


async def test_only_a_person_approves(client: AsyncClient, test_db: DbHandles) -> None:
    t = await team(client, test_db)
    made = await t.draft()
    await t.move("marketer", made["id"], "in_review")
    agent = OrgContext(
        org_id=UUID(t.org),
        actor_type="agent",
        actor_id=UUID(int=99),
        permissions=frozenset({"strategy.approve"}),
    )
    async with tenant_session(agent, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await svc.move(
                session,
                agent,
                UUID(t.brand),
                UUID(made["id"]),
                target="approved",
                note=None,
                now=datetime.now(UTC),
            )
    assert refused.value.code == "person_required"


@pytest.mark.parametrize(
    ("pillars", "code"),
    [
        (
            [{"key": "a", "name": "A", "mix_target_pct": 50}, {"key": "b", "name": "B"}],
            "pillar_mix_incomplete",
        ),
        (
            [
                {"key": "a", "name": "A", "mix_target_pct": 50},
                {"key": "b", "name": "B", "mix_target_pct": 40},
            ],
            "pillar_mix_total",
        ),
        ([{"key": "a", "name": "A"}, {"key": "a", "name": "Again"}], "duplicate_pillar"),
        ([{"key": "Travel Tips", "name": "Tips"}], "invalid_pillar_key"),
    ],
)
async def test_pillars_are_checked(
    client: AsyncClient, test_db: DbHandles, pillars: list[dict[str, Any]], code: str
) -> None:
    t = await team(client, test_db)
    body = {**Q1, "title": "Q1", "summary": "S", "pillars": pillars}
    r = await t.call("marketer", "POST", "/strategies", body)
    assert (r.status_code, r.json()["code"]) == (422, code)


async def test_periods_and_the_strategies_covering_a_day(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    backwards = await t.call(
        "marketer",
        "POST",
        "/strategies",
        {"period_start": "2027-03-31", "period_end": "2027-01-01", "title": "x", "summary": "y"},
    )
    assert backwards.json()["code"] == "invalid_period"
    # A single day is a period too (bug sweep: a one-day sale had no strategy).
    one_day = await t.call(
        "marketer",
        "POST",
        "/strategies",
        {"period_start": "2027-02-14", "period_end": "2027-02-14", "title": "Day", "summary": "y"},
    )
    assert one_day.status_code == 201, one_day.text
    year, quarter = await t.draft(**YEAR, title="2027"), await t.draft(title="Q1")
    for s in (year, quarter):
        await t.move("marketer", s["id"], "in_review")
        await t.move("approver", s["id"], "approved")
    on = await t.call("viewer", "GET", "/strategies/current?on=2027-03-31")
    assert [s["title"] for s in on.json()] == ["Q1", "2027"]
    later = await t.call("viewer", "GET", "/strategies/current?on=2027-04-01")
    assert [s["title"] for s in later.json()] == ["2027"]
    half = await t.call("viewer", "GET", "/strategies?period_start=2027-01-01")
    assert half.status_code == 422


async def test_strategies_stay_inside_their_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t, other = await team(client, test_db), await team(client, test_db)
    made = await t.draft()
    theirs = await other.call(
        "owner",
        "POST",
        "/objectives",
        {
            "name": "Theirs",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2027-01-01",
            "timeframe_end": "2027-12-31",
        },
    )
    foreign = await t.call(
        "marketer",
        "POST",
        "/strategies",
        {**YEAR, "title": "x", "summary": "y", "objective_ids": [theirs.json()["id"]]},
    )
    assert (foreign.status_code, foreign.json()["code"]) == (422, "objective_not_found")
    # Another organization's people see nothing.
    for path in ("/strategies", f"/strategies/{made['id']}"):
        r = await t.client.get(f"{t.base}{path}", headers=auth(other.subs["owner"]))
        assert r.status_code in (403, 404)
    cross = await other.call("owner", "GET", f"/strategies/{made['id']}")
    assert cross.status_code == 404
    cross_move = await other.move("approver", made["id"], "in_review")
    assert cross_move.status_code in (403, 404)
    # Another brand of the same organization does not see them.
    made_brand = await t.client.post(
        f"/api/v1/orgs/{t.org}/brands", json={"name": "Second"}, headers=auth(t.subs["owner"])
    )
    other_brand = f"/api/v1/orgs/{t.org}/brands/{made_brand.json()['id']}"
    listed = await t.client.get(f"{other_brand}/strategies", headers=auth(t.subs["owner"]))
    assert listed.json() == []
    single = await t.client.get(
        f"{other_brand}/strategies/{made['id']}", headers=auth(t.subs["owner"])
    )
    assert single.status_code == 404
    viewer = await t.call("viewer", "POST", "/strategies", {**YEAR, "title": "x", "summary": "y"})
    assert viewer.status_code == 403
    assert date.fromisoformat(made["period_end"]) == date(2027, 3, 31)


async def test_a_one_person_team_approves_its_own_strategy_with_the_tick(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Bug sweep (T1-16, ADR-030): an owner alone may approve the strategy they wrote, only
    with the explicit tick, and it is recorded as self-approved. Once someone else may
    approve, the exception is gone."""
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    t = Team(client, org["id"], brand, owner=owner)
    made = await t.draft("owner")
    await t.move("owner", made["id"], "in_review")
    listed = await t.call("owner", "GET", "/strategies")
    assert [(s["you_may_self_approve"], s["self_approved"]) for s in listed.json()] == [
        (True, False)
    ]

    untick = await t.move("owner", made["id"], "approved")
    assert (untick.status_code, untick.json()["code"]) == (403, "creator_cannot_approve")
    assert untick.json()["detail"] == {"only_approver": True}
    ticked = await t.call(
        "owner", "POST", f"/strategies/{made['id']}/status",
        {"status": "approved", "self_approve": True},
    )  # fmt: skip
    assert ticked.status_code == 200, ticked.text
    assert (ticked.json()["status"], ticked.json()["self_approved"]) == ("approved", True)
    assert ticked.json()["you_may_self_approve"] is False
    async with test_db.owner_engine.connect() as conn:
        data = (
            await conn.execute(
                text(
                    "SELECT data FROM audit_event WHERE organization_id = :o"
                    " AND entity_id = :e AND action = 'strategy.approved'"
                ),
                {"o": UUID(org["id"]), "e": UUID(made["id"])},
            )
        ).scalar_one()
    assert data["self_approved"] is True

    # An approver joins: the writer's next version waits for them, tick or not.
    owner_id = await user_id_of(client, owner)
    t.subs["approver"], _ = await add_member(test_db, UUID(org["id"]), owner_id, "approver")
    nxt = await t.call("owner", "POST", "/strategies/copy", {"from_id": made["id"]})
    await t.move("owner", nxt.json()["id"], "in_review")
    shown = await t.call("owner", "GET", f"/strategies/{nxt.json()['id']}")
    assert shown.json()["you_may_self_approve"] is False
    refused = await t.call(
        "owner", "POST", f"/strategies/{nxt.json()['id']}/status",
        {"status": "approved", "self_approve": True},
    )  # fmt: skip
    assert (refused.status_code, refused.json()["code"]) == (403, "other_approver_exists")
    other = await t.move("approver", nxt.json()["id"], "approved")
    assert (other.status_code, other.json()["self_approved"]) == (200, False)


async def test_in_use_today_is_the_business_s_day(
    client: AsyncClient, test_db: DbHandles, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug t4-01: at 01:30 IST on 1 Jan it is still 31 Dec in UTC; the strategy that starts
    on 1 Jan is the one in use today for an Indian business."""
    from mos.api import strategy_routes

    class _At(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "_At":
            return cls(2026, 12, 31, 20, 0, tzinfo=UTC).astimezone(tz)

    t = await team(client, test_db)
    r = await client.patch(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}",
        json={"timezone": "Asia/Kolkata"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 200, r.text
    q1 = await t.draft(title="Q1")
    await t.move("marketer", q1["id"], "in_review")
    await t.move("approver", q1["id"], "approved")
    monkeypatch.setattr(strategy_routes, "datetime", _At)
    today = await t.call("viewer", "GET", "/strategies/current")
    assert [s["title"] for s in today.json()] == ["Q1"]
    r = await client.patch(
        f"/api/v1/orgs/{t.org}/brands/{t.brand}",
        json={"timezone": "Pacific/Honolulu"},
        headers=auth(t.subs["owner"]),
    )
    assert r.status_code == 200, r.text
    # 10:00 on 31 Dec in Honolulu: the new quarter has not started yet.
    assert (await t.call("viewer", "GET", "/strategies/current")).json() == []
