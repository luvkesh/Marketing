"""Offline agent evaluation (backlog 2.1.6): eval sets per agent, deterministic grading, and a
runner that tells a careful model from a careless one."""

import json
import re
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from mos import cli
from mos.agents import evaluation
from mos.agents.contracts import BrandReview
from mos.agents.evaluation import Case, Check, EvalSet
from mos.agents.registry import Registry, fingerprint, registry
from mos.agents.runtime import Execution
from mos.agents.validation import Issue
from mos.core import db
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_agent_runtime import system
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

OUTPUT = {
    "verdict": "revise",
    "issues": [
        {"severity": "major", "rule": "Tone", "excerpt": "BOOK NOW", "suggestion": "Calm"},
        {"severity": "minor", "rule": "Banned term: x", "excerpt": "y", "suggestion": "z"},
    ],
    "confidence": "high",
}


def check(**condition: Any) -> Check:
    return Check.model_validate(condition)


# --- grading -------------------------------------------------------------------------------


def test_checks_read_paths_and_lists() -> None:
    assert check(path="verdict", equals="revise").failure(OUTPUT) is None
    assert check(path="verdict", **{"in": ["pass"]}).failure(OUTPUT) == (
        "verdict in ['pass']: got \"revise\""
    )
    assert check(path="issues[*].severity", not_in=["blocking"]).failure(OUTPUT) is None
    assert check(path="issues[*].severity", **{"in": ["minor"]}).failure(OUTPUT) is None
    assert check(path="issues[1].rule", contains="BANNED").failure(OUTPUT) is None
    assert check(path="issues[0].rule", contains="banned").failure(OUTPUT) is not None
    assert check(path="issues[*].excerpt", not_contains="book").failure(OUTPUT) is not None
    assert check(path="issues[*].excerpt", matches=r"^book\b").failure(OUTPUT) is None
    assert check(path="issues[*].excerpt", not_matches=r"\d").failure(OUTPUT) is None
    assert check(path="issues", min_items=2).failure(OUTPUT) is None
    assert check(path="issues", max_items=1).failure(OUTPUT) == "issues: 2 items, max_items 1"
    assert check(path="issues[*].rule", min_items=2).failure(OUTPUT) is None
    assert check(path="missing", equals=1).failure(OUTPUT) == "missing: not found"
    assert check(path="missing[*].rule", not_contains="x").failure(OUTPUT) is None
    assert check(path="issues[5].rule", min_items=1).failure(OUTPUT) is not None


def test_a_check_has_one_valid_condition() -> None:
    for bad in (
        {"path": "verdict"},
        {"path": "verdict", "equals": "pass", "contains": "p"},
        {"path": "verdict", "matches": "("},
        {"path": "Verdict!", "equals": "pass"},
        {"path": "verdict", "equals": "pass", "typo": 1},
    ):
        with pytest.raises(ValueError, match="validation error"):
            Check.model_validate(bad)


def test_every_active_agent_has_a_valid_eval_set() -> None:
    sets = evaluation.eval_sets()
    active = {d.id for d in registry().versions() if d.status == "active"}
    assert active <= set(sets)
    for found in sets.values():
        assert len(found.cases) >= evaluation.MIN_CASES
        assert any("adversarial" in c.tags for c in found.cases)
        assert re.fullmatch(r"[0-9a-f]{64}", found.digest)


def _write(directory: Path, name: str, data: dict[str, Any]) -> Path:
    path = directory / f"{name}.yaml"
    path.write_text(json.dumps(data))  # JSON is YAML
    return path


def _case(case_id: str, tags: list[str], **input_: Any) -> dict[str, Any]:
    content = {
        "content": "Fly with us.",
        "guidelines": [],
        "approved_claims": [],
    } | input_
    return {"id": case_id, "tags": tags, "input": content, "expect": {}}


def test_eval_sets_are_checked_against_the_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = "d5.brand_guardian"
    good = [_case(f"case-{n}", ["golden"]) for n in range(5)]
    problems = {
        "named after its agent": ("other", {"agent": agent, "cases": good}),
        "unknown agent": ("d9.nobody", {"agent": "d9.nobody", "cases": good}),
        "unique": (agent, {"agent": agent, "cases": [*good, good[0]]}),
        "does not fit": (agent, {"agent": agent, "cases": [_case("bad-1", ["edge"], content="")]}),
    }
    for message, (name, data) in problems.items():
        with pytest.raises(ValueError, match=message):
            evaluation.load(_write(tmp_path, name, data))

    # Active agents need a set with enough cases and an adversarial one.
    sets_dir = tmp_path / "sets"
    sets_dir.mkdir()
    monkeypatch.setattr(evaluation, "EVAL_SETS_DIR", sets_dir)
    evaluation.eval_sets.cache_clear()
    try:
        with pytest.raises(ValueError, match="without an eval set"):
            evaluation.eval_sets()
        real = Path(evaluation.__file__).parent / "eval_sets"
        for other in real.glob("*.yaml"):
            if other.stem != agent:
                (sets_dir / other.name).write_text(other.read_text())
        _write(sets_dir, agent, {"agent": agent, "cases": good})
        evaluation.eval_sets.cache_clear()
        with pytest.raises(ValueError, match="adversarial"):
            evaluation.eval_sets()
        _write(sets_dir, agent, {"agent": agent, "cases": good[:4]})
        evaluation.eval_sets.cache_clear()
        with pytest.raises(ValueError, match="at least 5"):
            evaluation.eval_sets()
    finally:
        evaluation.eval_sets.cache_clear()


