"""Workflow runs (backlog 2.2.6): listing a brand's runs, one run's task graph with what its
agents spent, and pausing and resuming a run."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents.models import AgentExecution
from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.outbox.models import OutboxEvent
from mos.workflow import service as workflow
from mos.workflow.service import Evidence
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def runs_url(org: Org, brand_id: UUID | None = None) -> str:
    return f"{org.base}/brands/{brand_id or org.brand_id}/workflows"


async def new_run(
    test_db: DbHandles, org: Org, *, key: str = "content.weekly", brand_id: UUID | None = None
) -> UUID:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        instance = await workflow.create_instance(
            session,
            org.ctx(),
            brand_id=brand_id or org.brand_id,
            definition_key=key,
            definition_version=1,
            trigger_type="manual",
        )
        return instance.id


async def move(test_db: DbHandles, org: Org, run_id: UUID, *targets: str) -> None:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        instance = await workflow.load_run(session, org.brand_id, run_id)
        assert instance is not None
        for target in targets:
            await workflow.transition(
                session, org.ctx(), instance.instance, target, Evidence(reason="test step")
            )


async def three_task_graph(test_db: DbHandles, org: Org, run_id: UUID) -> dict[str, UUID]:
    """analyse → plan → review (a person), where review also waits for analyse."""
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        graph = await workflow.load_run(session, org.brand_id, run_id)
        assert graph is not None
        instance = graph.instance
        analyse = await workflow.add_task(
            session, org.ctx(), instance, key="analyse", agent_key="d10.data_analyst"
        )
        plan = await workflow.add_task(
            session,
            org.ctx(),
            instance,
            key="plan",
            agent_key="d01.growth_planner",
            depends_on=[analyse.id],
        )
        review = await workflow.add_task(
            session, org.ctx(), instance, key="review", depends_on=[plan.id, analyse.id]
        )
        await workflow.transition(session, org.ctx(), analyse, "planned")
        return {"analyse": analyse.id, "plan": plan.id, "review": review.id}


async def record_execution(
    test_db: DbHandles,
    org: Org,
    task_id: UUID,
    *,
    cost_nanos: int,
    status: str = "succeeded",
    reason: str | None = None,
) -> None:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        session.add(
            AgentExecution(
                organization_id=org.org_id,
                brand_id=org.brand_id,
                task_id=task_id,
                agent_id="d10.data_analyst",
                agent_version=1,
                definition_hash="0" * 64,
                runtime_template="llm_structured",
                runtime_version=1,
                input_contract="analysis_request.v1",
                output_contract="analysis_report.v1",
                input_hash="1" * 64,
                status=status,
                reason=reason,
                escalated_to="human.analyst" if status == "escalated" else None,
                output={"ok": True}
                if status == "succeeded" or reason == "validation_failed"
                else None,
                cost_nanos=cost_nanos,
                cost_limit_nanos=1_000_000_000,
                currency="USD",
                over_limit=False,
                latency_ms=10,
                requested_by_type="workflow",
            )
        )


# --- listing -------------------------------------------------------------------------------


async def test_runs_are_listed_newest_first_with_task_counts(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    first = await new_run(test_db, org, key="content.first")
    await three_task_graph(test_db, org, first)
    held = await new_run(test_db, org, key="content.held")
    await move(test_db, org, held, "paused")
    ended = await new_run(test_db, org, key="content.ended")
    await move(test_db, org, ended, "cancelled")

    r = await client.get(runs_url(org), headers=auth(org.owner))
    assert r.status_code == 200, r.text
    runs = r.json()
    assert [x["definition_key"] for x in runs] == ["content.ended", "content.held", "content.first"]
    assert runs[2]["tasks"] == {"draft": 2, "planned": 1}
    assert runs[1]["tasks"] == {}
    assert (runs[1]["state"], runs[1]["held_from"]) == ("paused", "draft")

    async def keys(status: str) -> list[str]:
        found = await client.get(runs_url(org), params={"status": status}, headers=auth(org.owner))
        assert found.status_code == 200, found.text
        return [x["definition_key"] for x in found.json()]

    assert await keys("active") == ["content.first"]
    assert await keys("held") == ["content.held"]
    assert await keys("ended") == ["content.ended"]
    limited = await client.get(runs_url(org), params={"limit": 1}, headers=auth(org.owner))
    assert [x["definition_key"] for x in limited.json()] == ["content.ended"]
    bad = await client.get(runs_url(org), params={"status": "odd"}, headers=auth(org.owner))
    assert bad.status_code == 422


async def test_a_run_shows_its_task_graph_and_what_its_agents_spent(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run_id = await new_run(test_db, org)
    tasks = await three_task_graph(test_db, org, run_id)
    await record_execution(test_db, org, tasks["analyse"], cost_nanos=1_250_000)
    await record_execution(
        test_db,
        org,
        tasks["analyse"],
        cost_nanos=750_000,
        status="escalated",
        reason="validation_failed",
    )
    await record_execution(test_db, org, tasks["plan"], cost_nanos=3)

    r = await client.get(f"{runs_url(org)}/{run_id}", headers=auth(org.owner))
    assert r.status_code == 200, r.text
    run = r.json()
    assert (run["state"], run["can_pause"], run["can_resume"]) == ("draft", True, False)
    assert run["cost_nanos"] == {"USD": 2_000_003}
    by_key: dict[str, dict[str, Any]] = {t["key"]: t for t in run["tasks"]}
    assert [t["key"] for t in run["tasks"]] == ["analyse", "plan", "review"]
    assert [t["depth"] for t in run["tasks"]] == [1, 2, 3]
    assert by_key["analyse"]["depends_on"] == []
    assert by_key["plan"]["depends_on"] == [str(tasks["analyse"])]
    assert sorted(by_key["review"]["depends_on"]) == sorted(
        [str(tasks["analyse"]), str(tasks["plan"])]
    )
    analyse = by_key["analyse"]
    assert (analyse["state"], analyse["agent_key"]) == ("planned", "d10.data_analyst")
    assert (analyse["executions"], analyse["cost_nanos"]) == (2, {"USD": 2_000_000})
    assert (analyse["last_execution_status"], analyse["last_execution_reason"]) == (
        "escalated",
        "validation_failed",
    )
    review = by_key["review"]
    assert (review["agent_key"], review["executions"], review["cost_nanos"]) == (None, 0, {})
    assert review["last_execution_status"] is None


# --- isolation -----------------------------------------------------------------------------


async def test_runs_stay_inside_their_brand_and_organization(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run_id = await new_run(test_db, org)
    created = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    assert created.status_code == 201, created.text
    second = UUID(created.json()["id"])
    await new_run(test_db, org, key="content.second", brand_id=second)

    own = await client.get(runs_url(org), headers=auth(org.owner))
    assert [x["id"] for x in own.json()] == [str(run_id)]
    other_brand = await client.get(runs_url(org, second), headers=auth(org.owner))
    assert [x["definition_key"] for x in other_brand.json()] == ["content.second"]
    wrong_brand = await client.get(f"{runs_url(org, second)}/{run_id}", headers=auth(org.owner))
    assert wrong_brand.status_code == 404
    paused = await client.post(
        f"{runs_url(org, second)}/{run_id}/pause",
        json={"reason": "not here"},
        headers=auth(org.owner),
    )
    assert paused.status_code == 404

    # A member limited to the second brand sees nothing of the first (not even that it exists).
    limited, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer", [second])
    blocked = await client.get(runs_url(org), headers=auth(limited))
    assert blocked.status_code == 404
    allowed = await client.get(runs_url(org, second), headers=auth(limited))
    assert allowed.status_code == 200

    # Another organization's owner cannot reach the run, even through their own org's URL.
    stranger = await make_org(client)
    theirs = await client.get(
        f"{stranger.base}/brands/{stranger.brand_id}/workflows/{run_id}",
        headers=auth(stranger.owner),
    )
    assert theirs.status_code == 404
    assert (await client.get(runs_url(org), headers=auth(stranger.owner))).status_code == 404


# --- pausing and resuming -----------------------------------------------------------------


async def test_pausing_and_resuming_a_run_is_audited_and_emitted(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run_id = await new_run(test_db, org)
    await move(test_db, org, run_id, "planned", "assigned")
    url = f"{runs_url(org)}/{run_id}"
    version = (await client.get(url, headers=auth(org.owner))).json()["version"]

    paused = await client.post(
        f"{url}/pause",
        json={"reason": "Brand review this week", "expected_version": version},
        headers=auth(org.owner),
    )
    assert paused.status_code == 200, paused.text
    body = paused.json()
    assert (body["state"], body["held_from"], body["state_reason"]) == (
        "paused",
        "assigned",
        "Brand review this week",
    )
    assert (body["can_pause"], body["can_resume"]) == (False, True)

    again = await client.post(f"{url}/pause", json={"reason": "twice"}, headers=auth(org.owner))
    assert again.status_code == 409
    assert again.json()["code"] == "workflow_transition_refused"
    assert again.json()["detail"]["state"] == "paused"

    resumed = await client.post(f"{url}/resume", json={}, headers=auth(org.owner))
    assert resumed.status_code == 200, resumed.text
    assert (resumed.json()["state"], resumed.json()["held_from"]) == ("assigned", None)

    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        audits = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == run_id, AuditEvent.action == "workflow.transition")
                .order_by(AuditEvent.seq)
            )
        )
        events = list(
            await session.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.entity_id == run_id,
                    OutboxEvent.event_type == "workflow.state_changed",
                )
                .order_by(OutboxEvent.id)
            )
        )
    assert [(a.data["from"], a.data["to"]) for a in audits][-2:] == [
        ("assigned", "paused"),
        ("paused", "assigned"),
    ]
    assert audits[-2].data["reason"] == "Brand review this week"
    assert audits[-2].actor_type == "user"
    assert [(e.data["from"], e.data["to"]) for e in events][-2:] == [
        ("assigned", "paused"),
        ("paused", "assigned"),
    ]


async def test_pausing_needs_a_reason_and_the_version_that_was_shown(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run_id = await new_run(test_db, org)
    url = f"{runs_url(org)}/{run_id}"
    version = (await client.get(url, headers=auth(org.owner))).json()["version"]
    short = await client.post(f"{url}/pause", json={"reason": "x"}, headers=auth(org.owner))
    assert short.status_code == 422
    await move(test_db, org, run_id, "planned")
    stale = await client.post(
        f"{url}/pause",
        json={"reason": "Hold it", "expected_version": version},
        headers=auth(org.owner),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "concurrent_change"
    assert (await client.get(url, headers=auth(org.owner))).json()["state"] == "planned"


async def test_ended_or_running_runs_cannot_be_resumed_and_ended_ones_not_paused(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    running = await new_run(test_db, org)
    resumed = await client.post(
        f"{runs_url(org)}/{running}/resume", json={}, headers=auth(org.owner)
    )
    assert resumed.status_code == 409
    assert resumed.json()["detail"] == {"state": "draft", "why": "only a paused run resumes"}

    ended = await new_run(test_db, org)
    await move(test_db, org, ended, "cancelled")
    detail = (await client.get(f"{runs_url(org)}/{ended}", headers=auth(org.owner))).json()
    assert (detail["can_pause"], detail["can_resume"]) == (False, False)
    paused = await client.post(
        f"{runs_url(org)}/{ended}/pause", json={"reason": "Too late"}, headers=auth(org.owner)
    )
    assert paused.status_code == 409
    assert paused.json()["detail"]["why"] == "cancelled is final"


async def test_only_people_who_manage_governance_can_pause(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    run_id = await new_run(test_db, org)
    url = f"{runs_url(org)}/{run_id}"
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    marketer, _ = await add_member(test_db, org.org_id, org.owner_id, "marketer")
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    assert (await client.get(url, headers=auth(viewer))).status_code == 200
    for sub in (viewer, marketer):
        r = await client.post(f"{url}/pause", json={"reason": "Hold"}, headers=auth(sub))
        assert r.status_code == 403, sub
    r = await client.post(f"{url}/pause", json={"reason": "Hold"}, headers=auth(admin))
    assert r.status_code == 200, r.text
    r = await client.post(f"{url}/resume", json={}, headers=auth(marketer))
    assert r.status_code == 403
    assert (await client.get(url, headers=auth(viewer))).json()["state"] == "paused"
