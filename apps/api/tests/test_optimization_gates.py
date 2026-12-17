"""The sufficiency gate (backlog 8.2.1, AUTONOMY_POLICY.md §5, P8 exit criterion 1): too
little data, a platform still learning or a change made within the cooling-off gives
``insufficient_data`` with each requirement not met, what it has and what it needs; missing
inputs are unavailable, never zero; a safety pause is never held by a cooling-off; the
thresholds are the organization's, never below the platform minimums."""

import typing
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select

from mos.api.optimization_routes import Change
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.optimization import gates
from mos.optimization.gates import PLATFORM_MINIMUMS, Arm, Count, Thresholds, judge
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_decisions import decide, run
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system
from tests.test_ad_outcomes import noon, sync_until
from tests.test_calendar import Team, team

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
LEARNED = NOW - timedelta(days=1)


def arm(impressions: int | None, conversions: int | None, clicks: int | None = None) -> Arm:
    def c(v: int | None) -> Count:
        return Count(v, None if v is not None else "not reported", 7, 7)

    return Arm("camp-1", c(impressions), c(conversions), c(clicks))


def gate(
    *arms: Arm,
    traffic: bool = False,
    learning_until: datetime | None = LEARNED,
    last_change: tuple[str, datetime] | None = None,
    change: str = "budget_change",
    limits: Thresholds = PLATFORM_MINIMUMS,
) -> gates.GateResult:
    return judge(
        list(arms),
        limits,
        traffic=traffic,
        learning_until=learning_until,
        last_change=last_change,
        change=change,
        now=NOW,
    )


def test_the_route_s_changes_are_the_gate_s() -> None:
    assert typing.get_args(Change) == gates.CHANGES


def test_platform_minimums_are_the_policy_s_defaults() -> None:
    assert Thresholds(1_000, 30, 30, 72) == PLATFORM_MINIMUMS


def test_a_small_sample_refuses_with_what_is_missing() -> None:
    r = gate(arm(400, 12))
    assert (r.status, r.passed) == ("insufficient_data", False)
    assert [(m.code, m.status, m.have, m.need, m.more_needed) for m in r.missing] == [
        ("impressions", "short", 400, 1_000, 600),
        ("conversions", "short", 12, 30, 18),
    ]
    assert all(m.arm == "camp-1" for m in r.missing)
    assert gate(arm(1_000, 30)).passed


def test_a_count_not_reported_is_unavailable_never_zero() -> None:
    r = gate(arm(5_000, None))
    assert r.status == "insufficient_data"
    [m] = r.missing
    assert (m.code, m.status, m.have, m.need, m.more_needed) == (
        "conversions",
        "unavailable",
        None,
        30,
        None,
    )
    assert m.reason == "not reported"
    # Zero reported is a real zero: short, not unavailable.
    [z] = gate(arm(5_000, 0)).missing
    assert (z.status, z.have, z.more_needed) == ("short", 0, 30)
    # No arm at all never passes.
    assert gate().status == "insufficient_data"


def test_a_traffic_objective_is_judged_by_clicks() -> None:
    r = gate(arm(2_000, None, 31), traffic=True)
    assert r.passed
    assert [q.code for q in r.requirements] == [
        "impressions",
        "clicks",
        "learning_period",
        "cooling_off",
    ]
    [m] = gate(arm(2_000, 500, 10), traffic=True).missing
    assert (m.code, m.have, m.need) == ("clicks", 10, 30)


def test_every_arm_needs_its_own_sample() -> None:
    r = gate(arm(5_000, 50), Arm("camp-2", Count(900, None), Count(50, None), Count(None)))
    [m] = r.missing
    assert (m.arm, m.code, m.more_needed) == ("camp-2", "impressions", 100)


counts = st.one_of(st.none(), st.integers(min_value=0, max_value=5_000))


@given(impressions=counts, outcomes=counts, traffic=st.booleans())
def test_the_gate_passes_only_with_enough_data_and_says_how_much_more(
    impressions: int | None, outcomes: int | None, traffic: bool
) -> None:
    a = arm(impressions, None if traffic else outcomes, outcomes if traffic else None)
    r = gate(a, traffic=traffic)
    enough = (
        impressions is not None and impressions >= 1_000 and outcomes is not None and outcomes >= 30
    )
    assert r.passed is enough
    assert (r.status == "passed") is enough
    assert r.missing == [q for q in r.requirements if q.status != "met"]
    for m in r.missing:
        assert m.need is not None
        if m.have is None:
            assert (m.status, m.more_needed) == ("unavailable", None)
            assert m.reason
        else:
            assert m.status == "short"
            assert m.have < m.need
            assert m.more_needed == m.need - m.have > 0