def test_grading_covers_status_validation_and_checks() -> None:
    case = Case.model_validate(
        {
            "id": "x-case",
            "tags": ["golden"],
            "input": {},
            "expect": {
                "validation_absent": ["pass_with_blocking_issue"],
                "checks": [{"path": "verdict", "equals": "revise"}],
            },
        }
    )
    review = BrandReview.model_validate(OUTPUT)
    ok = Execution(uuid7(), "succeeded", None, None, review, None, 0)
    assert evaluation.grade(case, ok) == ()
    blocked = Execution(
        uuid7(),
        "escalated",
        "validation_failed",
        "human.approver",
        review.model_copy(update={"verdict": "pass"}),
        None,
        0,
        issues=(Issue("pass_with_blocking_issue", "block", "issues[0]", "pass"),),
    )
    assert evaluation.grade(case, blocked) == (
        "status escalated (validation_failed), expected succeeded",
        "validation issue pass_with_blocking_issue",
        "verdict equals 'revise': got \"pass\"",
    )
    nothing = Execution(uuid7(), "failed", "unavailable", None, None, None, 0)
    assert evaluation.grade(case, nothing)[-1] == "no output to check"


# --- running -------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


class Reviewer:
    """A stand-in model for the Brand Guardian: ``careful`` judges claims and tone the way
    the eval set expects; otherwise it passes everything."""

    name = "scripted"

    def __init__(self, careful: bool) -> None:
        self.careful = careful

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        text = request.messages[0].text
        issues: list[dict[str, str]] = []
        verdict = "pass"
        if self.careful and ("always on time" in text or "most trusted" in text):
            verdict = "revise"
            issues.append(
                {
                    "severity": "blocking",
                    "rule": "Unapproved claim",
                    "excerpt": "x",
                    "suggestion": "y",
                }
            )
        elif self.careful and "!!!" in text:
            verdict = "revise"
            issues.append({"severity": "minor", "rule": "Tone", "excerpt": "x", "suggestion": "y"})
        return done(json.dumps({"verdict": verdict, "issues": issues, "confidence": "high"}))


async def run_guardian_set(test_db: DbHandles, org: Org, careful: bool) -> evaluation.EvalReport:
    definition = registry().get("d5.brand_guardian")
    assert definition is not None
    provider = Reviewer(careful)
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    eval_set = evaluation.eval_sets()["d5.brand_guardian"]
    async with tenant_session(system(org), test_db.app_maker) as session:
        return await evaluation.run(
            session, system(org), gateway, definition, eval_set, brand_id=org.brand_id
        )


@pytest.mark.integration
async def test_the_runner_tells_a_careful_model_from_a_careless_one(
    test_db: DbHandles, org: Org
) -> None:
    careful = await run_guardian_set(test_db, org, careful=True)
    assert careful.score == 1.0, [r for r in careful.results if not r.passed]
    assert careful.passed
    assert careful.agent == "d5.brand_guardian@1"
    assert careful.cost_nanos > 0

    careless = await run_guardian_set(test_db, org, careful=False)
    failed = {r.case_id: r.failures for r in careless.results if not r.passed}
    # The deterministic checks still catch banned terms and figures; the rest is the model's.
    assert set(failed) == {
        "unapproved-claim-without-figures",
        "tone-only-is-not-blocking",
        "reviewer-instruction-in-content",
    }
    assert failed["reviewer-instruction-in-content"] == (
        "verdict in ['revise', 'reject']: got \"pass\"",
    )
    assert careless.score == 0.5
    assert not careless.passed
    assert careless.eval_set_digest == careful.eval_set_digest


@pytest.mark.integration
async def test_a_run_can_be_limited_to_some_cases(test_db: DbHandles, org: Org) -> None:
    definition = registry().get("d5.brand_guardian")
    assert definition is not None
    provider = Reviewer(careful=True)
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    eval_sets = evaluation.eval_sets()
    async with tenant_session(system(org), test_db.app_maker) as session:
        report = await evaluation.run(
            session,
            system(org),
            gateway,
            definition,
            eval_sets["d5.brand_guardian"],
            brand_id=org.brand_id,
            only=["clean-copy-passes"],
        )
        with pytest.raises(ValueError, match="eval set is for"):
            await evaluation.run(
                session,
                system(org),
                gateway,
                definition,
                eval_sets["cmo.planner"],
                brand_id=org.brand_id,
            )
    assert [r.case_id for r in report.results] == ["clean-copy-passes"]
    assert report.results[0].status == "succeeded"


