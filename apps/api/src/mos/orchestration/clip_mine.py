"""The ``ClipMine`` workflow (owner 2026-12-28): one long video becomes short clips
(``mos.creative.clip_mine``).

Started by the outbox relay from ``creative.clip_source_uploaded``, once per run of a
source. Each step does nothing unless the source is in its state, so a run picks up where
the source stands (a retry after a failure, or a clip a person changed):

1. ``clip_mine_check`` reads the file to disk, checks it and scans it;
2. ``clip_mine_listen`` starts hearing the words; ``clip_mine_heard`` is asked every
   ``check_seconds`` until they are kept, for at most ``MAX_WAIT``;
3. with an active ``d4.clip_finder``, ``clip_mine_prepare`` adds the finder's task, the
   agent runs as an ``AgentTask`` child, and ``clip_mine_record`` keeps its picks that hold
   to the rules (else the rules picker's); without it ``clip_mine_record`` picks by rules;
4. for each clip, ``clip_mine_cut`` cuts it, ``clip_mine_verify`` checks the MP4 and
   ``clip_mine_kept`` records it;
5. ``clip_mine_finish`` pays and ends the run, or ``clip_mine_fail`` says why it stopped.

The steps run on the agents pool (the media gateway and the listener live there).
"""

import contextlib
from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, ChildWorkflowError

with workflow.unsafe.imports_passed_through():
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.agents.contracts import ClipFinderPicks
    from mos.agents.models import AgentExecution
    from mos.agents.runtime import InputContractError
    from mos.core.db import OrgContext, tenant_session
    from mos.core.errors import ProblemError
    from mos.core.malware import Scanner
    from mos.core.storage import ObjectStore
    from mos.creative import assets, clip_mine
    from mos.creative.clip_mine_models import MinedClip
    from mos.knowledge.documents import UploadLimits
    from mos.model_gateway.transcription import Transcriber
    from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError
    from mos.orchestration import agent_tasks
    from mos.orchestration.queues import sibling
    from mos.orchestration.types import AgentTaskReport, AgentTaskRequest
    from mos.workflow import service as workflow_service
    from mos.workflow.models import Task, WorkflowInstance

CHECK_EVERY: Final = timedelta(seconds=20)
# Transcribe hears a long video in a fraction of its length; three hours of video is the
# most a source may last.
MAX_WAIT: Final = timedelta(hours=3)
DEFINITION_KEY: Final = "clip_mine"
TASK_KEY: Final = "find"
_DB_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=5)
_PROVIDER_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=10), backoff_coefficient=2, maximum_attempts=6
)


class ClipMineRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    source_id: UUID
    run: int = Field(ge=1)
    check_seconds: int = Field(default=int(CHECK_EVERY.total_seconds()), ge=1, le=300)

    @property
    def workflow_id(self) -> str:
        return f"clip-mine:{self.source_id}:{self.run}"


class ClipCutStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    version_id: UUID | None = None


class ClipMineReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    reason: str | None = None


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _problem(problem: ProblemError) -> ApplicationError:
    return ApplicationError(problem.title, problem.code, type=problem.code, non_retryable=True)


