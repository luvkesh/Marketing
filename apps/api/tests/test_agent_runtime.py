"""Agent executions with the llm_structured template (backlog 2.3.3): input contracts, the
definition's prompt and cost limit, escalation, and the agent_execution record."""

import hashlib
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.agent_context.tools import catalogue
from mos.agents import evaluation, runtime
from mos.agents.contracts import (
    CONTRACTS,
    AnalysisNarrative,
    AnalysisRequest,
    PlanningRequest,
)
from mos.agents.definition import AgentDefinition, CostLimits
from mos.agents.models import AgentExecution
from mos.agents.registry import fingerprint, registry
from mos.agents.runtime import AgentNotRunnableError, InputContractError
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway import quota
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers.fake import example
from mos.model_gateway.service import Gateway, build_gateway, prompt_bound
from mos.model_gateway.types import Completion, ProviderRejectedError, ProviderUnavailableError
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, PRICES, ROUTES, Scripted, done
from tests.test_structured_output import Recording

CALCULATION = UUID("01900000-0000-7000-8000-000000000001")
REQUEST = AnalysisRequest.model_validate(
    {
        "question": "How did bookings do last week?",
        "calculations": [
            {
                "calculation_id": str(CALCULATION),
                "kpi_key": "bookings",
                "value": "1240",
                "classification": "measured",
                "unit": "count",
                "period_start": "2026-12-01",
                "period_end": "2026-12-07",
            }
        ],
    }
)
NARRATIVE = json.dumps(
    {
        "summary": "Bookings were 1240 last week.",
        "findings": [{"statement": "Bookings were 1240.", "calculation_ids": [str(CALCULATION)]}],
        "caveats": [],
        "confidence": "high",
    }
)


def analyst() -> AgentDefinition:
    definition = registry().get("d10.data_analyst")
    assert definition is not None
    return definition


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def system(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)


async def execute(
    test_db: DbHandles,
    org: Org,
    primary: Scripted,
    backup: Scripted | None = None,
    *,
    definition: AgentDefinition | None = None,
    payload: Any = REQUEST,
    ctx: OrgContext | None = None,
    **options: Any,
) -> runtime.Execution:
    gateway = Gateway({"anthropic": primary, "backup": backup or Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = ctx or system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await runtime.run(
            session,
            ctx,
            gateway,
            definition or analyst(),
            payload,
            brand_id=options.pop("brand_id", org.brand_id),
            **options,
        )


async def stored(test_db: DbHandles, org: Org, execution_id: UUID) -> AgentExecution:
    async with tenant_session(system(org), test_db.app_maker) as session:
        row = await session.get(AgentExecution, execution_id)
    assert row is not None
    return row


async def count(test_db: DbHandles, org: Org, model: Any) -> Any:
    async with tenant_session(system(org), test_db.app_maker) as session:
        return await session.scalar(select(func.count()).select_from(model))


# --- outcomes ------------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_valid_output_is_recorded_with_its_provenance(test_db: DbHandles, org: Org) -> None:
    primary = Recording(done(NARRATIVE))
    execution = await execute(test_db, org, primary)
    assert execution.status == "succeeded"
    assert (execution.reason, execution.escalated_to) == (None, None)
    assert isinstance(execution.output, AnalysisNarrative)
    assert execution.output.findings[0].calculation_ids == [CALCULATION]

    sent = primary.requests[0]
    definition = analyst()
    assert sent.system.startswith(definition.instructions.strip())
    assert sent.system.endswith(runtime.RUNTIME_RULES)
    assert sent.task_type == definition.model_policy.task_type
    (message,) = sent.messages
    assert message.text.startswith('<input contract="data_analyst.request@1">')
    assert "How did bookings do last week?" in message.text
    assert sent.output_schema == AnalysisNarrative.model_json_schema()

    row = await stored(test_db, org, execution.id)
    assert (row.agent_id, row.agent_version) == ("d10.data_analyst", 1)
    assert row.definition_hash == fingerprint(definition)
    assert row.input_hash == hashlib.sha256(REQUEST.model_dump_json().encode()).hexdigest()
    assert row.output == execution.output.model_dump(mode="json")
    assert row.cost_limit_nanos == definition.cost_limits.per_execution_nanos == 500_000_000
    assert row.brand_id == org.brand_id
    assert row.requested_by_type == "system"
    assert not row.over_limit
    async with tenant_session(system(org), test_db.app_maker) as session:
        usage = (
            await session.scalars(
                select(ModelUsage).where(ModelUsage.generation_id == execution.generation_id)
            )
        ).all()
        audit = await session.scalar(select(AuditEvent).where(AuditEvent.entity_id == execution.id))
        event = await session.scalar(
            select(OutboxEvent).where(OutboxEvent.entity_id == execution.id)
        )
    assert row.cost_nanos == sum(u.cost_nanos for u in usage) > 0
    assert audit is not None
    assert audit.action == "agent.execution"
    assert audit.data["status"] == "succeeded"
    assert event is not None
    assert event.event_type == "agent.execution_finished"


@pytest.mark.integration
async def test_the_definition_cost_limit_caps_the_model_call(test_db: DbHandles, org: Org) -> None:
    tight = analyst().model_copy(
        update={"cost_limits": CostLimits(per_execution_usd=Decimal("0.05"))}
    )
    primary = Recording(done(NARRATIVE))
    execution = await execute(test_db, org, primary, definition=tight)
    sent = primary.requests[0]
    opus = PRICES.price("anthropic", "claude-opus-5-5")
    assert opus is not None
    assert sent.max_tokens == opus.max_output(prompt_bound(sent), 50_000_000, 16_000) < 16_000
    async with tenant_session(system(org), test_db.app_maker) as session:
        audit = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == execution.generation_id)
        )
    assert audit is not None
    assert audit.data["max_cost_nanos"] == 50_000_000


