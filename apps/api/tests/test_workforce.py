"""The AI workforce (backlog 2.3.6): the agent hierarchy, each agent's versions with where they
stand with their evals, and a brand's executions and spend per agent."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.agents import evaluation
from mos.agents.contracts import AnalysisRequest
from mos.agents.models import AgentExecution
from mos.agents.registry import fingerprint, registry
from mos.core.db import tenant_session
from mos.governance.catalog import DEPARTMENTS
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_agent_runtime import NARRATIVE, REQUEST, execute
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import Scripted, done
from tests.test_workflow_runs import new_run, three_task_graph


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def ran(
    test_db: DbHandles,
    org: Org,
    *,
    agent_id: str = "d10.data_analyst",
    brand_id: UUID | None = None,
    task_id: UUID | None = None,
    status: str = "succeeded",
    cost_nanos: int = 1_000,
    days_ago: float = 0,
    tool_calls: int = 0,
    tools: list[dict[str, Any]] | None = None,
) -> UUID:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        row = AgentExecution(
            organization_id=org.org_id,
            brand_id=brand_id or org.brand_id,
            task_id=task_id,
            agent_id=agent_id,
            agent_version=1,
            definition_hash="0" * 64,
            runtime_template="llm_structured",
            runtime_version=1,
            input_contract="data_analyst.request@1",
            output_contract="data_analyst.narrative@1",
            input_hash="1" * 64,
            status=status,
            reason=None if status == "succeeded" else "invalid_output",
            escalated_to="human.analyst" if status == "escalated" else None,
            output={"ok": True} if status == "succeeded" else None,
            tool_calls=tools if tools is not None else [{"name": "kpi.lookup"}] * tool_calls,
            cost_nanos=cost_nanos,
            cost_limit_nanos=500_000_000,
            currency="USD",
            over_limit=False,
            latency_ms=25,
            requested_by_type="workflow",
            created_at=datetime.now(UTC) - timedelta(days=days_ago),
        )
        session.add(row)
        await session.flush()
        return row.id


def url(org: Org, path: str = "", brand_id: UUID | None = None) -> str:
    return f"{org.base}/brands/{brand_id or org.brand_id}/agents{path}"


@pytest.mark.integration
async def test_the_hierarchy_has_the_cmo_and_every_department(
    client: AsyncClient, org: Org
) -> None:
    r = await client.get(url(org), headers=auth(org.owner))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 30
    assert [(a["id"], a["status"]) for a in body["cmo"]] == [
        ("cmo.monthly_planner", "active"),
        ("cmo.planner", "active"),
        ("cmo.strategist", "active"),
    ]
    assert [(d["code"], d["key"]) for d in body["departments"]] == [
        (f"D{i}", key) for i, key in enumerate(DEPARTMENTS, start=1)
    ]
    by_key = {d["key"]: [a["id"] for a in d["agents"]] for d in body["departments"]}
    # The CMO sits above the departments, not inside Executive Strategy (only the chat
    # assistant is there).
    assert by_key["executive_strategy"] == ["d0.assistant"]
    assert by_key["analytics"] == ["d10.data_analyst"]
    assert by_key["qa_governance"] == ["d5.brand_guardian", "d5.content_critic"]
    analyst = body["departments"][DEPARTMENTS.index("analytics")]["agents"][0]
    assert analyst | {"role": ""} == {
        "id": "d10.data_analyst",
        "department": "analytics",
        "current_version": 1,
        "latest_version": 1,
        "status": "active",
        "role": "",
        "runtime_template": "llm_structured",
        "activity": {"executions": 0, "by_status": {}, "cost_nanos": {}, "last_run_at": None},
    }


@pytest.mark.integration
async def test_activity_is_this_brand_s_within_the_window(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run = await new_run(test_db, org)
    tasks = await three_task_graph(test_db, org, run)
    await ran(test_db, org, cost_nanos=1_500, days_ago=2)
    newest = await ran(test_db, org, task_id=tasks["analyse"], tool_calls=2, cost_nanos=700)
    escalated = await ran(test_db, org, status="escalated", cost_nanos=300, days_ago=1)
    await ran(test_db, org, cost_nanos=9_000, days_ago=40)
    await ran(test_db, org, agent_id="d5.brand_guardian", cost_nanos=50)
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    other_brand = UUID(second.json()["id"])
    await ran(test_db, org, brand_id=other_brand, cost_nanos=123_456)
    other = await make_org(client)
    await ran(test_db, other, cost_nanos=777)

    h = auth(org.owner)
    body = (await client.get(url(org), headers=h)).json()
    analytics = body["departments"][DEPARTMENTS.index("analytics")]["agents"][0]["activity"]
    assert analytics["executions"] == 3
    assert analytics["by_status"] == {"succeeded": 2, "escalated": 1}
    assert analytics["cost_nanos"] == {"USD": 2_500}
    wider = (await client.get(url(org), params={"days": 90}, headers=h)).json()
    assert wider["departments"][DEPARTMENTS.index("analytics")]["agents"][0]["activity"][
        "cost_nanos"
    ] == {"USD": 11_500}

    detail = await client.get(url(org, "/d10.data_analyst"), headers=h)
    assert detail.status_code == 200, detail.text
    found = detail.json()
    assert found["activity"]["executions"] == 3
    # Newest first, the old one included: the list is not limited to the window.
    executions = found["executions"]
    assert [e["cost_nanos"] for e in executions] == [700, 300, 1_500, 9_000]
    first = executions[0]
    assert (first["id"], first["run_id"], first["task_key"], first["tool_calls"]) == (
        str(newest),
        str(run),
        "analyse",
        2,
    )
    assert executions[1]["run_id"] is None
    only = await client.get(
        url(org, "/d10.data_analyst"), params={"status": "escalated"}, headers=h
    )
    assert [e["id"] for e in only.json()["executions"]] == [str(escalated)]
    assert [e["escalated_to"] for e in only.json()["executions"]] == ["human.analyst"]
    limited = await client.get(url(org, "/d10.data_analyst"), params={"limit": 1}, headers=h)
    assert len(limited.json()["executions"]) == 1

    elsewhere = (await client.get(url(org, "/d10.data_analyst", other_brand), headers=h)).json()
    assert [e["cost_nanos"] for e in elsewhere["executions"]] == [123_456]


@pytest.mark.integration
async def test_isolation_and_unknown_agents(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    await ran(test_db, org)
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    seen = await client.get(url(org, "/d10.data_analyst"), headers=auth(viewer))
    assert seen.status_code == 200
    assert len(seen.json()["executions"]) == 1

    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    other_brand = UUID(second.json()["id"])
    limited, _ = await add_member(
        test_db, org.org_id, org.owner_id, "analyst", brand_ids=[other_brand]
    )
    assert (await client.get(url(org), headers=auth(limited))).status_code == 404
    assert (await client.get(url(org, "", other_brand), headers=auth(limited))).status_code == 200

    outsider = await make_org(client)
    assert (await client.get(url(org), headers=auth(outsider.owner))).status_code == 404
    assert (
        await client.get(url(org, "/d10.data_analyst"), headers=auth(outsider.owner))
    ).status_code == 404
    missing = await client.get(url(org, "/d99.nobody"), headers=auth(org.owner))
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert (
        await client.get(url(org), params={"days": 0}, headers=auth(org.owner))
    ).status_code == 422


@pytest.mark.integration
async def test_a_version_shows_its_definition_and_eval_standing(
    client: AsyncClient, org: Org
) -> None:
    found = (await client.get(url(org, "/d5.brand_guardian"), headers=auth(org.owner))).json()
    definition = registry().get("d5.brand_guardian")
    assert definition is not None
    assert (found["department"], found["department_code"], found["current_version"]) == (
        "qa_governance",
        "D5",
        1,
    )
    [version] = found["versions"]
    assert version["instructions"] == definition.instructions
    assert version["fingerprint"] == fingerprint(definition)
    assert version["cost_limit_nanos"] == definition.cost_limits.per_execution_nanos
    assert version["cost_currency"] == "USD"
    assert version["actions_prohibited"] == list(definition.actions_prohibited)
    # Activated before evals could run (no provider key yet).
    assert version["evaluation"]["standing"] == "exempt"
    assert found["eval_set"]["cases"] >= evaluation.MIN_CASES
    assert found["eval_set"]["adversarial"] >= 1


# --- one execution --------------------------------------------------------------------------

EMAIL = "priya.sharma@example.com"


@pytest.mark.integration
async def test_an_execution_shows_its_output_and_redacted_model_calls(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    asked = AnalysisRequest.model_validate(
        REQUEST.model_dump() | {"question": f"How did bookings do? Ask {EMAIL} if unsure."}
    )
    done_run = await execute(test_db, org, Scripted(done(NARRATIVE)), payload=asked)
    path = f"/d10.data_analyst/executions/{done_run.id}"
    r = await client.get(url(org, path), headers=auth(org.owner))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["id"], body["agent_id"], body["status"]) == (
        str(done_run.id),
        "d10.data_analyst",
        "succeeded",
    )
    assert body["output"] == json.loads(NARRATIVE)
    assert body["validation"] == {"version": 1, "issues": []}
    assert (body["checks"], body["tools"], body["transcripts_visible"]) == (None, [], True)
    [call] = body["model_calls"]
    assert (call["attempt"], call["status"], call["output_tokens"]) == (1, "succeeded", 100)
    assert call["cost_nanos"] == body["cost_nanos"] > 0
    transcript = call["transcript"]
    assert transcript["structured"] is True
    assert transcript["redactions"] == {"email": 1}
    assert [m["role"] for m in transcript["messages"]] == ["user"]
    assert "How did bookings do?" in transcript["messages"][0]["text"]
    assert transcript["answer"] == NARRATIVE
    # Stored redacted, so never served: not even to the owner.
    assert EMAIL not in r.text

    # Two attempts at a valid answer, then a hand-over: both calls show, in order.
    invalid = await execute(test_db, org, Scripted(done('{"summary": "x"}'), done("not json")))
    found = (
        await client.get(
            url(org, f"/d10.data_analyst/executions/{invalid.id}"), headers=auth(org.owner)
        )
    ).json()
    assert (found["status"], found["reason"], found["output"]) == (
        "escalated",
        "invalid_output",
        None,
    )
    assert [c["transcript"]["answer"] for c in found["model_calls"]] == [
        '{"summary": "x"}',
        "not json",
    ]


@pytest.mark.integration
async def test_transcripts_are_for_members_who_read_the_audit_log(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    ran_once = await execute(test_db, org, Scripted(done(NARRATIVE)))
    path = f"/d10.data_analyst/executions/{ran_once.id}"
    for role, sees in (("viewer", False), ("marketer", False), ("analyst", True)):
        member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
        body = (await client.get(url(org, path), headers=auth(member))).json()
        assert body["transcripts_visible"] is sees, role
        assert (body["model_calls"][0]["transcript"] is not None) is sees, role
        # Everyone who can see the brand sees what happened and what it cost.
        assert body["output"] == json.loads(NARRATIVE)
        assert body["model_calls"][0]["input_tokens"] == 1_000

    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    other_brand = UUID(second.json()["id"])
    h = auth(org.owner)
    assert (await client.get(url(org, path, other_brand), headers=h)).status_code == 404
    wrong_agent = url(org, f"/d5.brand_guardian/executions/{ran_once.id}")
    assert (await client.get(wrong_agent, headers=h)).status_code == 404
    outsider = await make_org(client)
    assert (await client.get(url(org, path), headers=auth(outsider.owner))).status_code == 404
    elsewhere = await ran(test_db, outsider)
    leaked = url(org, f"/d10.data_analyst/executions/{elsewhere}")
    assert (await client.get(leaked, headers=h)).status_code == 404


def test_eval_standing() -> None:
    v1 = registry().get("d10.data_analyst")
    assert v1 is not None
    v2 = v1.model_copy(update={"version": 2})
    draft = v1.model_copy(update={"version": 3, "status": "draft"})

    def record(definition_hash: str, score: float) -> evaluation.EvalRecord:
        return evaluation.EvalRecord(
            definition_hash=definition_hash,
            eval_set_digest="a" * 64,
            score=score,
            cases=5,
            route="fake/fake-model@1",
            run_on=date(2026, 12, 13),
            cost_nanos=0,
        )

    assert evaluation.standing(v1, {})[0] == "exempt"
    assert evaluation.standing(v2, {})[0] == "missing"
    assert evaluation.standing(draft, {})[0] == "not_required"
    passed = record(fingerprint(v2), 0.8)
    assert evaluation.standing(v2, {v2.ref: passed}) == ("passed", passed)
    assert evaluation.standing(v2, {v2.ref: record(fingerprint(v2), 0.6)})[0] == "failed"
    assert evaluation.standing(v2, {v2.ref: record(fingerprint(v1), 1.0)})[0] == "outdated"


@pytest.mark.integration
async def test_an_executions_look_ups_say_what_each_tool_does(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """t5-05: people read what a look-up does, not its tool id; a name the model made up
    has no label."""
    calls: list[dict[str, Any]] = [
        {"tool": "claims.read", "outcome": "ok", "ms": 3},
        {"tool": "settings_read", "outcome": "refused"},
        {"tool": "made_up", "outcome": "refused"},
    ]
    run_id = await ran(test_db, org, tools=calls)
    r = await client.get(
        url(org, f"/d10.data_analyst/executions/{run_id}"), headers=auth(org.owner)
    )
    assert r.status_code == 200, r.text
    assert [(t["tool"], t["label"]) for t in r.json()["tools"]] == [
        ("claims.read", "Read the brand's approved claims that are valid today"),
        (
            "settings_read",
            "Read how the AI is set up for the brand: pause switches, autonomy levels and budgets",
        ),
        ("made_up", None),
    ]
