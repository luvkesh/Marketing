"""Decision scoring (backlog 8.2.2, P8 exit criterion 4): candidates scored against the
brand's objective weights with each KPI change in standard errors; floors are never
traded away; a new choice must beat keep by the margin in two evaluations in a row; the
gate first (``insufficient_data`` proposes nothing); a stored decision replayed over its
stored inputs gives the same scores and choice; decisions stay in their organization."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.optimization import scoring
from mos.optimization.models import OptimizationDecision
from mos.optimization.scoring import Goal, Inputs, Model, Objective, Previous, Total, score
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system
from tests.test_ad_outcomes import noon, sync_until
from tests.test_calendar import Team, team

# Ten days of a campaign: 25.00 a click (in minor units), a 2% click-through rate.
TOTALS = {
    "spend": Total(value="100000", days_reported=10, days=10),
    "impressions": Total(value="200000", days_reported=10, days=10),
    "clicks": Total(value="4000", days_reported=10, days=10),
}
REACH = "00000000-0000-7000-8000-000000000001"
COST = "00000000-0000-7000-8000-000000000002"


def goal(key: str, floor: str | None = None, currency: str | None = None) -> Goal:
    return Goal(kpi_key=key, kpi_version=1, floor=floor, currency=currency)


def reach(weight: str = "0.5", floor: str | None = None) -> Objective:
    return Objective(
        objective_id=REACH, name="Reach", weight=weight, goals=[goal("impressions", floor)]
    )


def cost(weight: str = "0.5", floor: str | None = None) -> Objective:
    return Objective(
        objective_id=COST, name="Cheap clicks", weight=weight, goals=[goal("cpc", floor, "INR")]
    )


def inputs(
    *objectives: Objective,
    totals: dict[str, Total] | None = None,
    previous: Previous | None = None,
    margin: str = "1.0",
) -> Inputs:
    return Inputs(
        currency="INR",
        totals=TOTALS if totals is None else totals,
        objectives=list(objectives),
        weights_version=3,
        previous=previous,
        model=Model(margin=margin),
    )


def by_name(r: scoring.Scored) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in r.candidates}


def before(challenger: str | None, streak: int) -> Previous:
    return Previous(decision_id="d-1", challenger=challenger, streak=streak)


def test_keep_scores_zero_and_the_weights_decide_the_leader() -> None:
    r = score(inputs(reach("1")))
    c = by_name(r)
    assert c["keep"]["score"] == "0.000000"
    # More budget buys more impressions (with diminishing returns), far more than the
    # uncertainty of the campaign's own average; a pause loses them all.
    assert Decimal(c["scale_up"]["score"]) > 1 > 0 > Decimal(c["scale_down"]["score"])
    assert Decimal(c["pause"]["score"]) < Decimal(c["scale_down"]["score"])
    assert r.challenger == "scale_up"

    # Clicks get dearer as the budget grows: an objective on cost per click prefers less.
    r = score(inputs(cost("1")))
    c = by_name(r)
    assert Decimal(c["scale_down"]["score"]) > 1
    assert Decimal(c["scale_up"]["score"]) < 0
    [k] = c["scale_down"]["kpis"]
    assert (k["kpi_key"], k["status"], k["expected"]["classification"]) == (
        "cpc",
        "scored",
        "forecast",
    )
    assert Decimal(k["change"]) < 0 < Decimal(k["z"])
    [kept] = c["keep"]["kpis"]
    assert (kept["expected"]["value"], kept["expected"]["classification"]) == (
        "25.000000",
        "calculated",
    )
    # Under a pause nothing is delivered: a rate is not applicable, never zero.
    [p] = c["pause"]["kpis"]
    assert (p["status"], p["expected"]["value"], p["z"]) == ("not_applicable", None, None)
    assert r.challenger == "scale_down"


def test_a_new_choice_must_beat_keep_by_the_margin_twice_in_a_row() -> None:
    first = score(inputs(cost("1")))
    assert (first.kind, first.chosen, first.challenger, first.streak) == (
        "hold",
        "keep",
        "scale_down",
        1,
    )
    assert "needs 2" in first.rationale
    second = score(inputs(cost("1"), previous=before("scale_down", 1)))
    assert (second.kind, second.chosen, second.streak) == ("change", "scale_down", 2)
    assert second.expected_outcome is not None
    assert second.expected_outcome["candidate"] == "scale_down"
    assert second.expected_outcome["spend_per_day_minor"] == 8_000
    # A different leader last time starts the count again.
    other = score(inputs(cost("1"), previous=before("scale_up", 1)))
    assert (other.chosen, other.streak) == ("keep", 1)
    # An evaluation in between with no challenger (or too little data) breaks the run.
    broken = score(inputs(cost("1"), previous=before(None, 0)))
    assert (broken.chosen, broken.streak) == ("keep", 1)
    # Not beating keep by the margin is no challenge at all.
    lead = Decimal(by_name(first)["scale_down"]["score"])
    held = score(inputs(cost("1"), previous=before("scale_down", 1), margin=str(lead + 1)))
    assert (held.kind, held.chosen, held.challenger, held.streak) == ("hold", "keep", None, 0)
    assert "no candidate beat keeping it by the margin" in held.rationale


def test_floors_are_never_traded_away() -> None:
    # Reach matters most, but clicks must cost at most 24.00: keep (25.00) and more budget
    # are past the floor; less budget (about 23.90) keeps it, chosen at once.
    r = score(inputs(reach("0.9"), cost("0.1", floor="24")))
    c = by_name(r)
    assert Decimal(c["scale_up"]["score"]) > Decimal(c["scale_down"]["score"])
    assert (c["keep"]["status"], c["scale_up"]["status"]) == ("excluded", "excluded")
    assert "past the floor of 24" in c["scale_up"]["reason"]
    assert c["scale_down"]["status"] == "scored"
    [f] = c["scale_down"]["floors"]
    assert (f["status"], f["floor"]) == ("kept", "24")
    assert (r.kind, r.chosen, r.streak) == ("change", "scale_down", 1)
    assert "never traded away" in r.rationale

    # A floor even less budget cannot keep: only a pause, which delivers nothing to judge.
    r = score(inputs(reach("0.9"), cost("0.1", floor="20")))
    c = by_name(r)
    assert [n for n, x in c.items() if x["status"] == "excluded"] == [
        "keep",
        "scale_down",
        "scale_up",
    ]
    assert c["pause"]["floors"][0]["status"] == "not_applicable"
    assert (r.kind, r.chosen) == ("change", "pause")

    # A floor on a total over the objective's period is not judged by one campaign's day.
    r = score(inputs(reach("1", floor="99999999")))
    assert by_name(r)["keep"]["floors"][0]["status"] == "not_checked"
    assert by_name(r)["keep"]["status"] == "scored"


def test_missing_numbers_are_unavailable_never_zero() -> None:
    no_clicks = {k: v for k, v in TOTALS.items() if k != "clicks"}
    r = score(inputs(cost("1"), totals=no_clicks))
    assert (r.kind, r.chosen) == ("insufficient_data", None)
    assert r.reasons[0]["code"] == "nothing_to_score"
    [k] = by_name(r)["keep"]["kpis"]
    assert (k["status"], k["expected"]["status"], k["expected"]["value"]) == (
        "unavailable",
        "unavailable",
        None,
    )
    assert "clicks" in k["reason"]
    # One objective it cannot score, one it can: the reason is kept, the other still counts.
    r = score(inputs(reach("0.5"), cost("0.5"), totals=no_clicks))
    assert r.kind == "hold"
    assert by_name(r)["scale_up"]["weight_covered"] == "0.5"
    assert [x["code"] for x in r.reasons] == ["not_scored"]
    # A real zero is a zero: no clicks yet gives no known uncertainty for cost per click.
    zero = {**TOTALS, "clicks": Total(value="0", days_reported=10, days=10)}
    [k] = by_name(score(inputs(cost("1"), totals=zero)))["keep"]["kpis"]
    assert k["status"] == "unavailable"


def test_a_swap_is_skipped_without_ad_sets() -> None:
    swap = by_name(score(inputs(reach())))["swap"]
    assert (swap["status"], swap["score"]) == ("skipped", None)
    assert "ad sets" in swap["reason"]


def test_replaying_the_stored_inputs_gives_the_same_scores_and_choice() -> None:
    inp = inputs(reach("0.7"), cost("0.3", floor="30"), previous=before("scale_up", 1))
    first = score(inp)
    stored = Inputs.model_validate_json(inp.model_dump_json())
    again = score(stored)
    assert again == first
    assert (first.kind, first.chosen) == ("change", "scale_up")


# Through the database and the API.


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


OBJ = {"priority": 2, "timeframe_start": "2027-01-01", "timeframe_end": "2027-12-31"}


async def weighted(t: Team, cpc_floor: str | None = None) -> dict[str, str]:
    ids = {}
    for name, category, target in (
        ("Reach more travellers", "brand_awareness", {"kpi_key": "impressions"}),
        ("Cheaper clicks", "website_traffic", {"kpi_key": "cpc", "currency": "INR"}),
    ):
        r = await t.call(
            "owner", "POST", "/objectives", {**OBJ, "name": name, "category": category}
        )
        assert r.status_code == 201, r.text
        ids[target["kpi_key"]] = r.json()["id"]
        higher = target["kpi_key"] == "impressions"
        values = {
            "baseline_value": "100" if higher else "30",
            "target_value": "200" if higher else "0.01",
            "floor_value": None if higher else cpc_floor,
        }
        put = await t.call(
            "owner", "PUT", f"/objectives/{ids[target['kpi_key']]}/targets", {**target, **values}
        )
        assert put.status_code == 200, put.text
    listed = await t.call("owner", "GET", "/objectives")
    raw = {o["id"]: 0 for o in listed.json() if o["status"] == "active"}
    raw |= {ids["impressions"]: 80, ids["cpc"]: 20}
    w = await t.call("owner", "PUT", "/objective-weights", {"raw_weights": raw})
    assert w.status_code == 200, w.text
    return ids


async def evaluated(
    t: Team, test_db: DbHandles, c: dict[str, Any], day: date, margin: str = "1.0"
) -> OptimizationDecision:
    async with tenant_session(system(t), test_db.app_maker) as session:
        d = await scoring.evaluate(
            session, system(t), UUID(t.brand), UUID(c["id"]), margin=Decimal(margin), now=noon(day)
        )
        session.expunge(d)
        return d


@pytest.mark.integration
async def test_a_running_campaign_is_scored_held_then_changed_and_replays_the_same(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await weighted(t)
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    first = date.fromisoformat(c["first_day"])
    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)

    one = await evaluated(t, test_db, c, later)
    assert one.gate["status"] == "passed", one.gate["missing"]
    assert (one.kind, one.status, one.chosen, one.challenger, one.streak) == (
        "hold",
        "proposed",
        "keep",
        "scale_up",
        1,
    )
    assert one.weights_version == 1
    assert one.method_versions["decision_score"] == "decision_score@1"
    assert one.method_versions["sufficiency_gate"] == "sufficiency_gate@1"
    assert sorted(one.method_versions["kpis"]) == ["cpc@1", "impressions@1"]
    assert any(r.startswith("observation:") for r in one.data_refs)
    assert f"ad_campaign:{c['id']}" in one.data_refs
    assert (one.action_request_id, one.observed_outcome, one.data_realm) == (None, None, "demo")

    two = await evaluated(t, test_db, c, later)
    assert (two.kind, two.chosen, two.challenger, two.streak) == (
        "change",
        "scale_up",
        "scale_up",
        2,
    )
    assert two.inputs["previous"]["decision_id"] == str(one.id)
    assert two.expected_outcome is not None
    assert two.expected_outcome["candidate"] == "scale_up"

    # P8 exit criterion 4: replaying each stored decision over its stored inputs.
    async with tenant_session(system(t), test_db.app_maker) as session:
        stored = list(
            await session.scalars(
                select(OptimizationDecision).order_by(OptimizationDecision.evaluated_at)
            )
        )
        events = list(
            await session.scalars(
                select(AuditEvent.data)
                .where(AuditEvent.action == scoring.PROPOSED)
                .order_by(AuditEvent.seq)
            )
        )
    assert len(stored) == 2
    for d in stored:
        again = scoring.replay(d)
        assert again is not None
        assert again.candidates == d.candidates
        assert (again.chosen, again.challenger, again.streak, again.kind) == (
            d.chosen,
            d.challenger,
            d.streak,
            d.kind,
        )
        assert again.expected_outcome == d.expected_outcome
    assert [e["kind"] for e in events] == ["hold", "change"]

    # Through the API: listed newest first, one by id, a viewer may read.
    r = await t.call("viewer", "GET", f"/optimization-decisions?ad_campaign_id={c['id']}")
    assert r.status_code == 200, r.text
    assert [d["id"] for d in r.json()] == [str(two.id), str(one.id)]
    got = await t.call("viewer", "GET", f"/optimization-decisions/{two.id}")
    assert got.status_code == 200, got.text
    body = got.json()
    assert (body["kind"], body["chosen"], body["gate"]["passed"]) == ("change", "scale_up", True)
    up = next(x for x in body["candidates"] if x["name"] == "scale_up")
    assert {k["expected"]["classification"] for k in up["kpis"]} == {"forecast"}


@pytest.mark.integration
async def test_a_floor_excludes_keep_and_the_choice_comes_at_once(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await weighted(t, cpc_floor="0.02")
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    first = date.fromisoformat(c["first_day"])
    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)
    d = await evaluated(t, test_db, c, later)
    status = {x["name"]: x["status"] for x in d.candidates}
    assert status == {
        "keep": "excluded",
        "scale_down": "excluded",
        "scale_up": "excluded",
        "pause": "scored",
        "swap": "skipped",
    }
    assert (d.kind, d.chosen, d.streak) == ("change", "pause", 1)


@pytest.mark.integration
async def test_too_little_data_proposes_nothing_and_decisions_stay_in_their_organization(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    await weighted(t)
    _, c = await drafted(t, test_db)
    path = f"/ad-campaigns/{c['id']}/optimization-decisions"
    assert (await t.call("viewer", "POST", path)).status_code == 403
    r = await t.call("marketer", "POST", path)
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["kind"], d["chosen"], d["candidates"], d["expected_outcome"]) == (
        "insufficient_data",
        None,
        [],
        None,
    )
    assert d["gate"]["status"] == "insufficient_data"
    assert {m["code"] for m in d["gate"]["missing"]} >= {"impressions", "learning_period"}
    assert d["reasons"][0]["code"] == "gate"
    assert d["rationale"].startswith("Not enough data")
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(OptimizationDecision, UUID(d["id"]))
        assert row is not None
        assert scoring.replay(row) is None

    other = await team(client, test_db)
    h = auth(other.subs["owner"])
    # Another organization: neither its own brand path nor this one's reaches the row.
    for base in (other.base, t.base):
        got = await client.get(f"{base}/optimization-decisions/{d['id']}", headers=h)
        assert got.status_code in (403, 404)
        made = await client.post(f"{base}{path}", headers=h)
        assert made.status_code in (403, 404)
    listed = await client.get(f"{other.base}/optimization-decisions", headers=h)
    assert listed.status_code == 200
    assert listed.json() == []
    unknown = await t.call("viewer", "GET", f"/optimization-decisions/{other.brand}")
    assert unknown.status_code == 404
