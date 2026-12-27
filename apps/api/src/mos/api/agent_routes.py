"""The AI workforce (backlog 2.3.6): the agent hierarchy, each agent's definition by version,
where it stands with its evals, and its executions and spend for a brand, down to one
execution's output, checks and model calls.

Definitions are platform code (ADR-020), the same for every organization; activity is the
brand's own executions. Read-only for members who can see the brand: agents are configured by
reviewed definition files, never from the product. The model transcripts of an execution are
redacted, but names and addresses are not detected yet (SECURITY_AND_GOVERNANCE.md), so only
members who can read the audit log see them.

The assistant's executions belong to one person's conversation: their output, the details of
their checks and their transcripts are not shown here (the conversation shows the person
what they may see); their status, steps, tools and cost are.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mos.agents import evaluation, reports
from mos.agents.catalog import TOOLS
from mos.agents.definition import AgentDefinition
from mos.agents.models import AgentExecution
from mos.agents.registry import fingerprint, registry
from mos.api.deps import BrandScope, Maker, brand_scope
from mos.core.db import tenant_session
from mos.core.errors import not_found
from mos.governance.catalog import DEPARTMENTS
from mos.model_gateway import transcripts
from mos.model_gateway.models import ModelTranscript, ModelUsage
from mos.workflow import service as workflow

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["workforce"])
BrandRead = Annotated[BrandScope, Depends(brand_scope("brand.read"))]
Days = Annotated[int, Query(ge=1, le=90, description="Activity over the last this many days.")]
CMO_PREFIX = "cmo."
TRANSCRIPT_PERMISSION: Final = "audit.read"
# Agents whose runs answer one person privately (mos.assistant).
PRIVATE_AGENTS: Final = frozenset({"d0.assistant"})


class ActivityOut(BaseModel):
    executions: int
    by_status: dict[str, int] = Field(description="Executions per status; none are left out.")
    cost_nanos: dict[str, int] = Field(description="Spend per currency, exact nanos.")
    last_run_at: datetime | None


class AgentSummaryOut(BaseModel):
    id: str
    department: str
    current_version: int | None = Field(description="The highest active version, if any.")
    latest_version: int
    status: Literal["draft", "active", "retired"] = Field(
        description="Of the current version, or of the latest when none is active."
    )
    role: str
    runtime_template: str
    activity: ActivityOut


class DepartmentOut(BaseModel):
    key: str
    code: str = Field(description="D1 to D12 (AGENT_ARCHITECTURE.md §2).")
    agents: list[AgentSummaryOut]


class WorkforceOut(BaseModel):
    days: int
    cmo: list[AgentSummaryOut] = Field(description="The AI CMO: planners above departments.")
    departments: list[DepartmentOut] = Field(
        description="Every department, with or without agents."
    )


class EscalationOut(BaseModel):
    on_invalid_output: str
    on_low_confidence: str | None
    on_policy_flag: str | None


class EvaluationOut(BaseModel):
    standing: evaluation.Standing
    score: float | None
    cases: int | None
    baseline: str | None
    baseline_score: float | None
    route: str | None
    run_on: date | None


class AgentVersionOut(BaseModel):
    version: int
    status: Literal["draft", "active", "retired"]
    role: str
    responsibilities: list[str]
    runtime_template: str
    task_type: str
    input_contract: str
    output_contract: str
    memory_scopes: list[str]
    tools_allowed: list[str]
    actions_prohibited: list[str]
    actions_requested: list[str] = Field(
        description="Action types a workflow may submit to the Action Gateway for this agent."
    )
    cost_limit_nanos: int = Field(description="Per execution, in cost_currency.")
    cost_currency: str
    escalation: EscalationOut
    performance_objectives: list[str]
    instructions: str
    fingerprint: str
    evaluation: EvaluationOut


class EvalSetOut(BaseModel):
    cases: int
    adversarial: int


class ExecutionOut(BaseModel):
    id: UUID
    agent_version: int
    status: str
    reason: str | None
    escalated_to: str | None
    cost_nanos: int
    cost_limit_nanos: int
    currency: str
    over_limit: bool
    latency_ms: int
    steps: int
    tool_calls: int
    task_id: UUID | None
    run_id: UUID | None = Field(description="The workflow run of the task, if any.")
    task_key: str | None
    requested_by_type: str
    requested_by_ref: str | None
    created_at: datetime


class AgentDetailOut(BaseModel):
    id: str
    department: str
    department_code: str
    current_version: int | None
    versions: list[AgentVersionOut] = Field(description="Newest first.")
    eval_set: EvalSetOut | None
    days: int
    activity: ActivityOut
    executions: list[ExecutionOut] = Field(description="Newest first.")


class TranscriptMessageOut(BaseModel):
    role: str
    text: str


class TranscriptOut(BaseModel):
    system: str
    messages: list[TranscriptMessageOut]
    answer: str | None = Field(description="None when the provider gave no answer.")
    tool_calls: list[dict[str, Any]] = Field(
        description="Tools the answer called, with redacted arguments."
    )
    structured: bool
    redactions: dict[str, int] = Field(description="Replacements by kind, e.g. email: 2.")
    redaction_version: int
    truncated: bool


class ModelCallOut(BaseModel):
    id: UUID
    generation_id: UUID
    attempt: int
    task_type: str
    provider: str
    model: str
    effort: str
    status: str
    error_kind: str | None
    stop_reason: str | None
    refusal_category: str | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_nanos: int
    currency: str
    latency_ms: int
    created_at: datetime
    transcript: TranscriptOut | None = Field(
        description="None when transcripts are withheld from the caller or were not stored."
    )


class ExecutionDetailOut(ExecutionOut):
    agent_id: str
    definition_hash: str
    runtime_template: str
    runtime_version: int
    input_contract: str
    output_contract: str
    input_hash: str
    output: dict[str, Any] | None = Field(
        description="Kept when the execution succeeded, and for the reviewer when its "
        "checks blocked it (reason validation_failed)."
    )
    validation: dict[str, Any] = Field(description="Output checks: {version, issues}.")
    checks: dict[str, Any] | None = Field(
        description="Hybrid agents' code checks: {version, findings, changes}."
    )
    tools: list[dict[str, Any]] = Field(
        description="Each tool call: tool, outcome, ms, and label: what the tool does in words"
        " (its catalogue description), or null for a name outside the catalogue."
    )
    trace_id: str | None
    model_calls: list[ModelCallOut] = Field(description="Every attempt, in order.")
    transcripts_visible: bool = Field(
        description=f"Whether the caller may read transcripts ({TRANSCRIPT_PERMISSION})."
    )


def _private_checks(validation: dict[str, Any]) -> dict[str, Any]:
    """Issue codes without their details (they may quote the reply)."""
    issues = [{k: v for k, v in i.items() if k != "detail"} for i in validation.get("issues", [])]
    return {**validation, "issues": issues}


def _code(department: str) -> str:
    return f"D{DEPARTMENTS.index(department) + 1}"


def _activity(found: reports.AgentActivity | None) -> ActivityOut:
    found = found or reports.AgentActivity()
    return ActivityOut(
        executions=found.executions,
        by_status=found.by_status,
        cost_nanos=found.cost_nanos,
        last_run_at=found.last_run_at,
    )


def _by_agent() -> dict[str, list[AgentDefinition]]:
    grouped: dict[str, list[AgentDefinition]] = {}
    for d in registry().versions():
        grouped.setdefault(d.id, []).append(d)
    return grouped


def _summary(versions: list[AgentDefinition], activity: ActivityOut) -> AgentSummaryOut:
    latest = max(versions, key=lambda d: d.version)
    current = registry().get(latest.id)
    shown = current or latest
    return AgentSummaryOut(
        id=latest.id,
        department=latest.department,
        current_version=current.version if current else None,
        latest_version=latest.version,
        status=shown.status,
        role=shown.role,
        runtime_template=shown.runtime_template,
        activity=activity,
    )


def _version(d: AgentDefinition, records: dict[str, evaluation.EvalRecord]) -> AgentVersionOut:
    standing, record = evaluation.standing(d, records)
    return AgentVersionOut(
        version=d.version,
        status=d.status,
        role=d.role,
        responsibilities=list(d.responsibilities),
        runtime_template=d.runtime_template,
        task_type=d.model_policy.task_type,
        input_contract=d.input_contract,
        output_contract=d.output_contract,
        memory_scopes=list(d.memory_scopes),
        tools_allowed=list(d.tools_allowed),
        actions_prohibited=list(d.actions_prohibited),
        actions_requested=list(d.actions_requested),
        cost_limit_nanos=d.cost_limits.per_execution_nanos,
        cost_currency="USD",
        escalation=EscalationOut(
            on_invalid_output=d.escalation.on_invalid_output,
            on_low_confidence=d.escalation.on_low_confidence,
            on_policy_flag=d.escalation.on_policy_flag,
        ),
        performance_objectives=list(d.performance_objectives),
        instructions=d.instructions,
        fingerprint=fingerprint(d),
        evaluation=EvaluationOut(
            standing=standing,
            score=record.score if record else None,
            cases=record.cases if record else None,
            baseline=record.baseline if record else None,
            baseline_score=record.baseline_score if record else None,
            route=record.route if record else None,
            run_on=record.run_on if record else None,
        ),
    )


def _execution(e: AgentExecution, runs: dict[UUID, tuple[UUID, str]]) -> ExecutionOut:
    run = runs.get(e.task_id) if e.task_id else None
    return ExecutionOut(
        id=e.id,
        agent_version=e.agent_version,
        status=e.status,
        reason=e.reason,
        escalated_to=e.escalated_to,
        cost_nanos=e.cost_nanos,
        cost_limit_nanos=e.cost_limit_nanos,
        currency=e.currency,
        over_limit=e.over_limit,
        latency_ms=e.latency_ms,
        steps=e.steps,
        tool_calls=len(e.tool_calls),
        task_id=e.task_id,
        run_id=run[0] if run else None,
        task_key=run[1] if run else None,
        requested_by_type=e.requested_by_type,
        requested_by_ref=e.requested_by_ref,
        created_at=e.created_at,
    )


# Catalogue names by the name the model calls them ("research_source_read").
_BY_PROVIDER_NAME: Final = {name.replace(".", "_"): name for name in TOOLS}


def _look_up(call: dict[str, Any]) -> dict[str, Any]:
    """A tool call with what the tool does in words, for people (bug t5-05): the first
    sentence of its catalogue description; a name the model made up has none."""
    name = str(call.get("tool", ""))
    known = name if name in TOOLS else _BY_PROVIDER_NAME.get(name)
    label = TOOLS[known].split(". ")[0].rstrip(".") if known is not None else None
    return {**call, "label": label}


@router.get("/agents", response_model=WorkforceOut)
async def workforce(scope: BrandRead, maker: Maker, days: Days = 30) -> WorkforceOut:
    since = datetime.now(UTC) - timedelta(days=days)
    async with tenant_session(scope.ctx, maker) as session:
        activity = await reports.by_agent(session, scope.brand_id, since)
    agents = [
        _summary(versions, _activity(activity.get(agent_id)))
        for agent_id, versions in sorted(_by_agent().items())
    ]
    return WorkforceOut(
        days=days,
        cmo=[a for a in agents if a.id.startswith(CMO_PREFIX)],
        departments=[
            DepartmentOut(
                key=key,
                code=_code(key),
                agents=[
                    a for a in agents if a.department == key and not a.id.startswith(CMO_PREFIX)
                ],
            )
            for key in DEPARTMENTS
        ],
    )


@router.get("/agents/{agent_id}", response_model=AgentDetailOut)
async def agent(
    agent_id: str,
    scope: BrandRead,
    maker: Maker,
    days: Days = 30,
    status: Literal["succeeded", "escalated", "failed", "blocked"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AgentDetailOut:
    versions = _by_agent().get(agent_id)
    if not versions:
        raise not_found("agent")
    since = datetime.now(UTC) - timedelta(days=days)
    async with tenant_session(scope.ctx, maker) as session:
        activity = await reports.by_agent(session, scope.brand_id, since, agent_id)
        executions = await reports.recent(session, scope.brand_id, agent_id, limit, status)
        runs = await workflow.runs_of_tasks(
            session, [e.task_id for e in executions if e.task_id is not None]
        )
    records = evaluation.results()
    found = evaluation.eval_sets().get(agent_id)
    current = registry().get(agent_id)
    department = versions[0].department
    return AgentDetailOut(
        id=agent_id,
        department=department,
        department_code=_code(department),
        current_version=current.version if current else None,
        versions=[_version(d, records) for d in sorted(versions, key=lambda d: -d.version)],
        eval_set=EvalSetOut(
            cases=len(found.cases),
            adversarial=sum("adversarial" in c.tags for c in found.cases),
        )
        if found
        else None,
        days=days,
        activity=_activity(activity.get(agent_id)),
        executions=[_execution(e, runs) for e in executions],
    )


def _transcript(t: ModelTranscript) -> TranscriptOut:
    return TranscriptOut(
        system=t.system,
        messages=[
            TranscriptMessageOut(role=str(m.get("role", "")), text=str(m.get("text", "")))
            for m in t.messages
        ],
        answer=t.answer,
        tool_calls=t.tool_calls or [],
        structured=t.structured,
        redactions=t.redactions,
        redaction_version=t.redaction_version,
        truncated=t.truncated,
    )


def _call(u: ModelUsage, t: ModelTranscript | None) -> ModelCallOut:
    return ModelCallOut(
        id=u.id,
        generation_id=u.generation_id,
        attempt=u.attempt,
        task_type=u.task_type,
        provider=u.provider,
        model=u.model,
        effort=u.effort,
        status=u.status,
        error_kind=u.error_kind,
        stop_reason=u.stop_reason,
        refusal_category=u.refusal_category,
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=u.cache_read_tokens,
        cache_write_tokens=u.cache_write_5m_tokens + u.cache_write_1h_tokens,
        cost_nanos=u.cost_nanos,
        currency=u.currency,
        latency_ms=u.latency_ms,
        created_at=u.created_at,
        transcript=_transcript(t) if t is not None else None,
    )


@router.get("/agents/{agent_id}/executions/{execution_id}", response_model=ExecutionDetailOut)
async def execution(
    agent_id: str, execution_id: UUID, scope: BrandRead, maker: Maker
) -> ExecutionDetailOut:
    private = agent_id in PRIVATE_AGENTS
    visible = TRANSCRIPT_PERMISSION in scope.ctx.permissions and not private
    async with tenant_session(scope.ctx, maker) as session:
        found = await reports.execution(session, scope.brand_id, execution_id)
        if found is None or found.agent_id != agent_id:
            raise not_found("agent execution")
        runs = await workflow.runs_of_tasks(session, [found.task_id] if found.task_id else [])
        made = await transcripts.calls(
            session, reports.generations(found), with_transcripts=visible
        )
    summary = _execution(found, runs)
    return ExecutionDetailOut(
        **summary.model_dump(),
        agent_id=found.agent_id,
        definition_hash=found.definition_hash,
        runtime_template=found.runtime_template,
        runtime_version=found.runtime_version,
        input_contract=found.input_contract,
        output_contract=found.output_contract,
        input_hash=found.input_hash,
        output=None if private else found.output,
        validation=_private_checks(found.validation) if private else found.validation,
        checks=found.checks,
        tools=[_look_up(call) for call in found.tool_calls],
        trace_id=found.trace_id,
        model_calls=[_call(u, t) for u, t in made],
        transcripts_visible=visible,
    )
