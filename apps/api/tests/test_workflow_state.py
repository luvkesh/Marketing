"""Business state of workflows and tasks (backlog 2.2.2): invalid transitions are rejected,
guarded steps need their evidence, and every change writes its audit and outbox events."""

from collections.abc import AsyncIterator
from itertools import pairwise
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.governance import approvals
from mos.governance import service as governance
from mos.governance.gateway import Requester
from mos.iam.permissions import permissions_for
from mos.outbox.models import OutboxEvent
from mos.workflow import service
from mos.workflow import state_machine as sm
from mos.workflow.models import Task, WorkflowInstance
from mos.workflow.service import Evidence
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Delegated, Org, publish, submit
from tests.test_connector_sync import make_org

HAPPY_PATH = [
    "draft",
    "planned",
    "assigned",
    "in_progress",
    "qa_review",
    "approved",
    "scheduled",
    "executing",
    "completed",
    "measuring",
    "optimizing",
    "archived",
]

# --- the state machine ---------------------------------------------------------------------


def test_the_main_path_is_allowed() -> None:
    for current, target in pairwise(HAPPY_PATH):
        assert sm.plan(current, target, None) == sm.Move(target, None)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("draft", "approved"),
        ("in_progress", "completed"),
        ("qa_review", "scheduled"),
        ("scheduled", "planned"),
        ("completed", "executing"),
        ("draft", "draft"),
        ("draft", "teleported"),
    ],
)
def test_invalid_transitions_are_rejected(current: str, target: str) -> None:
    with pytest.raises(sm.InvalidTransitionError):
        sm.plan(current, target, None)


@pytest.mark.parametrize("final", sorted(sm.TERMINAL))
def test_final_states_are_final(final: str) -> None:
    for target in sm.STATES:
        with pytest.raises(sm.InvalidTransitionError):
            sm.plan(final, target, None)


def test_every_active_state_follows_the_table() -> None:
    for current in sm.ACTIVE:
        for target in sm.STATES:
            allowed = target != current and (
                target in sm.EDGES.get(current, frozenset())
                or target in sm.HOLDS
                or target == "cancelled"
            )
            if allowed:
                sm.plan(current, target, None)
            else:
                with pytest.raises(sm.InvalidTransitionError):
                    sm.plan(current, target, None)


def test_holds_resume_to_where_they_were() -> None:
    assert sm.plan("executing", "paused", None) == sm.Move("paused", "executing")
    assert sm.plan("paused", "executing", "executing") == sm.Move("executing", None)
    assert sm.plan("paused", "cancelled", "executing") == sm.Move("cancelled", None)
    with pytest.raises(sm.InvalidTransitionError, match="only resume to executing"):
        sm.plan("paused", "scheduled", "executing")
    with pytest.raises(sm.InvalidTransitionError):
        sm.plan("paused", "blocked", "executing")


# --- the service ---------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def agent(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="agent", actor_id=UUID(int=42))


def person(org: Org, role: str, user: int) -> OrgContext:
    return OrgContext(
        org_id=org.org_id,
        actor_type="user",
        actor_id=UUID(int=user),
        user_id=UUID(int=user),
        role=role,
        permissions=permissions_for(role),
    )


async def new_workflow(test_db: DbHandles, org: Org, ctx: OrgContext | None = None) -> UUID:
    ctx = ctx or agent(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await service.create_instance(
            session,
            ctx,
            brand_id=org.brand_id,
            definition_key="content_production",
            definition_version=1,
            trigger_type="manual",
        )
        return instance.id


async def move(
    test_db: DbHandles,
    ctx: OrgContext,
    instance_id: UUID,
    *targets: str,
    evidence: Evidence = Evidence(),  # noqa: B008
) -> WorkflowInstance:
    async with tenant_session(ctx, test_db.app_maker) as session:
        item = await session.get(WorkflowInstance, instance_id)
        assert item is not None
        for target in targets:
            await service.transition(session, ctx, item, target, evidence)
        return item


@pytest.mark.integration
async def test_tasks_form_a_bounded_graph(test_db: DbHandles, org: Org) -> None:
    ctx = agent(org)
    instance_id = await new_workflow(test_db, org)
    other_id = await new_workflow(test_db, org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, instance_id)
        other = await session.get(WorkflowInstance, other_id)
        assert instance is not None
        assert other is not None
        brief = await service.add_task(session, ctx, instance, key="brief")
        chain = [brief]
        for level in range(2, sm.MAX_DEPTH + 1):
            chain.append(
                await service.add_task(
                    session, ctx, instance, key=f"step-{level}", depends_on=[chain[-1].id]
                )
            )
        assert [t.depth for t in chain] == list(range(1, sm.MAX_DEPTH + 1))
        with pytest.raises(service.LoopGuardError, match="levels deep"):
            await service.add_task(
                session, ctx, instance, key="too-deep", depends_on=[chain[-1].id]
            )
        foreign = await service.add_task(session, ctx, other, key="elsewhere")
        with pytest.raises(ValueError, match="same workflow"):
            await service.add_task(session, ctx, instance, key="mixed", depends_on=[foreign.id])


@pytest.mark.integration
async def test_every_step_writes_audit_and_outbox_events(test_db: DbHandles, org: Org) -> None:
    instance_id = await new_workflow(test_db, org)
    await move(test_db, agent(org), instance_id, "planned", "assigned")
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.entity_id == instance_id)
                .order_by(OutboxEvent.id)
            )
        )
        audits = await session.scalar(
            select(func.count()).where(AuditEvent.entity_id == instance_id)
        )
    assert [(e.event_type, e.data.get("to", e.data.get("state"))) for e in events] == [
        ("workflow.created", "draft"),
        ("workflow.state_changed", "planned"),
        ("workflow.state_changed", "assigned"),
    ]
    assert events[1].data == {"from": "draft", "to": "planned"}
    assert (events[1].brand_id, events[1].actor_type) == (org.brand_id, "agent")
    assert audits == 3


