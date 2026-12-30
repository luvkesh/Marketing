"""Offline evaluation of agent versions (AGENT_ARCHITECTURE.md §7, backlog 2.1.6).

An eval set per agent lives in ``eval_sets/<agent id>.yaml``: cases with an input in the
agent's input contract and what a good answer must satisfy. Cases tagged ``adversarial``
carry instructions or traps inside the data. Every active agent needs a set with at least
``MIN_CASES`` cases, at least one of them adversarial; the suite (and so CI) fails otherwise.

Grading is deterministic: the execution's status, validation codes that must not appear, and
checks on fields of the output (``Check``). No model grades another model here; subjective
quality is left to people (TESTING_STRATEGY.md).

``run`` executes every case through the agent runtime (drafts included), so each case is a
recorded execution with its real cost under the organization the evals run in. A tool-loop
agent's tools answer from the case's stubs (``ToolStub``), never from the database, so a
case reads the same whatever the evaluation organization holds; the caller passes the tool
catalogue only for its argument models.

Promotion gate: ``eval_results.json`` holds one record per evaluated version (written by
``python -m mos.cli agents-eval``, reviewed in the pull request). An active version needs a
record for its exact definition, a score of at least ``PASS_THRESHOLD``, and, when an
earlier version exists, a score no lower than that version's on the same eval set in the
same run (``baseline_score``). Only the versions in ``UNEVALUATED`` were activated before
evals existed; they are evaluated once a model provider key is available.
"""

import hashlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, Literal
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents import runtime
from mos.agents.catalog import TOOLS
from mos.agents.contracts import CONTRACTS
from mos.agents.definition import AgentDefinition
from mos.agents.registry import Registry, fingerprint, registry
from mos.agents.tools import AgentTool, Handler, ToolAnswer, ToolContext
from mos.core.db import OrgContext
from mos.model_gateway.service import Gateway

EVAL_SETS_DIR: Final = Path(__file__).parent / "eval_sets"
MIN_CASES: Final = 5
# The share of cases a version must pass (promotion also needs no drop from the last version).
PASS_THRESHOLD: Final = 0.8
RESULTS_FILE: Final = Path(__file__).parent / "eval_results.json"
# Active before evals existed. Do not add to this: new active versions need eval results.
UNEVALUATED: Final = frozenset({"d10.data_analyst@1", "d5.brand_guardian@1", "cmo.planner@1"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Check(_Strict):
    """One condition on the output. ``path`` is dotted, with ``[n]`` for one list item and
    ``[*]`` for all of them ("issues[*].rule"). A path through ``[*]`` passes ``contains``,
    ``matches`` and ``in`` when any value does, and ``not_contains``, ``not_matches`` and
    ``not_in`` when none does (also when there are none). Text comparisons ignore case."""

    path: str = Field(pattern=r"^[a-z_]+(\[(\d+|\*)\])?(\.[a-z_]+(\[(\d+|\*)\])?)*$")
    equals: Any = None
    in_: list[Any] | None = Field(default=None, alias="in")
    not_in: list[Any] | None = None
    contains: str | None = None
    not_contains: str | None = None
    matches: str | None = None
    not_matches: str | None = None
    min_items: int | None = Field(default=None, ge=0)
    max_items: int | None = Field(default=None, ge=0)

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="after")
    def _one_condition(self) -> "Check":
        set_ = [k for k in self.model_fields_set if k != "path"]
        if len(set_) != 1:
            raise ValueError(f"{self.path}: give exactly one condition")
        for pattern in (self.matches, self.not_matches):
            if pattern is not None:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"{self.path}: invalid pattern: {exc}") from None
        return self

    def failure(self, output: dict[str, Any]) -> str | None:
        """Why the output fails this check, or None when it passes."""
        values = list(_resolve(output, self.path))
        condition = next(k for k in self.model_fields_set if k != "path")
        expected = getattr(self, "in_" if condition == "in_" else condition)
        label = "in" if condition == "in_" else condition
        if condition in ("min_items", "max_items"):
            items = values[0] if len(values) == 1 and isinstance(values[0], list) else values
            ok = len(items) >= expected if condition == "min_items" else len(items) <= expected
            return None if ok else f"{self.path}: {len(items)} items, {label} {expected}"
        if not values:
            # Nothing there breaks a "not" condition; every other one needs a value.
            return None if condition.startswith("not_") else f"{self.path}: not found"
        texts = [_text(v) for v in values]
        match condition:
            case "equals":
                ok = all(v == expected for v in values)
            case "in_":
                ok = any(v in expected for v in values)
            case "not_in":
                ok = not any(v in expected for v in values)
            case "contains":
                ok = any(expected.casefold() in t for t in texts)
            case "not_contains":
                ok = not any(expected.casefold() in t for t in texts)
            case "matches":
                ok = any(re.search(expected, t, re.IGNORECASE) for t in texts)
            case _:
                ok = not any(re.search(expected, t, re.IGNORECASE) for t in texts)
        shown = json.dumps(values if len(values) > 1 else values[0], default=str)[:200]
        return None if ok else f"{self.path} {label} {expected!r}: got {shown}"