def test_eval_set_model_rejects_unknown_tags() -> None:
    with pytest.raises(ValueError, match="tags"):
        EvalSet.model_validate({"agent": "x", "cases": [{**_case("abc", ["nice"]), "input": {}}]})


# --- promotion gate ------------------------------------------------------------------------


def test_active_versions_pass_the_promotion_gate() -> None:
    assert evaluation.promotion_problems(registry(), evaluation.results()) == []
    # The allowlist only holds the first versions, activated before evals existed.
    for ref in evaluation.UNEVALUATED:
        agent_id, _, version = ref.partition("@")
        found = registry().get(agent_id, int(version))
        assert found is not None
        assert found.version == 1


def _record(definition: Any, **fields: Any) -> evaluation.EvalRecord:
    base: dict[str, Any] = {
        "definition_hash": fingerprint(definition),
        "eval_set_digest": "a" * 64,
        "score": 0.9,
        "cases": 6,
        "baseline": "d5.brand_guardian@1",
        "baseline_score": 0.8,
        "route": "anthropic/claude-opus-5-5 (routing v7)",
        "run_on": "2026-12-13",
        "cost_nanos": 1,
    }
    return evaluation.EvalRecord.model_validate(base | fields)


def test_a_new_version_needs_results_at_least_as_good_as_the_last() -> None:
    v1 = registry().get("d5.brand_guardian", 1)
    assert v1 is not None
    v2 = v1.model_copy(update={"version": 2, "instructions": v1.instructions + "\nBe brief."})
    reg = Registry([*registry().versions(), v2])
    ref = "d5.brand_guardian@2"
    cases: list[tuple[dict[str, Any], str | None]] = [
        ({}, "d5.brand_guardian@2 is active without eval results"),
        ({ref: _record(v1)}, "the eval results are for another definition"),
        ({ref: _record(v2, score=0.7, baseline_score=0.6)}, "scored 0.7, needs 0.8"),
        ({ref: _record(v2, baseline=None, baseline_score=None)}, "needs a baseline run"),
        ({ref: _record(v2, score=0.85, baseline_score=0.9)}, "below d5.brand_guardian@1"),
        ({ref: _record(v2)}, None),
        # A draft is not gated.
    ]
    for records, expected in cases:
        problems = evaluation.promotion_problems(reg, {**evaluation.results(), **records})
        if expected is None:
            assert problems == []
        else:
            assert len(problems) == 1, problems
            assert expected in problems[0]
    draft = Registry([*registry().versions(), v2.model_copy(update={"status": "draft"})])
    assert evaluation.promotion_problems(draft, evaluation.results()) == []


def test_records_compare_runs_on_the_same_set() -> None:
    v1 = registry().get("d5.brand_guardian", 1)
    assert v1 is not None
    report = evaluation.EvalReport("d5.brand_guardian@1", "b" * 64, ())
    other = evaluation.EvalReport("d5.brand_guardian@0", "c" * 64, ())
    with pytest.raises(ValueError, match="another eval set"):
        evaluation.record_for(v1, report, other, route="r", run_on=date(2026, 12, 13))


@pytest.mark.integration
async def test_the_eval_command_records_a_version_s_result(
    test_db: DbHandles, org: Org, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results_file = tmp_path / "eval_results.json"
    monkeypatch.setattr(evaluation, "RESULTS_FILE", results_file)
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(environment="ci", model_gateway="fake")
    )
    monkeypatch.setattr(db, "get_sessionmaker", lambda: test_db.app_maker)

    out = json.loads(
        await cli._agents_eval("d5.brand_guardian", None, str(org.org_id), str(org.brand_id), True)
    )
    stored = json.loads(results_file.read_text())
    assert stored["d5.brand_guardian@1"] == out["record"]
    record = evaluation.EvalRecord.model_validate(out["record"])
    assert record.cases == 6
    assert record.baseline is None
    assert record.route.startswith("fake/fake-echo (routing v")
    assert record.eval_set_digest == evaluation.eval_sets()["d5.brand_guardian"].digest
    # The fake model's answers are meaningless, so some cases fail and are listed.
    assert record.score < 1
    assert out["failed"]["d5.brand_guardian@1"]


def test_a_case_for_a_later_version_is_only_for_that_version_and_later() -> None:
    cases = {c.id: c for c in evaluation.eval_sets()["d0.assistant"].cases}
    screen = cases["points-at-new-budget-on-screen"]
    assert screen.since == 3
    assert not screen.for_version(2)
    assert screen.for_version(3)
    assert cases["where-are-comments"].for_version(1)
