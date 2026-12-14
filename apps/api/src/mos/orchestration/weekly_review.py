"""The weekly review (backlog 2.3.7): the first workflow where agents work together.

1. ``prepare`` opens a ``workflow_instance`` and adds two tasks for one brand and one period:
   - the data analyst explains the period's KPIs, from calculations that measurement makes now
     (the request's KPIs, else those the brand's objectives target, else ``DEFAULT_KPIS``; in
     one data realm, so demo numbers never mix with live ones);
   - the CMO planner proposes next week's task graph from the brand's weighted objectives
     (skipped, with a note, when the brand has no weights yet).
2. Both run as ``AgentTask`` workflows.
3. ``add_review`` gives the analyst's narrative to the Brand Guardian, with the brand's
   confirmed guidelines, approved claims valid today and prohibited terms.
4. ``apply_review`` acts on the verdict as the reviewing agent, never the agent whose work it
   is: pass approves the narrative, revise asks for a revision, reject rejects it. The
   guardian's own review stays in ``qa_review`` for a person to agree or disagree.
5. ``finish`` leaves the workflow in ``qa_review``: people read the plan and the narrative.

Each step is idempotent, because Temporal may run an activity again after it committed: the
instance is found by its Temporal run, and tasks by their keys.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Final
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.contracts import (
    AnalysisNarrative,
    AnalysisRequest,
    BrandReview,
    BrandReviewRequest,
    CalculationSummary,
    ObjectiveSummary,
    PlanningRequest,
)
from mos.agents.models import AgentExecution
from mos.brand import service as brand_service
from mos.brand.models import ApprovedClaim
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.measurement import service as measurement
from mos.objectives import service as objectives
from mos.objectives.models import BusinessObjective
from mos.orchestration.agent_tasks import add_agent_task
from mos.orchestration.types import ReviewPlan, ReviewRequest
from mos.tenancy.models import Brand
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance

DEFINITION_KEY: Final = "weekly_review"
DEFINITION_VERSION: Final = 1
DEFAULT_KPIS: Final = ("impressions", "er_impressions", "engaged_sessions")
ANALYSE: Final = "analyse-performance"
PLAN: Final = "plan-next-week"
REVIEW: Final = "brand-review"
NO_WEIGHTS: Final = "planner: the brand has no objective weights yet"
# Parts of the prohibited terminology section with more words than this are rules, not terms.
MAX_TERM_WORDS: Final = 4


@dataclass(frozen=True)
class _Work:
    task: Task
    execution: AgentExecution


async def prepare(
    session: AsyncSession, ctx: OrgContext, request: ReviewRequest, run_ref: str
) -> ReviewPlan:
    """``run_ref`` names the Temporal run; preparing the same run again returns its plan."""
    existing = await session.scalar(
        select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
    )
    if existing is not None:
        tasks = await _tasks(session, existing.id)
        planner = tasks.get(PLAN)
        return ReviewPlan(
            instance_id=existing.id,
            analyst_task_id=tasks[ANALYSE].id,
            planner_task_id=planner.id if planner else None,
            skipped=[] if planner else [NO_WEIGHTS],
        )
    brand = await session.get(Brand, request.brand_id)
    if brand is None:
        raise not_found("brand")
    instance = await workflow.create_instance(
        session,
        ctx,
        brand_id=brand.id,
        definition_key=DEFINITION_KEY,
        definition_version=DEFINITION_VERSION,
        trigger_type=request.trigger_type,
        trigger_ref=f"{request.realm}:{request.period_start}..{request.period_end}",
    )
    instance.temporal_workflow_id = run_ref
    for state in ("planned", "assigned", "in_progress"):
        await workflow.transition(session, ctx, instance, state)

    analysis = AnalysisRequest(
        question=(
            f"How did the brand perform from {request.period_start} to {request.period_end}, "
            "and what stands out?"
        ),
        calculations=[
            await _calculation(session, ctx, request, key)
            for key in request.kpi_keys or await _objective_kpis(session, brand.id) or DEFAULT_KPIS
        ],
    )
    analyst = await _assigned(session, ctx, instance, ANALYSE, "d10.data_analyst", analysis)

    weights = await objectives.current_weights(session, brand.id)
    if not weights.items:
        return ReviewPlan(instance_id=instance.id, analyst_task_id=analyst.id, skipped=[NO_WEIGHTS])
    planning = PlanningRequest(
        brand_name=brand.name,
        objectives=[
            ObjectiveSummary(
                key=str(item["objective_id"]),
                name=item["objective_name"],
                weight=str(item["display_percent"]),
            )
            for item in weights.items
        ],
        horizon_days=7,
    )
    planner = await _assigned(session, ctx, instance, PLAN, "cmo.planner", planning)
    return ReviewPlan(
        instance_id=instance.id, analyst_task_id=analyst.id, planner_task_id=planner.id
    )


async def add_review(
    session: AsyncSession, ctx: OrgContext, instance_id: UUID, today: date
) -> UUID | None:
    """The Brand Guardian's task for the analyst's narrative, or None when there is no
    narrative to review."""
    tasks = await _tasks(session, instance_id)
    if REVIEW in tasks:
        return tasks[REVIEW].id
    work = await _work(session, tasks.get(ANALYSE))
    if work is None or work.task.state != "qa_review":
        return None
    narrative = AnalysisNarrative.model_validate(work.execution.output)
    content = "\n".join(
        [
            narrative.summary,
            *(f"- {f.statement}" for f in narrative.findings),
            *(f"Caveat: {c}" for c in narrative.caveats),
        ]
    )
    guidelines, banned = await brand_rules(session, work.task.brand_id)
    review = BrandReviewRequest(
        content=content,
        channel="internal report",
        guidelines=guidelines,
        approved_claims=await claims_valid_on(session, work.task.brand_id, today),
        banned_terms=banned,
    )
    instance = await session.get(WorkflowInstance, instance_id)
    assert instance is not None  # noqa: S101 (its tasks were found)
    task = await _assigned(
        session, ctx, instance, REVIEW, "d5.brand_guardian", review, depends_on=(work.task.id,)
    )
    return task.id


async def apply_review(session: AsyncSession, instance_id: UUID) -> str | None:
    """Acts on the guardian's verdict for the analyst's narrative. Returns the verdict, or
    None when there is none to apply."""
    tasks = await _tasks(session, instance_id)
    reviewed = await _work(session, tasks.get(ANALYSE))
    review = await _work(session, tasks.get(REVIEW))
    if reviewed is None or review is None:
        return None
    if reviewed.execution.agent_id == review.execution.agent_id:
        raise ValueError("an agent cannot review its own work")
    verdict = BrandReview.model_validate(review.execution.output)
    if reviewed.task.state != "qa_review":
        return verdict.verdict
    # The reviewing agent acts, so the state history shows who decided.
    reviewer = OrgContext(
        org_id=reviewed.task.organization_id, actor_type="agent", actor_id=review.execution.id
    )
    problems = "; ".join(f"{i.severity}: {i.rule}" for i in verdict.issues)
    match verdict.verdict:
        case "pass":
            await workflow.transition(session, reviewer, reviewed.task, "approved")
        case "revise":
            why = workflow.Evidence(reason=f"Brand review: {problems}"[:500])
            await workflow.transition(session, reviewer, reviewed.task, "revision_required", why)
        case "reject":
            why = workflow.Evidence(reason=f"Brand review rejected it: {problems}"[:500])
            await workflow.transition(session, reviewer, reviewed.task, "rejected", why)
    return verdict.verdict


async def finish(session: AsyncSession, ctx: OrgContext, instance_id: UUID) -> str:
    """The agents are done: people review the plan and the narrative."""
    instance = await session.get(WorkflowInstance, instance_id, with_for_update=True)
    if instance is None:
        raise not_found("workflow")
    if instance.state == "in_progress":
        await workflow.transition(session, ctx, instance, "qa_review")
    return instance.state


# --- inputs --------------------------------------------------------------------------------


async def _calculation(
    session: AsyncSession, ctx: OrgContext, request: ReviewRequest, kpi_key: str
) -> CalculationSummary:
    calc, value = await measurement.calculate_kpi(
        session,
        ctx,
        request.brand_id,
        kpi_key=kpi_key,
        period_start=request.period_start,
        period_end=request.period_end,
        realm=request.realm,
    )
    return CalculationSummary(
        calculation_id=calc.id,
        kpi_key=calc.kpi_key,
        value=value.value,
        classification=value.classification,
        unit=value.unit,
        period_start=calc.period_start,
        period_end=calc.period_end,
        unavailable_reason=value.reason,
    )


async def _objective_kpis(session: AsyncSession, brand_id: UUID) -> list[str]:
    ids = list(
        await session.scalars(
            select(BusinessObjective.id).where(
                BusinessObjective.brand_id == brand_id, BusinessObjective.status == "active"
            )
        )
    )
    targets = await objectives.targets_for(session, ids)
    return sorted({t.kpi_key for found in targets.values() for t in found})


def _section_text(content: dict[str, Any]) -> str:
    text = content.get("text")
    return text if isinstance(text, str) and len(content) == 1 else json.dumps(content)


async def brand_rules(session: AsyncSession, brand_id: UUID) -> tuple[list[str], list[str]]:
    """Confirmed sections as ``section: text``, and the terms of the prohibited
    terminology section (the Brand Guardian's input; the monthly plan uses it too)."""
    confirmed, _ = await brand_service.guidelines_overview(session, brand_id)
    guidelines = [f"{s.section}: {_section_text(s.content)}" for s in confirmed][:100]
    banned = [
        term
        for section in confirmed
        if section.section == "prohibited_terminology"
        for term in prohibited_terms(_section_text(section.content))
    ]
    return guidelines, banned[:200]


def prohibited_terms(text: str) -> list[str]:
    """Lines or comma-separated parts, without bullets or quotes; longer parts are rules
    (left to the guidelines), not terms."""
    terms = []
    for part in re.split(r"[\n,;]+", text):
        term = part.strip().lstrip("-*\u2022").strip().strip("\"'\u201c\u201d")
        if term and len(term.split()) <= MAX_TERM_WORDS:
            terms.append(term)
    return terms


async def claims_valid_on(session: AsyncSession, brand_id: UUID, today: date) -> list[str]:
    rows = await session.scalars(
        select(ApprovedClaim.claim_text)
        .where(
            ApprovedClaim.brand_id == brand_id,
            ApprovedClaim.status == "approved",
            or_(ApprovedClaim.valid_from.is_(None), ApprovedClaim.valid_from <= today),
            or_(ApprovedClaim.valid_to.is_(None), ApprovedClaim.valid_to >= today),
        )
        .order_by(ApprovedClaim.created_at, ApprovedClaim.id)
        .limit(200)
    )
    return list(rows)


# --- tasks ---------------------------------------------------------------------------------


async def _assigned(
    session: AsyncSession,
    ctx: OrgContext,
    instance: WorkflowInstance,
    key: str,
    agent_key: str,
    payload: BaseModel,
    *,
    depends_on: tuple[UUID, ...] = (),
) -> Task:
    task = await add_agent_task(
        session, ctx, instance, key=key, agent_key=agent_key, payload=payload, depends_on=depends_on
    )
    for state in ("planned", "assigned"):
        await workflow.transition(session, ctx, task, state)
    return task


async def _tasks(session: AsyncSession, instance_id: UUID) -> dict[str, Task]:
    rows = await session.scalars(select(Task).where(Task.workflow_instance_id == instance_id))
    return {t.key: t for t in rows}


async def _work(session: AsyncSession, task: Task | None) -> _Work | None:
    """The task and its latest output, if an agent produced one."""
    if task is None:
        return None
    execution = await session.scalar(
        select(AgentExecution)
        .where(AgentExecution.task_id == task.id, AgentExecution.status == "succeeded")
        .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
        .limit(1)
    )
    return _Work(task, execution) if execution is not None else None
