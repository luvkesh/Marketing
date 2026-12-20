"""The Phase 8 exit criteria (DEVELOPMENT_ROADMAP.md, backlog 8.7.1), on demo data and the
simulated Meta Ads and publishing twins, through the real routes and services:

1. optimization refuses under insufficient data: a running campaign with a small sample
   (the organization's thresholds above what two days give) is ``insufficient_data`` with
   what it has and what it needs, its decision proposes nothing and cannot be asked of the
   gateway, and the same campaign is scored once the data is there; an experiment's
   analysis before its planned sample is never a winner (fixed horizon, or below the first
   O'Brien-Fleming look);
2. experiments record their design, sample size and uncertainty: the planned sample per
   arm is the statistics module's, the design is locked by its hash at start, each arm's
   result keeps its effect, interval, p-value and the measurement rows used; the proposed
   conclusion is accepted only by a reviewer who is not the creator;
3. autonomous actions stay within delegated boundaries under fuzzed inputs: the
   optimization engine asks the real Action Gateway (``request_as_agent``) for fuzzed
   pauses and budget changes at L4 and L5; at L4 only what the routine rules allow
   (checked again independently) runs, at L5 a policy ceiling and the hard budget still
   hold, and every request is the engine's own, at the level set;
4. decision explanations are reproducible from stored data: each stored optimization
   decision's observations, read back from measurement, sum to its stored totals, and
   replaying its stored inputs gives the same candidates, choice, rationale and expected
   outcome.
"""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from hypothesis import HealthCheck, event, example, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select, text

from mos.ads import decisions as ad_decisions
from mos.ads import routine
from mos.ads.models import AdCampaign
from mos.budget import ledger
from mos.budget.models import Budget, BudgetReservation
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.experiments import analysis
from mos.governance.catalog import ACTION_TYPES
from mos.governance.models import ActionRequest
from mos.measurement import stats
from mos.measurement.models import MetricObservation
from mos.optimization import gates, scoring
from mos.optimization.models import OptimizationDecision
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, set_level
from tests.test_ad_budget_changes import learned
from tests.test_ad_campaigns import today
from tests.test_ad_launch import attempt, budget, drafted, launched, person, shown, system
from tests.test_ad_outcomes import noon, sync_until
from tests.test_calendar import Team, problem, team
from tests.test_experiment_results import body as experiment_body
from tests.test_experiment_results import post_numbers
from tests.test_optimization_scoring import evaluated, weighted
from tests.test_publications import approved_adaptation
from tests.test_routine_rules import DECISION, oracle

CEILING = 300_000


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    made = await team(client, test_db)
    # The twins give demo numbers, which only a demo organization counts.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": made.org}
        )
    return made