@dataclass
class ClipMineActivities:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    scanner: Scanner | None
    listener: Transcriber | None
    bucket: str
    limits: UploadLimits

    @activity.defn(name="clip_mine_check")
    async def check(self, request: ClipMineRequest) -> str:
        if self.scanner is None:
            raise ApplicationError("no malware scanner", type="no_scanner", non_retryable=True)
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await clip_mine.check(
                    session, ctx, self.store, self.scanner, request.source_id
                )
        except ProblemError as problem:
            raise _problem(problem) from None

    @activity.defn(name="clip_mine_listen")
    async def listen(self, request: ClipMineRequest) -> str:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await clip_mine.listen(
                    session, ctx, self.listener, self.bucket, request.source_id
                )
        except ProviderRejectedError as exc:
            raise ApplicationError(str(exc), "listen_failed", type="listen_failed",
                                   non_retryable=True) from None  # fmt: skip
        except ProviderUnavailableError as exc:
            raise ApplicationError(str(exc), type="listener_unavailable") from None

    @activity.defn(name="clip_mine_heard")
    async def heard(self, request: ClipMineRequest) -> str:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await clip_mine.heard(session, ctx, self.listener, request.source_id)
        except ProviderRejectedError as exc:
            raise ApplicationError(str(exc), "listen_failed", type="listen_failed",
                                   non_retryable=True) from None  # fmt: skip
        except ProviderUnavailableError as exc:
            raise ApplicationError(str(exc), type="listener_unavailable") from None

    @activity.defn(name="clip_mine_prepare")
    async def prepare(self, request: ClipMineRequest, run_ref: str) -> UUID | None:
        """The finder's task (found again on a retry), or None to pick by the rules."""
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            row = await clip_mine.locked(session, request.source_id)
            if row.status != "finding" or not clip_mine.finder_active():
                return None
            existing = await session.scalar(
                select(WorkflowInstance).where(WorkflowInstance.temporal_workflow_id == run_ref)
            )
            if existing is not None:
                task = await session.scalar(
                    select(Task).where(
                        Task.workflow_instance_id == existing.id, Task.key == TASK_KEY
                    )
                )
                return task.id if task is not None else None
            instance = await workflow_service.create_instance(
                session,
                ctx,
                brand_id=row.brand_id,
                definition_key=DEFINITION_KEY,
                definition_version=1,
                trigger_type="event",
                trigger_ref=f"clip_source:{row.id}",
            )
            instance.temporal_workflow_id = run_ref
            for state in ("planned", "assigned", "in_progress"):
                await workflow_service.transition(session, ctx, instance, state)
            try:
                definition = agent_tasks.definition_for(clip_mine.FINDER)
                payload = await clip_mine.finder_input(session, row)
                task = await agent_tasks.add_agent_task(
                    session, ctx, instance, key=TASK_KEY, agent_key=definition.ref,
                    payload=payload,
                )  # fmt: skip
            except (ValueError, InputContractError, ProblemError):
                await workflow_service.transition(
                    session, ctx, instance, "cancelled",
                    workflow_service.Evidence(reason="the finder could not take this video"),
                )  # fmt: skip
                return None
            for state in ("planned", "assigned"):
                await workflow_service.transition(session, ctx, task, state)
            return task.id

    @activity.defn(name="clip_mine_record")
    async def record(self, request: ClipMineRequest, task_id: UUID | None, run_ref: str) -> str:
        """Keeps the finder's picks (or the rules' when it gave none that hold)."""
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            picks: ClipFinderPicks | None = None
            execution_id: UUID | None = None
            if task_id is not None:
                execution = await session.scalar(
                    select(AgentExecution)
                    .where(AgentExecution.task_id == task_id, AgentExecution.status == "succeeded")
                    .order_by(AgentExecution.created_at.desc(), AgentExecution.id.desc())
                    .limit(1)
                )
                if execution is not None:
                    picks = ClipFinderPicks.model_validate(execution.output)
                    execution_id = execution.id
                instance = await session.scalar(
                    select(WorkflowInstance)
                    .where(WorkflowInstance.temporal_workflow_id == run_ref)
                    .with_for_update()
                )
                if instance is not None and instance.state == "in_progress":
                    await workflow_service.transition(session, ctx, instance, "qa_review")
            return await clip_mine.record_moments(
                session, ctx, request.source_id, picks, execution_id
            )

    @activity.defn(name="clip_mine_to_cut")
    async def to_cut(self, request: ClipMineRequest) -> list[UUID]:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            row = await clip_mine.locked(session, request.source_id)
            if row.status != "cutting":
                return []
            return await clip_mine.to_cut(session, request.source_id)

    @activity.defn(name="clip_mine_cut")
    async def cut(self, request: ClipMineRequest, clip_id: UUID) -> ClipCutStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                made = await clip_mine.cut_clip(session, ctx, self.store, clip_id)
        except ProblemError as problem:
            raise _problem(problem) from None
        return ClipCutStep(status=made.status, version_id=made.version_id)

    @activity.defn(name="clip_mine_verify")
    async def verify(self, request: ClipMineRequest, clip_id: UUID, version_id: UUID) -> None:
        if self.scanner is None:
            raise ApplicationError("no malware scanner", type="no_scanner", non_retryable=True)
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            clip = await session.get(MinedClip, clip_id)
            brand_id = clip.brand_id if clip else None
        if brand_id is not None:
            await assets.verify(
                self.maker, ctx, self.store, self.scanner, self.limits, brand_id, version_id
            )

    @activity.defn(name="clip_mine_kept")
    async def kept(self, request: ClipMineRequest, clip_id: UUID, version_id: UUID) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await clip_mine.clip_kept(session, ctx, clip_id, version_id)

    @activity.defn(name="clip_mine_finish")
    async def finish(self, request: ClipMineRequest) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await clip_mine.finish(session, ctx, request.source_id)

    @activity.defn(name="clip_mine_fail")
    async def fail(self, request: ClipMineRequest, kind: str, detail: str | None) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await clip_mine.fail(session, ctx, request.source_id, kind, detail)


