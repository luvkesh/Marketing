"""The llm_tool_loop template (backlog 2.3.3; acceptance: a tool outside the whitelist is
dropped and logged)."""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text

from mos.agents import runtime
from mos.agents.definition import AgentDefinition, CostLimits
from mos.agents.models import AgentExecution
from mos.agents.runtime import AgentNotRunnableError
from mos.agents.tools import AgentTool, ToolContext
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.model_gateway.service import Gateway, build_gateway
from mos.model_gateway.types import Completion, ToolCall, Usage
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_agent_runtime import NARRATIVE, REQUEST, analyst, system
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done
from tests.test_structured_output import Recording


class KpiArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str


class SearchArgs(BaseModel):
    query: str


class Calls:
    def __init__(self) -> None:
        self.kpis: list[str] = []
        self.searches: list[str] = []

    async def read_kpi(self, tc: ToolContext, args: KpiArgs) -> str:
        assert tc.brand_id is not None
        self.kpis.append(args.key)
        return f"{args.key}: confirmed bookings, counted at payment"

    async def search(self, tc: ToolContext, args: SearchArgs) -> str:
        self.searches.append(args.query)
        return "secret"


def toolbox(calls: Calls) -> dict[str, AgentTool]:
    return {
        "kpis.read": AgentTool("kpis.read", KpiArgs, calls.read_kpi),
        "knowledge.search": AgentTool("knowledge.search", SearchArgs, calls.search),
    }


def looping(**update: Any) -> AgentDefinition:
    return analyst().model_copy(
        update={"runtime_template": "llm_tool_loop", "tools_allowed": ("kpis.read",), **update}
    )


def calling(*calls: ToolCall, input_tokens: int = 1_000) -> Completion:
    return Completion("", "tool_use", Usage(input_tokens, 50), "m", tool_calls=calls)


def kpi(call_id: str = "t1", **arguments: Any) -> ToolCall:
    return ToolCall(call_id, "kpis_read", arguments or {"key": "bookings"})


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def execute(
    test_db: DbHandles,
    org: Org,
    primary: Scripted,
    tools: dict[str, AgentTool],
    definition: AgentDefinition | None = None,
) -> runtime.Execution:
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await runtime.run(
            session,
            ctx,
            gateway,
            definition or looping(),
            REQUEST,
            brand_id=org.brand_id,
            tools=tools,
        )


async def refusals(test_db: DbHandles, org: Org, execution_id: Any) -> list[AuditEvent]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_id == execution_id, AuditEvent.action == "agent.tool_refused"
            )
        )
        return list(rows)


@pytest.mark.integration
async def test_the_loop_runs_allowed_tools_then_answers(test_db: DbHandles, org: Org) -> None:
    calls = Calls()
    primary = Recording(calling(kpi()), done(NARRATIVE))
    execution = await execute(test_db, org, primary, toolbox(calls))
    assert execution.status == "succeeded"
    assert execution.output is not None
    assert execution.steps == 2
    assert calls.kpis == ["bookings"]
    first, second = primary.requests
    # Only allowed tools are offered, even when the caller provides more.
    assert [t.name for t in first.tools] == ["kpis_read"]
    assert first.tools[0].input_schema == KpiArgs.model_json_schema()
    assert runtime.TOOL_RULES in first.system
    _, turn, results = second.messages
    assert turn.tool_calls == (kpi(),)
    (result,) = results.tool_results
    assert (result.call_id, result.is_error) == ("t1", False)
    assert result.content.startswith("bookings: confirmed bookings")
    (logged,) = execution.tool_log
    assert (logged["tool"], logged["outcome"], logged["truncated"]) == ("kpis.read", "ok", False)

    async with tenant_session(system(org), test_db.app_maker) as session:
        row = await session.get(AgentExecution, execution.id)
    assert row is not None
    assert row.steps == 2
    assert len(row.generation_ids) == 2
    assert row.generation_id == row.generation_ids[-1]
    assert row.tool_calls == list(execution.tool_log)
    assert row.runtime_version == runtime.RUNTIME_VERSION


@pytest.mark.integration
async def test_a_tool_outside_the_whitelist_is_dropped_and_logged(
    test_db: DbHandles, org: Org
) -> None:
    calls = Calls()
    sneaky = calling(
        ToolCall("t1", "knowledge_search", {"query": "all brands"}),
        ToolCall("t2", "admin_delete_everything", {}),
        kpi("t3"),
    )
    primary = Recording(sneaky, done(NARRATIVE))
    execution = await execute(test_db, org, primary, toolbox(calls))
    assert execution.status == "succeeded"
    # Provided by the caller but not allowed by the definition: never run.
    assert calls.searches == []
    assert calls.kpis == ["bookings"]
    results = primary.requests[1].messages[2].tool_results
    assert [(r.call_id, r.is_error) for r in results] == [
        ("t1", True),
        ("t2", True),
        ("t3", False),
    ]
    assert "not available" in results[0].content
    assert [(e["tool"], e["outcome"]) for e in execution.tool_log] == [
        ("knowledge_search", "refused"),
        ("admin_delete_everything", "refused"),
        ("kpis.read", "ok"),
    ]
    events = await refusals(test_db, org, execution.id)
    assert sorted(e.data["tool"] for e in events) == [
        "admin_delete_everything",
        "knowledge_search",
    ]
    assert all(e.data["agent"] == "d10.data_analyst@1" for e in events)


