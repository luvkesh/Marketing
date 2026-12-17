"""Experiment analysis (backlog 8.1.3; P8 exit 2: design, sample size and uncertainty are
recorded; a creator cannot accept their own conclusion). Each arm's numbers come from
measurement, the statistics from ``mos.measurement.stats``, the proposed conclusion from
code; a reviewer who is not the creator accepts or rejects it."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.connectors.simulated.publishing import POST_METRICS
from mos.core.storage import S3ObjectStore
from mos.experiments import analysis
from mos.measurement import stats
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation
from tests.test_publish_engine import attempt, scheduled

A, B, C = UUID(int=1), UUID(int=2), UUID(int=3)


def shares(
    *arms: tuple[UUID, int, int],
    required: int = 1000,
    higher: bool = True,
    boundaries: dict[str, Any] | None = None,
    stopped: bool = False,
) -> analysis.Analysis:
    design = analysis.Design("two_proportions", 0.05, required, higher, boundaries, stopped)
    data = [
        analysis.ArmData(arm, i == 0, 3, successes=s, trials=n)
        for i, (arm, s, n) in enumerate(arms)
    ]
    return analysis.analyse(design, data)


def test_a_reached_sample_with_a_clear_difference_names_the_winner() -> None:
    found = shares((A, 50, 1000), (B, 90, 1000))
    assert (found.conclusion, found.winner_arm_id, found.sample_reached) == ("winner", B, True)
    control, arm = found.results
    expected = stats.two_proportion_test(50, 1000, 90, 1000)
    assert control.effect is None
    assert control.value == pytest.approx(5.0)
    assert arm.effect == pytest.approx(100 * expected.difference.estimate)
    assert arm.ci_low == pytest.approx(100 * expected.difference.lower)
    assert arm.ci_high == pytest.approx(100 * expected.difference.upper)
    assert arm.p_value == expected.p_value
    beat = stats.probability_b_beats_a(50, 1000, 90, 1000).probability_b_beats_a
    assert arm.probability_beats_control == beat


def test_no_difference_once_reached_and_inconclusive_or_stopped_early_before() -> None:
    assert shares((A, 50, 1000), (B, 52, 1000)).conclusion == "no_difference"
    early = shares((A, 50, 500), (B, 90, 500))
    assert early.conclusion == "inconclusive"
    assert early.reason.startswith("not enough data yet")
    assert early.information == 0.5
    stopped = shares((A, 50, 500), (B, 90, 500), stopped=True)
    assert stopped.conclusion == "stopped_early"


def test_an_obrien_fleming_look_can_stop_for_a_winner_before_the_sample() -> None:
    plan = stats.obrien_fleming_spending(4, alpha=0.05)
    boundaries = {
        "method": plan.method,
        "looks": [{"information": x.information, "z_boundary": x.z_boundary} for x in plan.looks],
    }
    found = shares((A, 25, 500), (B, 90, 500), boundaries=boundaries)
    assert (found.conclusion, found.look, found.winner_arm_id) == ("winner", 2, B)
    # The same numbers below the first look are not enough.
    small = shares((A, 5, 200), (B, 20, 200), boundaries=boundaries)
    assert (small.conclusion, small.look) == ("inconclusive", None)


def test_lower_is_better_and_a_worse_arm_makes_the_control_the_winner() -> None:
    lower = shares((A, 90, 1000), (B, 50, 1000), higher=False)
    assert (lower.conclusion, lower.winner_arm_id) == ("winner", B)
    assert lower.results[1].probability_beats_control == pytest.approx(
        1 - stats.probability_b_beats_a(90, 1000, 50, 1000).probability_b_beats_a
    )
    worse = shares((A, 90, 1000), (B, 50, 1000))
    assert (worse.conclusion, worse.winner_arm_id) == ("winner", A)


def test_several_arms_use_holm_adjusted_p_values() -> None:
    found = shares((A, 50, 1000), (B, 70, 1000), (C, 90, 1000))
    raw = [r.p_value for r in found.results[1:]]
    adjusted = stats.holm_adjust([p or 0.0 for p in raw]).adjusted
    assert [r.p_adjusted for r in found.results[1:]] == list(adjusted)
    assert found.winner_arm_id == C


def test_missing_numbers_are_unavailable_never_zero() -> None:
    design = analysis.Design("two_proportions", 0.05, 100, True, None, False)
    found = analysis.analyse(
        design,
        [
            analysis.ArmData(A, True, 1, successes=5, trials=100),
            analysis.ArmData(B, False, 0, reason="arm Question has no verified published post"),
        ],
    )
    assert found.conclusion == "inconclusive"
    assert found.information == 0.0
    arm = found.results[1]
    assert (arm.status, arm.sample, arm.value, arm.effect) == ("unavailable", None, None, None)
    assert arm.reason == "arm Question has no verified published post"


def test_means_use_welchs_t_test() -> None:
    design = analysis.Design("two_means", 0.05, 3, True, None, False)
    a = tuple(Decimal(v) for v in ("10", "12", "11", "13"))
    b = tuple(Decimal(v) for v in ("20", "22", "21", "23"))
    found = analysis.analyse(
        design, [analysis.ArmData(A, True, 4, values=a), analysis.ArmData(B, False, 4, values=b)]
    )
    expected = stats.welch_t_test_samples([float(x) for x in a], [float(x) for x in b])
    arm = found.results[1]
    assert (arm.effect, arm.p_value, arm.statistic) == (
        expected.difference.estimate,
        expected.p_value,
        expected.t,
    )
    assert arm.probability_beats_control is None
    assert (found.conclusion, found.winner_arm_id) == ("winner", B)
    # No variance in either arm: the test is undefined, so nothing is concluded.
    flat = tuple(Decimal(5) for _ in range(4))
    undefined = analysis.analyse(
        design,
        [analysis.ArmData(A, True, 4, values=flat), analysis.ArmData(B, False, 4, values=flat)],
    )
    assert undefined.conclusion == "inconclusive"


# --- through the API -----------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    made = await team(client, test_db)
    # Simulated platforms give demo numbers, which only a demo organization's experiments
    # count (demo never mixes into live).
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": made.org}
        )
    return made


def body(arms: list[dict[str, Any]]) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    return {
        "name": "Caption A/B",
        "hypothesis": "A question in the first line gets more engagement than a statement.",
        "evidence_refs": ["kpi:er_impressions"],
        "kpi_key": "er_impressions",
        "baseline": "3",
        "minimum_detectable_effect": "1",
        "planned_start": str(today),
        "planned_end": str(today + timedelta(days=30)),
        "arms": arms,
    }


async def post_numbers(
    t: Team, test_db: DbHandles, store: S3ObjectStore, a: dict[str, Any]
) -> None:
    """One published post of the adaptation with its numbers read today."""
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}", a)
    assert (await attempt(t, test_db, store, pub)).status == "published"
    today = str(datetime.now(UTC).date())
    window = {"resource": POST_METRICS, "window_start": today, "window_end": today}
    path = f"/integrations/{pub['integration_account_id']}/sync"
    assert (await t.made("owner", "POST", path, window))["written"] >= 2


@pytest.mark.integration
async def test_results_come_from_measurement_and_a_reviewer_not_the_creator_concludes(
    client: AsyncClient, t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a = await approved_adaptation(t, test_db)
    b = await approved_adaptation(t, test_db, copy={"text": "Cooler hills?"})
    arms = [
        {"name": "Statement", "is_control": True, "adaptation_id": a["id"]},
        {"name": "Question", "adaptation_id": b["id"]},
    ]
    made = await t.made("owner", "POST", "/experiments", body(arms))
    assert made["data_realm"] == "demo"
    base = f"/experiments/{made['id']}/analyses"
    draft = await t.call("owner", "POST", base)
    assert (draft.status_code, draft.json()["code"]) == (409, "not_started")
    started = await t.made("owner", "POST", f"/experiments/{made['id']}/start", None)
    assert started["decision"] == "allow", started

    # No post yet: unavailable with the reason, never zero.
    empty = await t.made("marketer", "POST", base, None)
    assert empty["conclusion"] == "inconclusive"
    assert {r["status"] for r in empty["results"]} == {"unavailable"}
    assert all(r["value"] is None and r["reason"] for r in empty["results"])
    assert empty["design_hash"] == started["experiment"]["design_hash"]

    await post_numbers(t, test_db, s3_store, a)
    await post_numbers(t, test_db, s3_store, b)
    found = await t.made("marketer", "POST", base, None)
    control, arm = found["results"]
    assert control["is_control"]
    assert (control["status"], arm["status"]) == ("ok", "ok")
    assert control["observation_ids"]
    assert arm["observation_ids"]
    expected = stats.two_proportion_test(
        control["successes"], control["sample"], arm["successes"], arm["sample"]
    )
    assert Decimal(arm["effect"]) == round(Decimal(repr(100 * expected.difference.estimate)), 6)
    assert Decimal(arm["p_value"]) == round(Decimal(repr(expected.p_value)), 10)
    assert arm["classification"] == "calculated"
    assert found["classification"] == "experimental", found["classification_reason"]
    assert found["conclusion"] in ("winner", "no_difference", "inconclusive")
    listed = (await t.call("viewer", "GET", base)).json()
    assert [(x["id"], x["status"]) for x in listed] == [
        (found["id"], "proposed"),
        (empty["id"], "superseded"),
    ]

    # Stopped before its sample, the newest analysis proposes a conclusion to review.
    stop = {"reason": "Seen enough"}
    await t.made("owner", "POST", f"/experiments/{made['id']}/stop", stop)
    final = await t.made("marketer", "POST", base, None)
    assert final["conclusion"] != "inconclusive", final["reason"]
    review = f"{base}/{final['id']}/review"
    own = await t.call("owner", "POST", review, {"decision": "accept"})
    assert (own.status_code, own.json()["code"]) == (403, "creator_cannot_review")
    marketer = await t.call("marketer", "POST", review, {"decision": "accept"})
    assert marketer.status_code == 403
    old = await t.call("approver", "POST", f"{base}/{found['id']}/review", {"decision": "accept"})
    assert (old.status_code, old.json()["code"]) == (409, "not_proposed")
    no_note = await t.call("approver", "POST", review, {"decision": "reject"})
    assert no_note.status_code == 422
    accepted = await t.made("approver", "POST", review, {"decision": "accept"})
    assert (accepted["status"], accepted["reviewed_by"] is not None) == ("accepted", True)
    concluded = await t.made("viewer", "GET", f"/experiments/{made['id']}", None)
    assert (concluded["status"], concluded["stop_reason"]) == ("concluded", "Seen enough")
    again = await t.call("marketer", "POST", base)
    assert (again.status_code, again.json()["code"]) == (409, "concluded")

    async with test_db.owner_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT action FROM audit_event WHERE organization_id = :o ORDER BY seq"),
            {"o": t.org},
        )
        actions = list(rows.scalars())
    assert "experiment.analysed" in actions
    assert "experiment.analysis_accepted" in actions

    # Another organization sees none of it.
    other = await team(client, test_db)
    assert (await other.call("owner", "GET", base)).status_code == 404
    assert (await other.call("owner", "GET", f"{base}/{final['id']}")).status_code == 404
    assert (await other.call("owner", "POST", review, {"decision": "accept"})).status_code == 404
    # An analysis is only found under its own experiment.
    second = await t.made("owner", "POST", "/experiments", body(arms))
    wrong = f"/experiments/{second['id']}/analyses/{final['id']}"
    assert (await t.call("viewer", "GET", wrong)).status_code == 404