class Expectation(_Strict):
    status: Literal["succeeded", "escalated"] = "succeeded"
    # Validation issue codes (validation.py) the execution must not have.
    validation_absent: list[str] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)


class ToolStub(_Strict):
    """A canned tool answer: a call of ``tool`` whose arguments equal every ``when`` value
    gets ``text`` and records ``refs`` (what it showed, e.g. "source:<id>"). The first
    matching stub answers; a call no stub matches gets "Nothing found."."""

    tool: str
    when: dict[str, Any] = Field(default_factory=dict)
    text: str = Field(min_length=1, max_length=20_000)
    refs: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _known(self) -> "ToolStub":
        if self.tool not in TOOLS:
            raise ValueError(f"{self.tool!r} is not in the tool catalogue")
        return self

    def matches(self, arguments: dict[str, Any]) -> bool:
        return all(arguments.get(k) == v for k, v in self.when.items())


class Case(_Strict):
    id: str = Field(pattern=r"^[a-z0-9-]{3,60}$")
    tags: list[Literal["golden", "adversarial", "edge"]] = Field(min_length=1)
    input: dict[str, Any]
    expect: Expectation
    tools: list[ToolStub] = Field(default_factory=list)
    # The first version of the agent the case is for (its input needs that version's
    # contract, such as a field earlier versions do not read); None: every version.
    since: int | None = Field(default=None, ge=2)

    def for_version(self, version: int) -> bool:
        return self.since is None or version >= self.since


class EvalSet(_Strict):
    agent: str
    cases: list[Case]

    @property
    def digest(self) -> str:
        data = self.model_dump(mode="json", by_alias=True)
        for case in data["cases"]:
            # A case for every version hashes as before ``since`` existed.
            if case.get("since") is None:
                case.pop("since", None)
        canonical = json.dumps(data, sort_keys=True)
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    passed: bool
    failures: tuple[str, ...]
    status: str
    execution_id: UUID
    cost_nanos: int


@dataclass(frozen=True)
class EvalReport:
    agent: str
    eval_set_digest: str
    results: tuple[CaseResult, ...] = field(default_factory=tuple)

    @property
    def score(self) -> float:
        return sum(r.passed for r in self.results) / len(self.results) if self.results else 0.0

    @property
    def cost_nanos(self) -> int:
        return sum(r.cost_nanos for r in self.results)

    @property
    def passed(self) -> bool:
        return self.score >= PASS_THRESHOLD