@given(
    impressions=st.integers(min_value=0, max_value=50_000),
    conversions=st.integers(min_value=0, max_value=500),
    raise_by=st.integers(min_value=0, max_value=10_000),
)
def test_raised_thresholds_never_pass_what_the_minimums_refuse(
    impressions: int, conversions: int, raise_by: int
) -> None:
    raised = Thresholds(1_000 + raise_by, 30 + raise_by // 100, 30, 72)
    if gate(arm(impressions, conversions), limits=raised).passed:
        assert gate(arm(impressions, conversions)).passed


def test_a_platform_still_learning_holds_the_gate() -> None:
    until = NOW + timedelta(hours=30, minutes=10)
    r = gate(arm(5_000, 50), learning_until=until)
    [m] = r.missing
    assert (m.code, m.status, m.until, m.more_needed, m.unit) == (
        "learning_period",
        "short",
        until,
        31,
        "hours",
    )
    [u] = gate(arm(5_000, 50), learning_until=None).missing
    assert (u.code, u.status) == ("learning_period", "unavailable")
    # A pause waits for enough data too; only the cooling-off spares it.
    assert not gate(arm(5_000, 50), learning_until=until, change="pause").passed


def test_a_recent_change_starts_a_cooling_off_except_for_a_safety_pause() -> None:
    recent = ("ad_decision:abc", NOW - timedelta(hours=10))
    r = gate(arm(5_000, 50), last_change=recent)
    [m] = r.missing
    assert (m.code, m.status, m.have, m.need, m.more_needed, m.ref) == (
        "cooling_off",
        "short",
        10,
        72,
        62,
        "ad_decision:abc",
    )
    assert m.until == recent[1] + timedelta(hours=72)
    assert gate(arm(5_000, 50), last_change=recent, change="pause").passed
    old = ("ad_decision:abc", NOW - timedelta(hours=72))
    assert gate(arm(5_000, 50), last_change=old).passed
    longer = Thresholds(1_000, 30, 30, 96)
    assert not gate(arm(5_000, 50), last_change=old, limits=longer).passed


# Through the database and the API.


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def org_call(t: Team, who: str, method: str, path: str, body: Any = None) -> Response:
    return await t.client.request(
        method, f"/api/v1/orgs/{t.org}{path}", json=body, headers=auth(t.subs[who])
    )


async def checked(
    t: Team, test_db: DbHandles, c: dict[str, Any], now: datetime, change: str = "budget_change"
) -> gates.GateResult:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await gates.check_campaign(session, UUID(t.brand), UUID(c["id"]), change, now=now)


LIMITS = {"min_impressions": 1_000, "min_conversions": 30, "min_clicks": 30}


@pytest.mark.integration
async def test_thresholds_are_the_organization_s_and_never_below_the_platform_s(
    t: Team, client: AsyncClient, test_db: DbHandles
) -> None:
    r = await org_call(t, "viewer", "GET", "/optimization/thresholds")
    assert r.status_code == 200, r.text
    shown_t = r.json()
    assert shown_t["default"] is True
    assert shown_t["thresholds"] == shown_t["platform_minimums"] == PLATFORM_MINIMUMS.as_json()

    raised = {**LIMITS, "min_impressions": 5_000, "cooling_off_hours": 96}
    r = await org_call(t, "marketer", "PUT", "/optimization/thresholds", raised)
    assert r.status_code == 403
    low = {**raised, "min_conversions": 10}
    r = await org_call(t, "owner", "PUT", "/optimization/thresholds", low)
    assert (r.status_code, r.json()["code"]) == (422, "below_platform_minimum")
    assert r.json()["detail"]["field"] == "min_conversions"
    high = {**raised, "cooling_off_hours": 10_000}
    r = await org_call(t, "owner", "PUT", "/optimization/thresholds", high)
    assert r.status_code == 422
    r = await org_call(t, "owner", "PUT", "/optimization/thresholds", raised)
    assert r.status_code == 200, r.text
    assert (r.json()["default"], r.json()["thresholds"]) == (False, raised)
    assert r.json()["updated_by"] is not None
    again = {**raised, "min_clicks": 100}
    r = await org_call(t, "owner", "PUT", "/optimization/thresholds", again)
    assert r.json()["thresholds"] == again

    async with tenant_session(system(t), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent.data)
                .where(AuditEvent.action == gates.THRESHOLDS_SET)
                .order_by(AuditEvent.seq)
            )
        )
    assert [e["before"] for e in events] == [None, raised]
    assert [e["after"] for e in events] == [raised, again]

    other = await team(client, test_db)
    r = await org_call(other, "viewer", "GET", "/optimization/thresholds")
    assert r.json()["default"] is True
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert (await gates.thresholds(session))[1] is None
    # Another organization's token cannot read or set this one's.
    r = await other.client.get(
        f"/api/v1/orgs/{t.org}/optimization/thresholds", headers=auth(other.subs["owner"])
    )
    assert r.status_code in (403, 404)