@pytest.mark.integration
async def test_output_that_stays_invalid_is_escalated(test_db: DbHandles, org: Org) -> None:
    primary = Scripted(done('{"summary": "x"}'), done("not json"))
    execution = await execute(test_db, org, primary)
    assert (execution.status, execution.reason) == ("escalated", "invalid_output")
    assert execution.escalated_to == "human.analyst"
    assert execution.output is None
    row = await stored(test_db, org, execution.id)
    assert row.output is None
    assert row.cost_nanos > 0


@pytest.mark.integration
async def test_a_refusal_goes_to_the_policy_target_or_the_default(
    test_db: DbHandles, org: Org
) -> None:
    refusal = Completion("", "refusal", done().usage, "m", refusal_category="cyber")
    execution = await execute(test_db, org, Scripted(refusal))
    assert (execution.status, execution.reason) == ("escalated", "refused")
    assert execution.escalated_to == "human.analyst"

    flagged = analyst().model_copy(
        update={
            "escalation": analyst().escalation.model_copy(
                update={"on_policy_flag": "human.brand_manager"}
            )
        }
    )
    again = await execute(test_db, org, Scripted(refusal), definition=flagged)
    assert again.escalated_to == "human.brand_manager"


@pytest.mark.integration
async def test_a_cost_limit_too_small_escalates_without_calling(
    test_db: DbHandles, org: Org
) -> None:
    tiny = analyst().model_copy(
        update={"cost_limits": CostLimits(per_execution_usd=Decimal("0.000001"))}
    )
    primary = Scripted()
    execution = await execute(test_db, org, primary, definition=tiny)
    assert (execution.status, execution.reason) == ("escalated", "over_budget")
    assert execution.escalated_to == "human.analyst"
    assert primary.calls == []
    assert execution.cost_nanos == 0


@pytest.mark.integration
async def test_an_outage_fails_and_may_be_retried(test_db: DbHandles, org: Org) -> None:
    down = ProviderUnavailableError("overloaded")
    execution = await execute(test_db, org, Scripted(down), Scripted(down))
    assert (execution.status, execution.reason) == ("failed", "unavailable")
    assert execution.retryable
    assert execution.escalated_to is None


@pytest.mark.integration
async def test_a_rejected_request_fails_for_good(test_db: DbHandles, org: Org) -> None:
    execution = await execute(test_db, org, Scripted(ProviderRejectedError("too_large")))
    assert (execution.status, execution.reason) == ("failed", "rejected")
    assert not execution.retryable


@pytest.mark.integration
async def test_a_used_up_quota_blocks_without_calling(test_db: DbHandles, org: Org) -> None:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await quota.set_quota(session, org.ctx(), "day", 0, "USD", "models off")
    primary = Scripted()
    execution = await execute(test_db, org, primary)
    assert (execution.status, execution.reason) == ("blocked", "quota_exceeded")
    assert execution.generation_id is None
    assert primary.calls == []
    row = await stored(test_db, org, execution.id)
    assert (row.cost_nanos, row.generation_id) == (0, None)


# --- refusals before anything is recorded --------------------------------------------------