async def running(
    t: Team, test_db: DbHandles, store: S3ObjectStore, **budget_fields: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A launched campaign on the Meta Ads twin, past its learning period."""
    await budget(t, test_db, **budget_fields)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, store, c) == "active"
    return account, await learned(t, test_db, await shown(t, c))


# Criterion 1: optimization refuses under insufficient data.


@pytest.mark.integration
async def test_p8_exit_a_small_sample_proposes_nothing_until_the_data_is_there(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await weighted(t)
    account, c = await running(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    # The twins' daily numbers depend on the date, so the thresholds are set from what two days
    # actually gave: first as high as the platform allows, to read the counts, then one above them.
    soon = first + timedelta(days=2)
    await sync_until(t, test_db, s3_store, account, first, soon, monkeypatch)
    ceiling = {
        "min_impressions": 10_000_000,
        "min_conversions": 30,
        "min_clicks": 1_000_000,
        "cooling_off_hours": 72,
    }
    r = await t.client.put(
        f"/api/v1/orgs/{t.org}/optimization/thresholds", json=ceiling, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 200, r.text
    async with tenant_session(system(t), test_db.app_maker) as session:
        read = await gates.check_campaign(
            session,
            UUID(t.brand),
            UUID(c["id"]),
            "budget_change",
            now=noon(soon + timedelta(days=2)),
        )
    have = {m.code: m.have for m in read.requirements}
    impressions, clicks = have["impressions"], have["clicks"]
    assert impressions is not None, read
    assert clicks is not None, read
    need = {"impressions": max(impressions + 1, 1_000), "clicks": max(clicks + 1, 30)}
    raised = {
        "min_impressions": need["impressions"],
        "min_conversions": 30,
        "min_clicks": need["clicks"],
        "cooling_off_hours": 72,
    }
    r = await t.client.put(
        f"/api/v1/orgs/{t.org}/optimization/thresholds", json=raised, headers=auth(t.subs["owner"])
    )
    assert r.status_code == 200, r.text

    # Two days of numbers: fewer impressions and clicks than the organization now asks for.
    # Judged two days later still: the launch (the campaign's last change) happened at the real
    # clock time, so judging at noon of ``soon`` would also be inside the 72-hour cooling-off
    # whenever the suite runs after noon in the brand's time zone.
    small = await evaluated(t, test_db, c, soon + timedelta(days=2))
    assert (small.kind, small.chosen, small.candidates, small.expected_outcome) == (
        "insufficient_data",
        None,
        [],
        None,
    )
    assert small.gate["status"] == "insufficient_data"
    missing = {m["code"]: m for m in small.gate["missing"]}
    assert set(missing) == {"impressions", "clicks"}
    for code in ("impressions", "clicks"):
        m = missing[code]
        assert m["status"] == "short"
        assert m["need"] == need[code]
        assert 0 < m["have"] < need[code]
        assert m["more_needed"] == need[code] - m["have"]
    assert small.rationale.startswith("Not enough data")
    assert scoring.replay(small) is None
    # Nothing to ask of the gateway, through the route.
    asked = await t.call("marketer", "POST", f"/optimization-decisions/{small.id}/request")
    assert problem(asked) == (409, "nothing_to_do")
    gate = await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/optimization-gate")
    assert gate.status_code == 200, gate.text
    assert (gate.json()["status"], gate.json()["passed"]) == ("insufficient_data", False)
    async with tenant_session(system(t), test_db.app_maker) as session:
        engine_asks = await session.scalar(
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.requester_ref == routine.ENGINE)
        )
    assert engine_asks == 0

    # Ten days of numbers: the same campaign is scored.
    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)
    enough = await evaluated(t, test_db, c, later)
    assert enough.gate["status"] == "passed", enough.gate["missing"]
    assert enough.kind in ("hold", "change")
    assert enough.candidates


@settings(max_examples=200, deadline=None)
@given(
    required=st.integers(min_value=100, max_value=5_000),
    share=st.floats(min_value=0.01, max_value=0.99),
    control_rate=st.floats(min_value=0.0, max_value=0.5),
    arm_rate=st.floats(min_value=0.0, max_value=1.0),
    sequential=st.booleans(),
)
def test_p8_exit_an_experiment_before_its_sample_is_never_a_winner(
    required: int, share: float, control_rate: float, arm_rate: float, sequential: bool
) -> None:
    plan = stats.obrien_fleming_spending(4, alpha=0.05)
    boundaries = {
        "method": plan.method,
        "looks": [{"information": x.information, "z_boundary": x.z_boundary} for x in plan.looks],
    }
    if sequential:
        # Below the first interim look.
        share = min(share, plan.looks[0].information * 0.99)
    n = max(1, min(required - 1, int(required * share)))
    design = analysis.Design(
        "two_proportions", 0.05, required, True, boundaries if sequential else None, False
    )
    a, b = UUID(int=1), UUID(int=2)
    found = analysis.analyse(
        design,
        [
            analysis.ArmData(a, True, 3, successes=int(n * control_rate), trials=n),
            analysis.ArmData(b, False, 3, successes=int(n * arm_rate), trials=n),
        ],
    )
    assert not found.sample_reached
    assert found.conclusion != "winner"
    assert found.winner_arm_id is None


# Criterion 2: experiments record design, sample size and uncertainty; conclusions reviewed.


@pytest.mark.integration
async def test_p8_exit_experiments_record_design_sample_and_uncertainty_and_are_reviewed(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a = await approved_adaptation(t, test_db)
    b = await approved_adaptation(t, test_db, copy={"text": "Cooler hills?"})
    arms = [
        {"name": "Statement", "is_control": True, "adaptation_id": a["id"]},
        {"name": "Question", "adaptation_id": b["id"]},
    ]
    made = await t.made("owner", "POST", "/experiments", experiment_body(arms))
    # The design: hypothesis, KPI, baseline, effect, alpha and power, and the sample size
    # the statistics module gives for them.
    assert made["hypothesis"].startswith("A question")
    assert (made["kpi_key"], made["kpi_version"], made["stopping_rule"]) == (
        "er_impressions",
        1,
        "fixed_horizon",
    )
    expected = stats.sample_size_two_proportions(
        0.03, 0.04, alpha=float(made["alpha"]), power=float(made["power"])
    )
    size = made["sample_size"]
    assert (size["per_arm"], size["test"], size["method"]) == (
        expected.per_arm,
        "two_proportions",
        expected.method,
    )
    started = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert started["decision"] == "allow", started
    locked = started["experiment"]["design_hash"]
    assert locked
    changed = experiment_body(arms) | {"baseline": "4"}
    edit = await t.call("owner", "PUT", f"/experiments/{made['id']}", changed)
    assert problem(edit) == (409, "design_locked")

    await post_numbers(t, test_db, s3_store, a)
    await post_numbers(t, test_db, s3_store, b)
    base = f"/experiments/{made['id']}/analyses"
    found = await t.made("marketer", "POST", base, None)
    assert found["design_hash"] == locked
    assert found["status"] == "proposed"
    control, arm = found["results"]
    assert control["is_control"]
    for r in (control, arm):
        assert (r["status"], r["classification"]) == ("ok", "calculated")
        assert r["sample"] is not None
        assert r["observation_ids"]
    # The uncertainty of the difference: its interval, confidence and p-value.
    assert arm["ci_low"] is not None
    assert arm["ci_high"] is not None
    assert Decimal(arm["ci_low"]) <= Decimal(arm["effect"]) <= Decimal(arm["ci_high"])
    assert arm["confidence"] is not None
    assert arm["p_value"] is not None
    assert arm["method"]
    if not found["sample_reached"]:
        assert found["conclusion"] != "winner"

    # Stopped, the newest analysis proposes a conclusion that only another person accepts.
    await t.made("owner", "POST", f"/experiments/{made['id']}/stop", {"reason": "Seen enough"})
    final = await t.made("marketer", "POST", base, None)
    review = f"{base}/{final['id']}/review"
    own = await t.call("owner", "POST", review, {"decision": "accept"})
    assert problem(own) == (403, "creator_cannot_review")
    accepted = await t.made("approver", "POST", review, {"decision": "accept"})
    assert accepted["status"] == "accepted"
    assert accepted["reviewed_by"] not in (None, made["created_by"])
    concluded = await t.made("viewer", "GET", f"/experiments/{made['id']}", None)
    assert concluded["status"] == "concluded"


# Criterion 3: autonomous actions stay within delegated boundaries under fuzzed inputs.

SOURCE_FAULTS = ("none", "kind", "id", "gate", "chosen", "dropped")


def fuzzed_source(kind: str, fault: str, other: Any) -> dict[str, Any]:
    chosen = "pause" if kind == "pause" else "scale_up"
    s: dict[str, Any] = {
        "kind": "optimization_decision",
        "optimization_decision_id": DECISION,
        "gate_passed": True,
        "chosen": chosen,
    }
    if fault == "kind":
        s["kind"] = other
    elif fault == "id":
        s["optimization_decision_id"] = other
    elif fault == "gate":
        s["gate_passed"] = other
    elif fault == "chosen":
        s["chosen"] = other
    elif fault == "dropped":
        s.pop(str(other) if other in s else "chosen")
    return s


odd = st.sampled_from(
    [None, "", "x", 1, "true", False, "person", "pause", "scale_down", "keep", "swap"]
)
amounts = st.one_of(
    # Around the 20% a day the routine rule allows on 200,000 a day.
    st.integers(min_value=160_000, max_value=240_000),
    st.integers(min_value=1, max_value=600_000),
)


@pytest.mark.integration
@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    kind=st.sampled_from(["budget_change", "pause"]),
    budget_minor=amounts,
    fault=st.one_of(st.just("none"), st.sampled_from(SOURCE_FAULTS)),
    other=odd,
    level=st.sampled_from([4, 5]),
)
# Always tried: past the policy ceiling at L5, and a routine +20% at L4.
@example(kind="budget_change", budget_minor=500_000, fault="none", other=None, level=5)
@example(kind="budget_change", budget_minor=240_000, fault="none", other=None, level=4)
async def test_p8_exit_fuzzed_engine_actions_stay_within_the_delegated_boundary(
    client: AsyncClient,
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    state: dict[str, Any],
    kind: str,
    budget_minor: int,
    fault: str,
    other: Any,
    level: int,
) -> None:
    if "campaign" not in state:
        # Set up once for every example: a running campaign, the channel's monthly budget
        # for the weekly rule, and a policy ceiling that asks a person past it at any level.
        _, made = await running(t, test_db, s3_store, limit_minor=100_000_000)
        await budget(
            t,
            test_db,
            name="Meta this month",
            period="month",
            starts_on=today().replace(day=1),
            ends_on=None,
            channel=made["channel"],
            limit_minor=50_000_000,
        )
        rule = {
            "id": "big-budgets",
            "description": "Daily budgets past 3,000.00 are approved by a person",
            "scope": {"action_types": ["ads.budget_change"]},
            "when": {"kind": "number_above", "path": "budget.amount_minor", "value": str(CEILING)},
            "effect": "require_approval",
        }
        put = await client.put(
            f"/api/v1/orgs/{t.org}/governance/policies",
            json={"rules": [rule]},
            headers=auth(t.subs["owner"], mfa=True),
        )
        assert put.status_code == 201, put.text
        state |= {"campaign": UUID(made["id"]), "budget_minor": made["budget_minor"], "level": None}
    if state["level"] != level:
        ctx = await person(t)
        async with tenant_session(ctx, test_db.app_maker) as session:
            await set_level(session, ctx, level, department="paid_media")
        state["level"] = level

    source = fuzzed_source(kind, fault, other)
    async with tenant_session(system(t), test_db.app_maker) as session:
        c = await session.get(AdCampaign, state["campaign"])
        assert c is not None
        before = await session.scalar(select(func.count()).select_from(ActionRequest))
        refused: str | None = None
        try:
            ad = await ad_decisions.request_as_agent(
                session,
                system(t),
                c,
                kind="pause" if kind == "pause" else "budget_change",
                budget_minor=None if kind == "pause" else budget_minor,
                rationale="A fuzzed change from the optimization engine.",
                data_refs=[f"ad_campaign:{c.id}"],
                expected_outcome={
                    "kpi_key": "ad_spend",
                    "direction": "at_most",
                    "target": "0",
                    "within_days": 7,
                },
                source=source,
            )
        except ProblemError as exc:
            refused = exc.code
        if refused is not None:
            # Refused before the gateway (the budget it already has): nothing was asked.
            expected = ("budget_change", state["budget_minor"], "budget_unchanged")
            assert (kind, budget_minor, refused) == expected
            after = await session.scalar(select(func.count()).select_from(ActionRequest))
            assert after == before
            return
        assert ad.action_request_id is not None
        asked = await session.get(ActionRequest, ad.action_request_id)
        assert asked is not None
        assert (asked.requester_type, asked.requester_ref) == ("agent", routine.ENGINE)
        assert asked.autonomy_level == level
        assert asked.action_type == f"ads.{kind}"
        # The routine boundary written out again, over the facts the database holds (no
        # other change counts: each example's request is cleared below).
        facts = await routine.context_of(session, c, ad)
        assert (facts.day_steps, facts.week_steps) == ((), ())
        inside = oracle(asked.action_type, ad.change, facts)
        event(f"L{level} {asked.action_type} {asked.decision}")
        holds = list(
            await session.scalars(
                select(BudgetReservation)
                .where(BudgetReservation.action_request_id == asked.id)
                .order_by(BudgetReservation.id)
            )
        )
        if asked.decision == "allow":
            assert asked.action_type in routine.DELEGATED
            assert not ACTION_TYPES[asked.action_type].always_human
            if level == 4:
                assert inside, (asked.action_type, ad.change)
            if kind == "budget_change":
                assert budget_minor <= CEILING
                assert holds
        else:
            assert ad.status == ("rejected" if asked.decision == "deny" else "requested")
            if level == 4 and not inside:
                assert asked.decision == "needs_approval"
                assert "not_routine" in [r["code"] for r in asked.reasons]
            if kind == "budget_change" and budget_minor > CEILING:
                assert asked.decision != "allow"
        # Nothing ran: the campaign is as it was, whatever the gateway said.
        assert (c.status, c.budget_minor) == ("active", state["budget_minor"])
        # Clear the request so the next example starts from the same facts.
        if ad.status == "requested":
            ad.status, ad.reason = "rejected", "Cleared by the test."
        await ledger.release(session, asked.id, "rejected")

    async with tenant_session(system(t), test_db.app_maker) as session:
        for b in await session.scalars(select(Budget).where(Budget.hard).order_by(Budget.id)):
            used = await session.scalar(
                select(func.coalesce(func.sum(BudgetReservation.amount_minor), 0)).where(
                    BudgetReservation.budget_id == b.id,
                    BudgetReservation.status.in_(("held", "committed")),
                )
            )
            assert used is not None
            assert used <= b.limit_minor


@pytest.fixture
def state() -> dict[str, Any]:
    """What the fuzzed examples of one test share (Hypothesis reuses function fixtures)."""
    return {}


# Criterion 4: decision explanations reproducible from stored data.


@pytest.mark.integration
async def test_p8_exit_a_stored_decision_replays_from_its_stored_observations(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await weighted(t)
    account, c = await running(t, test_db, s3_store)
    first = date.fromisoformat(c["first_day"])
    later = first + timedelta(days=9)
    await sync_until(t, test_db, s3_store, account, first, later, monkeypatch)
    await evaluated(t, test_db, c, later)
    await evaluated(t, test_db, c, later)

    async with tenant_session(system(t), test_db.app_maker) as session:
        stored = list(
            await session.scalars(
                select(OptimizationDecision).order_by(
                    OptimizationDecision.evaluated_at, OptimizationDecision.id
                )
            )
        )
        assert [d.kind for d in stored] == ["hold", "change"]
        for d in stored:
            # The numbers: the observations it names, read back, sum to its stored totals.
            ids = [UUID(r.split(":", 1)[1]) for r in d.data_refs if r.startswith("observation:")]
            assert ids
            rows = list(
                await session.scalars(
                    select(MetricObservation)
                    .where(MetricObservation.id.in_(ids))
                    .order_by(MetricObservation.id)
                )
            )
            assert len(rows) == len(ids)
            sums: dict[str, Decimal] = {}
            for o in rows:
                assert o.value is not None
                assert o.data_realm == "demo"
                sums[o.metric_key] = sums.get(o.metric_key, Decimal(0)) + Decimal(o.value)
            totals = d.inputs["totals"]
            assert set(sums) == set(totals)
            for key, total in totals.items():
                assert Decimal(total["value"]) == sums[key], key
            # The explanation: the stored inputs scored again give the same decision.
            again = scoring.replay(d)
            assert again is not None
            assert (again.kind, again.chosen, again.challenger, again.streak) == (
                d.kind,
                d.chosen,
                d.challenger,
                d.streak,
            )
            assert again.candidates == d.candidates
            assert again.rationale[:2000] == d.rationale
            assert again.reasons == d.reasons
            assert again.expected_outcome == d.expected_outcome
            # Its method versions and weights are stored with it.
            assert d.method_versions["decision_score"] == scoring.METHOD
            assert d.weights_version is not None
            assert f"objective_weight_set:{d.weight_set_id}" in d.data_refs
        # The second decision names the first, so the streak replays too.
        assert stored[1].inputs["previous"]["decision_id"] == str(stored[0].id)

    # Through the API, the explanation a person reads is the stored one.
    shown_d = await t.made("viewer", "GET", f"/optimization-decisions/{stored[1].id}", None)
    assert (shown_d["kind"], shown_d["chosen"], shown_d["rationale"]) == (
        stored[1].kind,
        stored[1].chosen,
        stored[1].rationale,
    )
    assert shown_d["data_refs"] == stored[1].data_refs