@pytest.mark.integration
async def test_invalid_steps_change_nothing(test_db: DbHandles, org: Org) -> None:
    instance_id = await new_workflow(test_db, org)
    with pytest.raises(sm.InvalidTransitionError):
        await move(test_db, agent(org), instance_id, "executing")
    with pytest.raises(sm.InvalidTransitionError, match="reason"):
        await move(test_db, agent(org), instance_id, "paused")
    instance = await move(test_db, agent(org), instance_id)
    assert instance.state == "draft"


@pytest.mark.integration
async def test_creators_cannot_approve_their_own_work(test_db: DbHandles, org: Org) -> None:
    writer = agent(org)
    instance_id = await new_workflow(test_db, org, writer)
    await move(test_db, writer, instance_id, "planned", "assigned", "in_progress", "qa_review")
    with pytest.raises(sm.InvalidTransitionError, match="own work"):
        await move(test_db, writer, instance_id, "approved")
    reviewer = OrgContext(org_id=org.org_id, actor_type="agent", actor_id=UUID(int=43))
    assert (await move(test_db, reviewer, instance_id, "approved")).state == "approved"


@pytest.mark.integration
async def test_human_approvals_need_a_person_who_decides(test_db: DbHandles, org: Org) -> None:
    instance_id = await new_workflow(test_db, org)
    reviewer = OrgContext(org_id=org.org_id, actor_type="agent", actor_id=UUID(int=43))
    await move(test_db, agent(org), instance_id, "planned", "assigned", "in_progress", "qa_review")
    await move(test_db, reviewer, instance_id, "approved", "awaiting_approval")
    for ctx in (reviewer, person(org, "marketer", 7)):
        with pytest.raises(sm.InvalidTransitionError, match="decide approvals"):
            await move(test_db, ctx, instance_id, "approved")
    approver = person(org, "approver", 8)
    assert (await move(test_db, approver, instance_id, "approved")).state == "approved"


@pytest.mark.integration
async def test_nothing_runs_without_an_allow_decision_or_completes_unverified(
    test_db: DbHandles, org: Org
) -> None:
    instance_id = await new_workflow(test_db, org)
    reviewer = OrgContext(org_id=org.org_id, actor_type="agent", actor_id=UUID(int=43))
    await move(test_db, agent(org), instance_id, "planned", "assigned", "in_progress", "qa_review")
    await move(test_db, reviewer, instance_id, "approved")
    with pytest.raises(sm.InvalidTransitionError, match="Action Gateway decision"):
        await move(test_db, agent(org), instance_id, "scheduled")
    denied = await submit(
        test_db,
        org,
        publish(
            org,
            "ads-1",
            action_type="ads.budget_change",
            department="paid_media",
            channel="meta_ads",
            estimated_cost_minor=500_000,
            currency="INR",
        ),
    )
    assert denied.request.decision != "allow"
    with pytest.raises(sm.InvalidTransitionError, match="decided"):
        await move(
            test_db,
            agent(org),
            instance_id,
            "scheduled",
            evidence=Evidence(action_request_id=denied.request.id),
        )
    allowed = await submit(test_db, org, publish(org, "post-1"))
    assert allowed.request.decision == "allow"
    await move(
        test_db,
        agent(org),
        instance_id,
        "scheduled",
        "executing",
        evidence=Evidence(action_request_id=allowed.request.id),
    )
    with pytest.raises(sm.InvalidTransitionError, match="verification_ref"):
        await move(test_db, agent(org), instance_id, "completed")
    done = await move(
        test_db, agent(org), instance_id, "completed", evidence=Evidence(verification_ref="ig:123")
    )
    assert done.state == "completed"