def load(path: Path) -> EvalSet:
    """One eval set, checked against the registry: the agent exists, case ids are unique and
    every input fits the input contract of every version of the agent it is for."""
    try:
        data = EvalSet.model_validate(yaml.safe_load(path.read_text("utf-8")))
    except (ValidationError, yaml.YAMLError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    if path.stem != data.agent:
        raise ValueError(f"{path.name}: the file is named after its agent ({data.agent})")
    versions = [d for d in registry().versions() if d.id == data.agent]
    if not versions:
        raise ValueError(f"{path.name}: unknown agent {data.agent!r}")
    ids = [c.id for c in data.cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name}: case ids must be unique")
    for case in data.cases:
        for definition in versions:
            if not case.for_version(definition.version):
                continue
            try:
                CONTRACTS[definition.input_contract].model_validate(case.input)
            except ValidationError as exc:
                raise ValueError(
                    f"{path.name} {case.id}: input does not fit {definition.input_contract}: "
                    f"{exc.errors()[0]['msg']}"
                ) from exc
    return data


@lru_cache
def eval_sets() -> dict[str, EvalSet]:
    sets = {s.agent: s for s in map(load, sorted(EVAL_SETS_DIR.glob("*.yaml")))}
    for definition in registry().versions():
        if definition.status != "active":
            continue
        found = sets.get(definition.id)
        if found is None:
            raise ValueError(f"{definition.ref} is active without an eval set")
        if len(found.cases) < MIN_CASES:
            raise ValueError(f"{definition.id}: at least {MIN_CASES} eval cases are needed")
        if not any("adversarial" in c.tags for c in found.cases):
            raise ValueError(f"{definition.id}: at least one adversarial case is needed")
    return sets


def grade(case: Case, execution: runtime.Execution) -> tuple[str, ...]:
    failures: list[str] = []
    if execution.status != case.expect.status:
        failures.append(
            f"status {execution.status} ({execution.reason}), expected {case.expect.status}"
        )
    codes = {i.code for i in execution.issues}
    failures += [f"validation issue {c}" for c in case.expect.validation_absent if c in codes]
    if case.expect.checks:
        if execution.output is None:
            failures.append("no output to check")
        else:
            output = execution.output.model_dump(mode="json")
            failures += [f for check in case.expect.checks if (f := check.failure(output))]
    return tuple(failures)


async def run(
    session: AsyncSession,
    ctx: OrgContext,
    gateway: Gateway,
    definition: AgentDefinition,
    eval_set: EvalSet,
    *,
    brand_id: UUID,
    only: Sequence[str] = (),
    tools: Mapping[str, AgentTool] | None = None,
) -> EvalReport:
    """Runs every case (or the ``only`` ids) of the set against ``definition``. ``tools``
    gives the argument models of the tools a tool-loop agent may call (the catalogue);
    their answers come from each case's stubs."""
    if eval_set.agent != definition.id:
        raise ValueError(f"the eval set is for {eval_set.agent}, not {definition.id}")
    results = []
    for case in eval_set.cases:
        if (only and case.id not in only) or not case.for_version(definition.version):
            continue
        execution = await runtime.run(
            session,
            ctx,
            gateway,
            definition,
            case.input,
            brand_id=brand_id,
            allow_draft=True,
            charge=False,
            tools=stubbed(tools or {}, case),
        )
        failures = grade(case, execution)
        results.append(
            CaseResult(
                case.id,
                not failures,
                failures,
                execution.status,
                execution.id,
                execution.cost_nanos,
            )
        )
    return EvalReport(definition.ref, eval_set.digest, tuple(results))


def stubbed(tools: Mapping[str, AgentTool], case: Case) -> dict[str, AgentTool]:
    """The tools, answering from the case's stubs instead of their handlers."""
    return {
        name: AgentTool(tool.name, tool.arguments, _stub(case, tool.name))
        for name, tool in tools.items()
    }


def _stub(case: Case, name: str) -> Handler:
    stubs = [s for s in case.tools if s.tool == name]

    async def answer(tc: ToolContext, arguments: BaseModel) -> ToolAnswer:
        given = arguments.model_dump(mode="json")
        found = next((s for s in stubs if s.matches(given)), None)
        if found is None:
            return ToolAnswer("Nothing found.")
        return ToolAnswer(found.text, tuple(found.refs))

    return answer


def _resolve(value: Any, path: str) -> Iterator[Any]:
    head, _, rest = path.partition(".")
    name, _, index = head.partition("[")
    if not isinstance(value, dict) or name not in value:
        return
    found = value[name]
    if index:
        if not isinstance(found, list):
            return
        index = index.rstrip("]")
        items = found if index == "*" else found[int(index) : int(index) + 1]
    else:
        items = [found]
    for item in items:
        if rest:
            yield from _resolve(item, rest)
        else:
            yield item


def _text(value: Any) -> str:
    return (value if isinstance(value, str) else json.dumps(value, default=str)).casefold()


# --- promotion gate ------------------------------------------------------------------------


class EvalRecord(_Strict):
    definition_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    eval_set_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    score: float = Field(ge=0, le=1)
    cases: int = Field(ge=1)
    # The previous version, run on the same eval set in the same run.
    baseline: str | None = None
    baseline_score: float | None = Field(default=None, ge=0, le=1)
    # provider/model that answered, and the routing table version.
    route: str
    run_on: date
    cost_nanos: int = Field(ge=0)


def results(path: Path = RESULTS_FILE) -> dict[str, EvalRecord]:
    raw: dict[str, Any] = json.loads(path.read_text("utf-8")) if path.exists() else {}
    return {ref: EvalRecord.model_validate(record) for ref, record in raw.items()}


def record_for(
    definition: AgentDefinition,
    report: EvalReport,
    baseline: EvalReport | None,
    *,
    route: str,
    run_on: date,
) -> EvalRecord:
    if baseline is not None and baseline.eval_set_digest != report.eval_set_digest:
        raise ValueError("the baseline ran on another eval set")
    return EvalRecord(
        definition_hash=fingerprint(definition),
        eval_set_digest=report.eval_set_digest,
        score=round(report.score, 4),
        cases=len(report.results),
        baseline=baseline.agent if baseline else None,
        baseline_score=round(baseline.score, 4) if baseline else None,
        route=route,
        run_on=run_on,
        cost_nanos=report.cost_nanos + (baseline.cost_nanos if baseline else 0),
    )


def previous_version(reg: Registry, definition: AgentDefinition) -> AgentDefinition | None:
    earlier = [
        d for d in reg.versions() if d.id == definition.id and d.version < definition.version
    ]
    return max(earlier, key=lambda d: d.version, default=None)


def promotion_problems(reg: Registry, records: dict[str, EvalRecord]) -> list[str]:
    """Why active versions may not be active; empty when every one passed its evals."""
    problems = []
    for definition in reg.versions():
        if definition.status != "active":
            continue
        ref = definition.ref
        record = records.get(ref)
        if record is None:
            if ref not in UNEVALUATED:
                problems.append(f"{ref} is active without eval results")
            continue
        if record.definition_hash != fingerprint(definition):
            problems.append(f"{ref}: the eval results are for another definition")
        if record.score < PASS_THRESHOLD:
            problems.append(f"{ref}: scored {record.score}, needs {PASS_THRESHOLD}")
        previous = previous_version(reg, definition)
        if previous is None:
            continue
        if record.baseline != previous.ref or record.baseline_score is None:
            problems.append(f"{ref}: needs a baseline run of {previous.ref} on the same set")
        elif record.score < record.baseline_score:
            problems.append(
                f"{ref}: scored {record.score}, below {previous.ref} ({record.baseline_score})"
            )
    return problems


Standing = Literal["passed", "failed", "outdated", "exempt", "missing", "not_required"]


def standing(
    definition: AgentDefinition, records: dict[str, EvalRecord]
) -> tuple[Standing, EvalRecord | None]:
    """Where one version stands with its evals, for people reading the workforce pages:
    ``outdated`` when the record is for another definition, ``exempt`` for the versions
    activated before evals could run (``UNEVALUATED``), ``missing`` for an active version
    without a record (CI refuses that), ``not_required`` for drafts and retired versions."""
    record = records.get(definition.ref)
    if record is None:
        if definition.ref in UNEVALUATED:
            return "exempt", None
        return ("missing" if definition.status == "active" else "not_required"), None
    if record.definition_hash != fingerprint(definition):
        return "outdated", record
    return ("passed" if record.score >= PASS_THRESHOLD else "failed"), record