@pytest.mark.integration
async def test_input_must_match_the_contract(test_db: DbHandles, org: Org) -> None:
    primary = Scripted()
    with pytest.raises(InputContractError, match=r"calculations"):
        await execute(test_db, org, primary, payload={"question": "How did we do?"})
    wrong = PlanningRequest.model_validate(
        {
            "brand_name": "Example Travel",
            "objectives": [{"key": "bookings", "name": "Grow bookings", "weight": "100"}],
            "horizon_days": 30,
        }
    )
    with pytest.raises(InputContractError, match=r"takes data_analyst\.request@1"):
        await execute(test_db, org, primary, payload=wrong)
    # A dict that matches is accepted.
    primary = Scripted(done(NARRATIVE))
    ok = await execute(test_db, org, primary, payload=REQUEST.model_dump(mode="json"))
    assert ok.status == "succeeded"
    assert await count(test_db, org, AgentExecution) == 1


@pytest.mark.integration
async def test_only_runnable_definitions_run(test_db: DbHandles, org: Org) -> None:
    for status in ("retired", "draft"):
        definition = analyst().model_copy(update={"status": status})
        with pytest.raises(AgentNotRunnableError, match=status):
            await execute(test_db, org, Scripted(), definition=definition)
    draft = analyst().model_copy(update={"status": "draft"})
    execution = await execute(
        test_db, org, Scripted(done(NARRATIVE)), definition=draft, allow_draft=True
    )
    assert execution.status == "succeeded"
    deterministic = analyst().model_copy(update={"runtime_template": "deterministic"})
    with pytest.raises(AgentNotRunnableError, match="deterministic"):
        await execute(test_db, org, Scripted(), definition=deterministic)
    assert await count(test_db, org, AgentExecution) == 1


@pytest.mark.integration
async def test_members_limited_to_brands_run_only_their_brands(
    test_db: DbHandles, org: Org
) -> None:
    other_brand = frozenset({uuid7()})
    limited = org.ctx(role="marketer", brand_ids=other_brand)
    with pytest.raises(ProblemError) as missing:
        await execute(test_db, org, Scripted(), ctx=limited)
    assert missing.value.status == 404
    with pytest.raises(ProblemError) as org_wide:
        await execute(test_db, org, Scripted(), ctx=limited, brand_id=None)
    assert org_wide.value.status == 403
    allowed = org.ctx(role="marketer", brand_ids=frozenset({org.brand_id}))
    execution = await execute(test_db, org, Scripted(done(NARRATIVE)), ctx=allowed)
    assert execution.status == "succeeded"


# --- storage -------------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_task_must_exist_in_the_same_organization(test_db: DbHandles, org: Org) -> None:
    with pytest.raises(IntegrityError):
        await execute(test_db, org, Scripted(done(NARRATIVE)), task_id=uuid7())


@pytest.mark.integration
async def test_executions_are_isolated_and_append_only(
    test_db: DbHandles, client: AsyncClient, org: Org
) -> None:
    execution = await execute(test_db, org, Scripted(done(NARRATIVE)))
    other = await make_org(client)
    async with tenant_session(system(other), test_db.app_maker) as session:
        assert await session.get(AgentExecution, execution.id) is None
        assert await session.scalar(select(func.count()).select_from(AgentExecution)) == 0
    for statement in (
        "UPDATE agent_execution SET status = 'failed'",
        "DELETE FROM agent_execution",
    ):
        async with tenant_session(system(org), test_db.app_maker) as session:
            with pytest.raises(DBAPIError, match="permission denied"):
                await session.execute(text(statement))
    assert (await stored(test_db, org, execution.id)).status == "succeeded"


@pytest.mark.integration
async def test_every_runnable_definition_runs_on_the_fake_gateway(
    test_db: DbHandles, org: Org
) -> None:
    gateway = build_gateway(Settings(environment="ci", model_gateway="fake"))
    examples: dict[str, Any] = {
        "d10.data_analyst": REQUEST,
        # Its refs and currency follow patterns the schema example cannot make up.
        "d8.media_buyer": evaluation.eval_sets()["d8.media_buyer"].cases[0].input,
        "d4.note_editor": evaluation.eval_sets()["d4.note_editor"].cases[0].input,
    }
    ctx = system(org)
    for definition in registry().versions():
        if definition.runtime_template not in runtime.TEMPLATES:
            continue
        schema = CONTRACTS[definition.input_contract].model_json_schema()
        payload = examples.get(definition.id) or example(schema, schema)
        async with tenant_session(ctx, test_db.app_maker) as session:
            # Drafts run here as they do in evals: this checks the contract, not activation.
            execution = await runtime.run(
                session,
                ctx,
                gateway,
                definition,
                payload,
                brand_id=org.brand_id,
                allow_draft=definition.status == "draft",
                tools=catalogue(LocalHashingEmbedder()),
            )
        # The fake answer is schema-valid but meaningless, so deterministic checks may block
        # it (a task graph naming no real agent); either way a valid output came back.
        assert execution.output is not None, definition.ref
        assert execution.status == "succeeded" or execution.reason == "validation_failed"