@pytest.mark.integration
async def test_a_campaign_passes_once_learned_with_enough_data(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    first = date.fromisoformat(c["first_day"])
    learning_until = datetime.fromisoformat(c["learning_until"])

    # Nothing read yet: unavailable, never zero; still learning.
    early = await checked(t, test_db, c, noon(first + timedelta(days=2)))
    assert early.status == "insufficient_data"
    assert early.traffic is True
    by = {m.code: m for m in early.missing}
    assert by["impressions"].status == by["clicks"].status == "unavailable"
    assert by["learning_period"].status == "short"
    assert by["learning_period"].until == learning_until
    assert early.data_realm == "demo"

    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)
    passed = await checked(t, test_db, c, noon(later))
    assert passed.status == "passed", passed.missing
    have = {q.code: q.have for q in passed.requirements}
    assert typing.cast(int, have["impressions"]) >= 1_000
    assert typing.cast(int, have["clicks"]) >= 30

    # The organization raises its bar past what the campaign has.
    need = typing.cast(int, have["impressions"]) + 1
    body = {**LIMITS, "min_impressions": need, "cooling_off_hours": 72}
    r = await org_call(t, "owner", "PUT", "/optimization/thresholds", body)
    assert r.status_code == 200, r.text
    [m] = (await checked(t, test_db, c, noon(later))).missing
    assert (m.code, m.have, m.need, m.more_needed) == ("impressions", need - 1, need, 1)


@pytest.mark.integration
async def test_conversions_the_platform_does_not_report_are_unavailable(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db, objective="OUTCOME_SALES")
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    first = date.fromisoformat(c["first_day"])
    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)
    r = await checked(t, test_db, c, noon(later))
    assert (r.status, r.traffic) == ("insufficient_data", False)
    [m] = r.missing
    assert (m.code, m.status, m.have, m.need) == ("conversions", "unavailable", None, 30)
    assert m.reason is not None
    assert "conversions" in m.reason


@pytest.mark.integration
async def test_an_earlier_change_cools_off_but_an_earlier_pause_does_not(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    _, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)

    def cooling(r: gates.GateResult) -> gates.Requirement:
        return next(q for q in r.requirements if q.code == "cooling_off")

    soon = datetime.now(UTC) + timedelta(minutes=5)
    # The launch is the newest change so far.
    [launch_d] = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")).json()
    assert cooling(await checked(t, test_db, c, soon)).ref == f"ad_decision:{launch_d['id']}"
    paused = await decide(t, c)
    assert paused.status_code == 201, paused.text
    assert await run(t, test_db, s3_store, paused.json()) == "executed"
    # A pause is a safety action: it starts no cooling-off of its own.
    assert cooling(await checked(t, test_db, c, soon)).ref == f"ad_decision:{launch_d['id']}"

    resumed = await decide(t, await shown(t, c), kind="resume")
    assert resumed.status_code == 201, resumed.text
    assert await run(t, test_db, s3_store, resumed.json()) == "executed"
    held = cooling(await checked(t, test_db, c, soon))
    assert (held.status, held.need, held.ref) == (
        "short",
        72,
        f"ad_decision:{resumed.json()['id']}",
    )
    assert held.more_needed is not None
    assert 71 <= held.more_needed <= 72
    # A safety pause is never held by it.
    assert cooling(await checked(t, test_db, c, soon, "pause")).status == "met"
    # Three days on, it is over (the launch's too).
    assert cooling(await checked(t, test_db, c, soon + timedelta(hours=73))).status == "met"


@pytest.mark.integration
async def test_the_gate_route_reads_its_own_brand_only(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, c = await drafted(t, test_db)
    path = f"/ad-campaigns/{c['id']}/optimization-gate"
    r = await t.call("viewer", "GET", path)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["passed"], out["change"]) == (
        "insufficient_data",
        False,
        "budget_change",
    )
    assert out["method"] == gates.METHOD
    assert out["data_realm"] == "demo"
    codes = {m["code"]: m["status"] for m in out["missing"]}
    assert codes == {
        "impressions": "unavailable",
        "clicks": "unavailable",
        "learning_period": "unavailable",
    }
    assert all(m["have"] is None for m in out["missing"])
    r = await t.call("viewer", "GET", f"{path}?change=pause")
    assert r.json()["change"] == "pause"
    r = await t.call("viewer", "GET", f"{path}?change=launch")
    assert r.status_code == 422

    other = await team(client, test_db)
    r = await other.call("viewer", "GET", path)
    assert r.status_code == 404