@pytest.mark.integration
async def test_a_decision_waiting_for_approval_runs_once_approved(
    test_db: DbHandles, org: Org
) -> None:
    instance_id = await new_workflow(test_db, org)
    reviewer = OrgContext(org_id=org.org_id, actor_type="agent", actor_id=UUID(int=43))
    await move(test_db, agent(org), instance_id, "planned", "assigned", "in_progress", "qa_review")
    await move(test_db, reviewer, instance_id, "approved")
    owner = org.ctx()
    async with tenant_session(owner, test_db.app_maker) as session:
        await governance.set_autonomy(session, owner, level=3, department="organic_social")
    waiting = await submit(
        test_db,
        org,
        publish(org, "agent-post"),
        Requester("agent", "d6.channel_specialist@1"),
        delegations=Delegated("content.publish"),
    )
    assert waiting.request.decision == "needs_approval"
    scheduled = Evidence(action_request_id=waiting.request.id)
    with pytest.raises(sm.InvalidTransitionError, match="waiting for a person"):
        await move(test_db, agent(org), instance_id, "scheduled", evidence=scheduled)
    async with tenant_session(owner, test_db.app_maker) as session:
        row = await approvals.for_request(session, waiting.request.id)
        assert row is not None
        await approvals.decide(session, owner, row.id, approve=True)
    moved = await move(test_db, agent(org), instance_id, "scheduled", evidence=scheduled)
    assert moved.state == "scheduled"


@pytest.mark.integration
async def test_pauses_resume_and_revisions_are_capped(test_db: DbHandles, org: Org) -> None:
    ctx = agent(org)
    instance_id = await new_workflow(test_db, org)
    await move(test_db, ctx, instance_id, "planned")
    paused = await move(
        test_db, ctx, instance_id, "paused", evidence=Evidence(reason="brand pause")
    )
    assert (paused.state, paused.held_from, paused.state_reason) == (
        "paused",
        "planned",
        "brand pause",
    )
    resumed = await move(test_db, ctx, instance_id, "planned")
    assert (resumed.state, resumed.held_from) == ("planned", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, instance_id)
        assert instance is not None
        task = await service.add_task(session, ctx, instance, key="caption")
        for target in ("planned", "assigned", "in_progress"):
            await service.transition(session, ctx, task, target)
        fix = Evidence(reason="tone is off")
        for _ in range(sm.MAX_REVISIONS):
            await service.transition(session, ctx, task, "qa_review")
            await service.transition(session, ctx, task, "revision_required", fix)
            await service.transition(session, ctx, task, "in_progress")
        await service.transition(session, ctx, task, "qa_review")
        with pytest.raises(sm.InvalidTransitionError, match="escalate"):
            await service.transition(session, ctx, task, "revision_required", fix)
        assert task.revisions == sm.MAX_REVISIONS


@pytest.mark.integration
async def test_two_writers_cannot_both_move_an_item(test_db: DbHandles, org: Org) -> None:
    ctx = agent(org)
    instance_id = await new_workflow(test_db, org)
    async with tenant_session(ctx, test_db.app_maker) as first:
        mine = await first.get(WorkflowInstance, instance_id)
        assert mine is not None
        async with tenant_session(ctx, test_db.app_maker) as second:
            theirs = await second.get(WorkflowInstance, instance_id)
            assert theirs is not None
            await service.transition(second, ctx, theirs, "planned")
        with pytest.raises(service.ConcurrentChangeError):
            await service.transition(first, ctx, mine, "cancelled", Evidence(reason="stop"))
        await first.rollback()
    assert (await move(test_db, ctx, instance_id)).state == "planned"


@pytest.mark.integration
async def test_workflow_state_is_isolated_and_history_is_kept(
    test_db: DbHandles, client: AsyncClient, org: Org
) -> None:
    instance_id = await new_workflow(test_db, org)
    other = await make_org(client)
    async with tenant_session(other.ctx(), test_db.app_maker) as session:
        assert await session.get(WorkflowInstance, instance_id) is None
        rows: Any = await session.scalar(select(func.count()).select_from(OutboxEvent))
        assert rows == 0
    for statement in (
        "DELETE FROM workflow_instance",
        "DELETE FROM task",
        "UPDATE outbox_event SET data = '{}'",
    ):
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            with pytest.raises(DBAPIError, match="permission denied"):
                await session.execute(text(statement))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        assert await session.scalar(select(func.count()).select_from(Task)) == 0