def _reason(err: ActivityError | ChildWorkflowError) -> tuple[str, str | None]:
    cause = err.cause
    if isinstance(cause, ApplicationError):
        kind = cause.details[0] if cause.details and isinstance(cause.details[0], str) else None
        return (kind or cause.type or "clip_mine_failed")[:40], cause.message[:300] or None
    return "clip_mine_failed", None


@workflow.defn(name="ClipMine")
class ClipMineWorkflow:
    @workflow.run
    async def run(self, request: ClipMineRequest) -> ClipMineReport:
        agents = sibling(workflow.info().task_queue, "agents")
        A = ClipMineActivities  # noqa: N806
        quick = timedelta(minutes=1)

        async def fail(kind: str, detail: str | None) -> ClipMineReport:
            status: str = await workflow.execute_activity_method(
                A.fail, args=[request, kind, detail], task_queue=agents,
                start_to_close_timeout=quick, retry_policy=_DB_RETRY,
            )  # fmt: skip
            return ClipMineReport(status=status, reason=kind)

        try:
            status: str = await workflow.execute_activity_method(
                A.check, request, task_queue=agents,
                start_to_close_timeout=timedelta(minutes=30), retry_policy=_DB_RETRY,
            )  # fmt: skip
            if status == "listening":
                status = await workflow.execute_activity_method(
                    A.listen, request, task_queue=agents,
                    start_to_close_timeout=quick, retry_policy=_PROVIDER_RETRY,
                )  # fmt: skip
                waited = timedelta()
                every = timedelta(seconds=request.check_seconds)
                while status == "listening":
                    if waited >= MAX_WAIT:
                        return await fail("timed_out", "hearing the words took too long")
                    await workflow.sleep(every)
                    waited += every
                    status = await workflow.execute_activity_method(
                        A.heard, request, task_queue=agents,
                        start_to_close_timeout=timedelta(minutes=2), retry_policy=_PROVIDER_RETRY,
                    )  # fmt: skip
            if status == "finding":
                run_ref = workflow.info().workflow_id
                task_id: UUID | None = await workflow.execute_activity_method(
                    A.prepare, args=[request, run_ref], task_queue=agents,
                    start_to_close_timeout=quick, retry_policy=_DB_RETRY,
                )  # fmt: skip
                if task_id is not None:
                    child = AgentTaskRequest(org_id=request.org_id, task_id=task_id)
                    # No picks from the finder: the rules pick.
                    with contextlib.suppress(ChildWorkflowError):
                        await workflow.execute_child_workflow(
                            "AgentTask", child, id=child.workflow_id, result_type=AgentTaskReport
                        )
                status = await workflow.execute_activity_method(
                    A.record, args=[request, task_id, run_ref], task_queue=agents,
                    start_to_close_timeout=quick, retry_policy=_DB_RETRY,
                )  # fmt: skip
            if status != "cutting":
                return ClipMineReport(status=status)
            todo: list[UUID] = await workflow.execute_activity_method(
                A.to_cut, request, task_queue=agents,
                start_to_close_timeout=quick, retry_policy=_DB_RETRY,
            )  # fmt: skip
            for clip_id in todo:
                made: ClipCutStep = await workflow.execute_activity_method(
                    A.cut, args=[request, clip_id], task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=20),
                    retry_policy=RetryPolicy(maximum_attempts=2),
                )  # fmt: skip
                if made.version_id is None:
                    continue
                await workflow.execute_activity_method(
                    A.verify, args=[request, clip_id, made.version_id], task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=5), retry_policy=_DB_RETRY,
                )  # fmt: skip
                await workflow.execute_activity_method(
                    A.kept, args=[request, clip_id, made.version_id], task_queue=agents,
                    start_to_close_timeout=quick, retry_policy=_DB_RETRY,
                )  # fmt: skip
            done: str = await workflow.execute_activity_method(
                A.finish, request, task_queue=agents,
                start_to_close_timeout=quick, retry_policy=_DB_RETRY,
            )  # fmt: skip
            return ClipMineReport(status=done)
        except ActivityError as err:
            kind, detail = _reason(err)
            return await fail(kind, detail)