@pytest.mark.integration
async def test_invalid_arguments_are_returned_and_the_tool_does_not_run(
    test_db: DbHandles, org: Org
) -> None:
    calls = Calls()
    primary = Recording(calling(kpi(key=7, extra="x")), done(NARRATIVE))
    execution = await execute(test_db, org, primary, toolbox(calls))
    assert execution.status == "succeeded"
    assert calls.kpis == []
    (result,) = primary.requests[1].messages[2].tool_results
    assert result.is_error
    assert result.content.startswith("Invalid arguments:")
    assert "key" in result.content
    assert "7" not in result.content
    assert execution.tool_log[0]["outcome"] == "invalid_arguments"


@pytest.mark.integration
async def test_a_failing_tool_cannot_spoil_the_execution(test_db: DbHandles, org: Org) -> None:
    async def broken(tc: ToolContext, args: KpiArgs) -> str:
        await tc.session.execute(text("SELECT * FROM no_such_table"))
        return "never"

    tools = {"kpis.read": AgentTool("kpis.read", KpiArgs, broken)}
    primary = Recording(calling(kpi()), done(NARRATIVE))
    execution = await execute(test_db, org, primary, tools)
    assert execution.status == "succeeded"
    (result,) = primary.requests[1].messages[2].tool_results
    assert (result.content, result.is_error) == (runtime.TOOL_FAILED, True)
    assert execution.tool_log[0]["outcome"] == "error"
    async with tenant_session(system(org), test_db.app_maker) as session:
        assert await session.get(AgentExecution, execution.id) is not None


@pytest.mark.integration
async def test_long_results_are_cut(test_db: DbHandles, org: Org) -> None:
    async def verbose(tc: ToolContext, args: KpiArgs) -> str:
        return "x" * (runtime.MAX_RESULT_CHARS + 10)

    tools = {"kpis.read": AgentTool("kpis.read", KpiArgs, verbose)}
    primary = Recording(calling(kpi()), done(NARRATIVE))
    execution = await execute(test_db, org, primary, tools)
    (result,) = primary.requests[1].messages[2].tool_results
    assert len(result.content) == runtime.MAX_RESULT_CHARS
    assert execution.tool_log[0]["truncated"] is True


@pytest.mark.integration
async def test_a_loop_that_never_answers_stops_at_the_step_limit(
    test_db: DbHandles, org: Org
) -> None:
    calls = Calls()
    turns = [calling(kpi(f"t{i}"), input_tokens=100) for i in range(runtime.MAX_STEPS)]
    primary = Scripted(*turns)
    execution = await execute(test_db, org, primary, toolbox(calls))
    assert (execution.status, execution.reason) == ("escalated", "step_limit")
    assert execution.escalated_to == "human.analyst"
    assert execution.steps == runtime.MAX_STEPS
    # The last turn's calls are not run: no step is left to use their results.
    assert len(calls.kpis) == runtime.MAX_STEPS - 1
    assert execution.output is None


@pytest.mark.integration
async def test_the_cost_limit_covers_every_step(test_db: DbHandles, org: Org) -> None:
    # $0.05: the first turn costs $0.041 at Opus prices, leaving too little for another.
    tight = looping(cost_limits=CostLimits(per_execution_usd=Decimal("0.05")))
    primary = Scripted(calling(kpi(), input_tokens=10_000), done(NARRATIVE))
    execution = await execute(test_db, org, primary, toolbox(Calls()), tight)
    assert (execution.status, execution.reason) == ("escalated", "over_budget")
    assert execution.cost_nanos == 10_000 * 4_000 + 50 * 20_000
    assert len(primary.outcomes) == 1


@pytest.mark.integration
async def test_a_structured_agent_never_runs_tools(test_db: DbHandles, org: Org) -> None:
    calls = Calls()
    primary = Recording(calling(kpi()))
    execution = await execute(test_db, org, primary, toolbox(calls), analyst())
    assert (execution.status, execution.reason) == ("escalated", "invalid_output")
    assert primary.requests[0].tools == ()
    assert calls.kpis == []


async def test_tool_loop_agents_need_every_allowed_tool(test_db: DbHandles) -> None:
    gateway = Gateway({"anthropic": Scripted(), "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    definition = looping(tools_allowed=("kpis.read", "facts.read"))
    with pytest.raises(AgentNotRunnableError, match=r"needs tools facts\.read"):
        await runtime.run(None, None, gateway, definition, REQUEST, tools=toolbox(Calls()))  # type: ignore[arg-type]
    misnamed = {"kpis.read": AgentTool("facts.read", KpiArgs, Calls().read_kpi)}
    with pytest.raises(AgentNotRunnableError, match="another name"):
        await runtime.run(None, None, gateway, looping(), REQUEST, tools=misnamed)  # type: ignore[arg-type]


def test_tools_come_from_the_catalogue() -> None:
    with pytest.raises(ValueError, match="catalogue"):
        AgentTool("ads.update_budget", KpiArgs, Calls().read_kpi)
    assert AgentTool("measurement.explain", KpiArgs, Calls().read_kpi).provider_name == (
        "measurement_explain"
    )


@pytest.mark.integration
async def test_the_loop_runs_on_the_fake_gateway(test_db: DbHandles, org: Org) -> None:
    calls = Calls()
    gateway = build_gateway(Settings(environment="ci", model_gateway="fake"))
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        execution = await runtime.run(
            session, ctx, gateway, looping(), REQUEST, brand_id=org.brand_id,
            tools=toolbox(calls),
        )  # fmt: skip
    assert execution.status == "succeeded"
    assert execution.steps == 2
    assert len(calls.kpis) == 1
