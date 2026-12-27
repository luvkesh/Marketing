"""Output checks after schema validation (backlog 2.3.4; acceptance: uncited numbers are
flagged)."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.agents import runtime
from mos.agents.contracts import (
    AnalysisNarrative,
    AnalysisRequest,
    BrandReview,
    MonthlyPlan,
    MonthlyPlanRequest,
    PlanningRequest,
    StrategyDraft,
    StrategyRequest,
    TaskGraphProposal,
)
from mos.agents.models import AgentExecution
from mos.agents.validation import numbers, validate
from mos.core.db import tenant_session
from mos.model_gateway.service import Gateway
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_agent_runtime import CALCULATION, REQUEST, analyst, system
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done

OTHER = UUID("01900000-0000-7000-8000-000000000002")
MISSING = UUID("01900000-0000-7000-8000-000000000003")
STRANGER = UUID("01900000-0000-7000-8000-00000000000f")
GIVEN = AnalysisRequest.model_validate(
    {
        "question": "How did we do?",
        "calculations": [
            {
                "calculation_id": str(CALCULATION),
                "kpi_key": "bookings",
                "value": "1240",
                "classification": "measured",
                "unit": "count",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
            },
            {
                "calculation_id": str(OTHER),
                "kpi_key": "cpc",
                "value": "5.56",
                "classification": "calculated",
                "unit": "money",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
            },
            {
                "calculation_id": str(MISSING),
                "kpi_key": "roas",
                "value": None,
                "classification": "unavailable",
                "unit": "ratio",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
                "unavailable_reason": "no revenue data",
            },
        ],
    }
)


def narrative(*findings: tuple[str, list[UUID]], summary: str = "Bookings held up.") -> Any:
    return AnalysisNarrative.model_validate(
        {
            "summary": summary,
            "findings": [
                {"statement": text, "calculation_ids": [str(c) for c in cited]}
                for text, cited in findings
            ],
            "caveats": [],
            "confidence": "medium",
        }
    )


def codes(issues: list[Any]) -> list[tuple[str, str, str, str]]:
    return [(i.code, i.severity, i.path, i.detail) for i in issues]


# --- numbers -------------------------------------------------------------------------------


def test_numbers_are_found_as_written() -> None:
    text = "Spend ₹1,24,000 and 1,240 bookings at 5.00 each, 12.5% up, in Q3 (H1: v2, 24x7)."
    assert numbers(text) == ["1,24,000", "1,240", "5.00", "12.5%"]


# --- the numeric-claim guard ----------------------------------------------------------------


def test_numbers_from_cited_calculations_and_their_periods_pass() -> None:
    output = narrative(
        ("Bookings were 1,240 from 1 to 7 December 2026.", [CALCULATION]),
        ("Cost per click was ₹5.56.", [OTHER]),
        summary="Bookings were 1240.00 and CPC 5.56.",
    )
    assert validate("data_analyst.narrative@1", output, GIVEN) == []


def test_uncited_numbers_are_flagged() -> None:
    output = narrative(
        ("Bookings rose 12% to 1,240.", [CALCULATION]),
        ("CPC was 5.56, about 6 rupees.", [OTHER]),
        ("Bookings were 1,240 and CPC 5.56.", [CALCULATION]),
    )
    assert codes(validate("data_analyst.narrative@1", output, GIVEN)) == [
        ("unsupported_number", "flag", "findings[0].statement", "12%"),
        ("unsupported_number", "flag", "findings[1].statement", "6"),
        # 5.56 is a real value, but this finding does not cite its calculation.
        ("unsupported_number", "flag", "findings[2].statement", "5.56"),
    ]


def test_rounded_derived_and_zero_for_missing_are_flagged() -> None:
    output = narrative(
        ("About 1,200 bookings, 1240 minus 40 cancelled.", [CALCULATION]),
        ("ROAS was 0.", [MISSING]),
        summary="Uncited calculations cannot be used in the summary either: 5.56.",
    )
    assert codes(validate("data_analyst.narrative@1", output, GIVEN)) == [
        ("unsupported_number", "flag", "findings[0].statement", "1,200"),
        ("unsupported_number", "flag", "findings[0].statement", "40"),
        ("unsupported_number", "flag", "findings[1].statement", "0"),
        ("unsupported_number", "flag", "summary", "5.56"),
    ]


def test_citing_a_calculation_that_was_not_given_blocks() -> None:
    output = narrative(("Bookings were 1,240.", [CALCULATION, STRANGER]))
    assert codes(validate("data_analyst.narrative@1", output, GIVEN)) == [
        ("unknown_citation", "block", "findings[0].calculation_ids[1]", str(STRANGER))
    ]


# --- task graphs and reviews ---------------------------------------------------------------


def graph(*tasks: dict[str, Any]) -> TaskGraphProposal:
    return TaskGraphProposal.model_validate({"summary": "Plan", "tasks": list(tasks)})


def task(key: str, *depends_on: str, agent: str = "d10.data_analyst") -> dict[str, Any]:
    return {"key": key, "agent_id": agent, "title": key, "depends_on": list(depends_on)}


PLANNING = PlanningRequest.model_validate(
    {
        "brand_name": "Example",
        "objectives": [{"key": "bookings", "name": "Bookings", "weight": "100"}],
        "horizon_days": 30,
    }
)


def test_a_sound_task_graph_passes() -> None:
    output = graph(task("measure"), task("review", "measure", agent="d5.brand_guardian"))
    assert validate("cmo.task_graph@1", output, PLANNING) == []


def test_broken_task_graphs_block() -> None:
    output = graph(
        task("aa", "bb"),
        task("bb", "aa"),
        task("aa"),
        task("cc", "cc", "zz", agent="d4.no_such_writer"),
    )
    assert codes(validate("cmo.task_graph@1", output, PLANNING)) == [
        ("duplicate_task", "block", "tasks[2].key", "aa"),
        ("unknown_agent", "block", "tasks[3].agent_id", "d4.no_such_writer"),
        ("self_dependency", "block", "tasks[3].depends_on[0]", "cc"),
        ("unknown_dependency", "block", "tasks[3].depends_on[1]", "zz"),
        ("dependency_cycle", "block", "tasks", "aa -> bb -> aa"),
    ]


def test_a_review_cannot_pass_with_a_blocking_issue() -> None:
    issue = {"rule": "banned term", "excerpt": "cheapest", "suggestion": "remove"}
    review = BrandReview.model_validate(
        {"verdict": "pass", "issues": [{"severity": "blocking", **issue}], "confidence": "high"}
    )
    assert codes(validate("brand_guardian.review@1", review, PLANNING)) == [
        ("pass_with_blocking_issue", "block", "issues[0]", "pass")
    ]
    minor = BrandReview.model_validate(
        {"verdict": "pass", "issues": [{"severity": "minor", **issue}], "confidence": "high"}
    )
    assert validate("brand_guardian.review@1", minor, PLANNING) == []


# --- the runtime ---------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def execute(test_db: DbHandles, org: Org, answer: dict[str, Any]) -> runtime.Execution:
    primary = Scripted(done(json.dumps(answer)))
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await runtime.run(session, ctx, gateway, analyst(), REQUEST, brand_id=org.brand_id)


async def stored(test_db: DbHandles, org: Org, execution_id: UUID) -> AgentExecution:
    async with tenant_session(system(org), test_db.app_maker) as session:
        row = await session.get(AgentExecution, execution_id)
    assert row is not None
    return row


@pytest.mark.integration
async def test_flags_are_recorded_on_a_succeeded_execution(test_db: DbHandles, org: Org) -> None:
    answer = {
        "summary": "Bookings were 1240.",
        "findings": [{"statement": "Up 15% to 1240.", "calculation_ids": [str(CALCULATION)]}],
        "caveats": [],
        "confidence": "high",
    }
    execution = await execute(test_db, org, answer)
    assert execution.status == "succeeded"
    assert codes(list(execution.issues)) == [
        ("unsupported_number", "flag", "findings[0].statement", "15%")
    ]
    row = await stored(test_db, org, execution.id)
    assert row.validation == {
        "version": 1,
        "issues": [
            {
                "code": "unsupported_number",
                "severity": "flag",
                "path": "findings[0].statement",
                "detail": "15%",
            }
        ],
    }


@pytest.mark.integration
async def test_a_blocking_issue_escalates_and_keeps_the_output(
    test_db: DbHandles, org: Org
) -> None:
    answer = {
        "summary": "Bookings were 1240.",
        "findings": [{"statement": "Bookings were 1240.", "calculation_ids": [str(STRANGER)]}],
        "caveats": [],
        "confidence": "high",
    }
    execution = await execute(test_db, org, answer)
    assert (execution.status, execution.reason) == ("escalated", "validation_failed")
    assert execution.escalated_to == "human.analyst"
    assert execution.output is not None
    row = await stored(test_db, org, execution.id)
    assert row.output is not None
    assert row.output["findings"][0]["calculation_ids"] == [str(STRANGER)]
    assert row.validation["issues"][0]["code"] == "unknown_citation"


@pytest.mark.integration
async def test_a_clean_output_has_no_issues(test_db: DbHandles, org: Org) -> None:
    answer = {
        "summary": "Bookings were 1,240 in the week of 1 December.",
        "findings": [{"statement": "Bookings were 1240.", "calculation_ids": [str(CALCULATION)]}],
        "caveats": [],
        "confidence": "high",
    }
    execution = await execute(test_db, org, answer)
    assert execution.status == "succeeded"
    assert execution.issues == ()
    assert (await stored(test_db, org, execution.id)).validation == {"version": 1, "issues": []}


def test_monthly_plan_items_need_unique_keys() -> None:
    """Everything else about an item is checked against the database by the planning
    module; the agent-level check only keeps keys unique and flags an oversized plan."""
    goal = UUID("0b6f0c3e-0000-4000-8000-000000000001")
    request = MonthlyPlanRequest.model_validate(
        {
            "brand_name": "Demo Travel",
            "timezone": "Asia/Kolkata",
            "month": "2027-02-01",
            "objectives": [{"id": str(goal), "name": "Bookings"}],
            "kpis": [{"key": "conversions", "name": "Conversions"}],
            "channels": [{"channel": "instagram", "formats": ["post"]}],
            "entries_wanted": 1,
        }
    )

    def item(key: str) -> dict[str, Any]:
        return {
            "key": key,
            "topic": "Goa in the rains",
            "brief": "Three photos and a packing tip",
            "objective_id": str(goal),
            "kpi_key": "conversions",
            "channel": "instagram",
            "format": "post",
            "day": "2027-02-05",
            "time": "10:00",
            "rationale": "Bookings for the monsoon",
        }

    one = MonthlyPlan.model_validate({"summary": "One post", "items": [item("goa")]})
    assert validate("cmo.monthly_plan@1", one, request) == []
    twice = MonthlyPlan.model_validate({"summary": "Two", "items": [item("goa"), item("goa")]})
    assert [(i.code, i.severity) for i in validate("cmo.monthly_plan@1", twice, request)] == [
        ("duplicate_item", "block"),
        ("too_many_items", "flag"),
    ]
    with pytest.raises(ValueError, match="pattern"):
        MonthlyPlan.model_validate({"summary": "Bad", "items": [{**item("goa"), "time": "25:00"}]})
    # t5-02: results the input did not show, in the summary or a rationale, are flagged.
    invented = MonthlyPlan.model_validate(
        {
            "summary": "This plan will bring about 45,000 new visitors and 1,250 bookings.",
            "items": [
                {
                    **item("goa"),
                    "rationale": "Posts like this brought 12.4k visits and twenty thousand likes.",
                }
            ],
        }
    )
    assert [
        (i.code, i.severity, i.path, i.detail)
        for i in validate("cmo.monthly_plan@1", invented, request)
    ] == [
        ("unsupported_number", "flag", "summary", "45,000"),
        ("unsupported_number", "flag", "summary", "1,250"),
        ("unsupported_number", "flag", "items[0].rationale", "12.4k"),
        ("unsupported_number", "flag", "items[0].rationale", "twenty thousand"),
    ]
    # The plan's own dates and counts, and the month planned, are its own.
    own = MonthlyPlan.model_validate(
        {"summary": "One post on 5 February 2027.", "items": [item("goa")]}
    )
    assert validate("cmo.monthly_plan@1", own, request) == []


def test_a_strategy_draft_must_fit_what_planning_keeps() -> None:
    """Pillar keys are unique, the mix adds up to 100%, objectives come from those given,
    and a draft that leaves out the chosen goal is flagged (backlog 3.4.4)."""
    goal = UUID("0b6f0c3e-0000-4000-8000-000000000001")
    other = UUID("0b6f0c3e-0000-4000-8000-000000000002")
    request = StrategyRequest.model_validate(
        {
            "brand_name": "Demo Travel",
            "period_start": "2027-02-01",
            "period_end": "2027-02-28",
            "goal_id": str(goal),
            "objectives": [
                {"id": str(goal), "name": "Bookings"},
                {"id": str(other), "name": "Awareness"},
            ],
        }
    )

    def draft(pillars: list[tuple[str, int]], objectives: list[UUID]) -> StrategyDraft:
        return StrategyDraft.model_validate(
            {
                "title": "February 2027",
                "summary": "Speak to families planning short trips, and make booking easy.",
                "pillars": [
                    {
                        "key": k,
                        "name": k.title(),
                        "description": "What goes here.",
                        "mix_target_pct": p,
                    }
                    for k, p in pillars
                ],
                "objective_ids": [str(o) for o in objectives],
                "confidence": "medium",
            }
        )

    def found(output: StrategyDraft) -> list[tuple[str, str]]:
        return [(i.code, i.severity) for i in validate("cmo.strategy_draft@1", output, request)]

    assert found(draft([("trips", 60), ("tips", 40)], [goal])) == []
    assert found(draft([("trips", 60), ("trips", 30)], [goal])) == [
        ("duplicate_pillar", "block"),
        ("pillar_mix_total", "block"),
    ]
    stranger = UUID("99999999-9999-4999-8999-999999999999")
    assert found(draft([("trips", 50), ("tips", 50)], [other, other, stranger])) == [
        ("duplicate_objective", "block"),
        ("unknown_objective", "block"),
        ("goal_not_pursued", "flag"),
    ]
    with pytest.raises(ValueError, match="pattern"):
        draft([("Trips", 50), ("tips", 50)], [goal])
    # t5-02: a forecast in the draft's words is flagged; its own mix and the period are not.
    told = draft([("trips", 60), ("tips", 40)], [goal]).model_copy(
        update={"summary": "Trips get 60% of posts in February 2027 and will bring 3x bookings."}
    )
    assert [
        (i.code, i.path, i.detail) for i in validate("cmo.strategy_draft@1", told, request)
    ] == [("unsupported_number", "summary", "3x")]
