"""The ``VideoMaker`` workflow (backlog 4.2.7): makes one planned video in every size
(``mos.creative.video_maker``).

Started by the outbox relay from ``creative.video_project_make_requested``, once per run
of a project. The steps run on the agents pool (the media gateway lives there):

1. ``video_maker_stills`` makes the start pictures that show the person, the product or
   the logo in the scene, and ``video_maker_verify`` checks each;
2. ``video_maker_clips`` asks for every shot's clip (each is its own ``VideoGeneration``);
3. ``video_maker_clips_state`` is asked every ``check_seconds`` until every clip is made,
   for at most ``MAX_WAIT``;
4. for each size, ``video_maker_cut`` cuts it, ``video_maker_verify`` checks the MP4 and
   ``video_maker_cut_kept`` records it;
5. ``video_maker_finish`` ends the run, or ``video_maker_fail`` records why it stopped.

A run that only adds sizes starts at step 4.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.core.db import OrgContext, tenant_session
    from mos.core.errors import ProblemError
    from mos.core.malware import Scanner
    from mos.core.storage import ObjectStore
    from mos.creative import assets, video_maker
    from mos.creative.video_maker_models import VideoProject
    from mos.knowledge.documents import UploadLimits
    from mos.model_gateway.media import MediaGateway
    from mos.orchestration.queues import sibling

CHECK_EVERY: Final = timedelta(seconds=30)
MAX_WAIT: Final = timedelta(minutes=60)
_DB_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=5)


class VideoMakerRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    project_id: UUID
    run: int = Field(ge=1)
    check_seconds: int = Field(default=int(CHECK_EVERY.total_seconds()), ge=1, le=300)

    @property
    def workflow_id(self) -> str:
        return f"video-maker:{self.project_id}:{self.run}"


class StillsStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    to_verify: list[UUID] = Field(default_factory=list)


class ClipsStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    waiting: int
    failed: str | None = None


class CutStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    version_id: UUID | None = None
    cover_version_id: UUID | None = None


class VideoMakerReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    reason: str | None = None


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _problem(problem: ProblemError) -> ApplicationError:
    return ApplicationError(problem.title, problem.code, type=problem.code, non_retryable=True)


@dataclass
class VideoMakerActivities:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    media: MediaGateway | None
    scanner: Scanner | None
    limits: UploadLimits

    def _gateway(self) -> MediaGateway:
        if self.media is None:
            raise ApplicationError(
                "no media provider", type="no_video_provider", non_retryable=True
            )
        return self.media

    @activity.defn(name="video_maker_stills")
    async def stills(self, request: VideoMakerRequest) -> StillsStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                done = await video_maker.stills(
                    session, ctx, self._gateway(), self.store, request.project_id
                )
        except ProblemError as problem:
            raise _problem(problem) from None
        return StillsStep(status=done.status, to_verify=done.to_verify)

    @activity.defn(name="video_maker_verify")
    async def verify(self, request: VideoMakerRequest, version_id: UUID) -> None:
        if self.scanner is None:
            raise ApplicationError("no malware scanner", type="no_scanner", non_retryable=True)
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            row = await session.get(VideoProject, request.project_id)
            brand_id = row.brand_id if row else None
        if brand_id is not None:
            await assets.verify(
                self.maker, ctx, self.store, self.scanner, self.limits, brand_id, version_id
            )

    @activity.defn(name="video_maker_voice_overs")
    async def voice_overs(self, request: VideoMakerRequest) -> StillsStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                done = await video_maker.voice_overs(
                    session, ctx, self._gateway(), self.store, request.project_id
                )
        except ProblemError as problem:
            raise _problem(problem) from None
        return StillsStep(status=done.status, to_verify=done.to_verify)

    @activity.defn(name="video_maker_clips")
    async def clips(self, request: VideoMakerRequest) -> str:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await video_maker.clips(session, ctx, self._gateway(), request.project_id)
        except ProblemError as problem:
            raise _problem(problem) from None

    @activity.defn(name="video_maker_clips_state")
    async def clips_state(self, request: VideoMakerRequest) -> ClipsStep:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            found = await video_maker.clips_state(session, request.project_id)
        return ClipsStep(waiting=found.waiting, failed=found.failed)

    @activity.defn(name="video_maker_start_cutting")
    async def start_cutting(self, request: VideoMakerRequest) -> list[str]:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await video_maker.start_cutting(session, ctx, request.project_id)

    @activity.defn(name="video_maker_cut")
    async def cut(self, request: VideoMakerRequest, format_id: str) -> CutStep:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                made = await video_maker.cut(
                    session, ctx, self.store, request.project_id, format_id
                )
        except ProblemError as problem:
            raise _problem(problem) from None
        return CutStep(
            status=made.status, version_id=made.version_id, cover_version_id=made.cover_version_id
        )

    @activity.defn(name="video_maker_cut_kept")
    async def cut_kept(self, request: VideoMakerRequest, format_id: str, version_id: UUID) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await video_maker.cut_kept(
                session, ctx, request.project_id, format_id, version_id
            )

    @activity.defn(name="video_maker_finish")
    async def finish(self, request: VideoMakerRequest) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await video_maker.finish(session, ctx, request.project_id)

    @activity.defn(name="video_maker_fail")
    async def fail(self, request: VideoMakerRequest, kind: str, detail: str | None) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await video_maker.fail(session, ctx, request.project_id, kind, detail)


def _reason(err: ActivityError) -> tuple[str, str | None]:
    cause = err.cause
    if isinstance(cause, ApplicationError):
        kind = cause.details[0] if cause.details and isinstance(cause.details[0], str) else None
        return (kind or cause.type or "video_failed")[:40], cause.message[:300] or None
    return "video_failed", None


@workflow.defn(name="VideoMaker")
class VideoMakerWorkflow:
    @workflow.run
    async def run(self, request: VideoMakerRequest) -> VideoMakerReport:
        agents = sibling(workflow.info().task_queue, "agents")
        A = VideoMakerActivities  # noqa: N806

        async def fail(kind: str, detail: str | None) -> VideoMakerReport:
            status: str = await workflow.execute_activity_method(
                A.fail,
                args=[request, kind, detail],
                task_queue=agents,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_DB_RETRY,
            )
            return VideoMakerReport(status=status, reason=kind)

        try:

            async def checked(step: StillsStep) -> str:
                for version_id in step.to_verify:
                    await workflow.execute_activity_method(
                        A.verify,
                        args=[request, version_id],
                        task_queue=agents,
                        start_to_close_timeout=timedelta(minutes=5),
                        retry_policy=_DB_RETRY,
                    )
                return step.status

            async def voice_overs() -> str:
                voiced: StillsStep = await workflow.execute_activity_method(
                    A.voice_overs,
                    request,
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=10),
                    retry_policy=_DB_RETRY,
                )
                return await checked(voiced)

            # The voice-overs come first: they cost little and, when the voice service
            # does not answer, the run stops before any picture or clip is paid for. Runs
            # started before that replay their own order.
            voice_first = workflow.patched("video-maker-voice-first")
            status = await voice_overs() if voice_first else "making"
            if status == "making":
                step: StillsStep = await workflow.execute_activity_method(
                    A.stills,
                    request,
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=15),
                    retry_policy=_DB_RETRY,
                )
                status = await checked(step)
            # Runs started before voice-overs (ADR-037) replay without the step.
            if (
                not voice_first
                and status == "making"
                and workflow.patched("video-maker-voice-overs")
            ):
                status = await voice_overs()
            if status == "making":
                status = await workflow.execute_activity_method(
                    A.clips,
                    request,
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=_DB_RETRY,
                )
            if status == "making":
                waited = timedelta()
                every = timedelta(seconds=request.check_seconds)
                while True:
                    state: ClipsStep = await workflow.execute_activity_method(
                        A.clips_state,
                        request,
                        task_queue=agents,
                        start_to_close_timeout=timedelta(minutes=1),
                        retry_policy=_DB_RETRY,
                    )
                    if state.failed is not None:
                        return await fail("clip_failed", state.failed)
                    if state.waiting == 0:
                        break
                    if waited >= MAX_WAIT:
                        return await fail("timed_out", "the clips took too long")
                    await workflow.sleep(every)
                    waited += every
            elif status != "cutting":
                return VideoMakerReport(status=status)
            sizes: list[str] = await workflow.execute_activity_method(
                A.start_cutting,
                request,
                task_queue=agents,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_DB_RETRY,
            )
            for size in sizes:
                made: CutStep = await workflow.execute_activity_method(
                    A.cut,
                    args=[request, size],
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=25),
                    retry_policy=RetryPolicy(maximum_attempts=2),
                )
                if made.version_id is None:
                    continue
                await workflow.execute_activity_method(
                    A.verify,
                    args=[request, made.version_id],
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=_DB_RETRY,
                )
                if made.cover_version_id is not None and workflow.patched("video-maker-covers"):
                    await workflow.execute_activity_method(
                        A.verify,
                        args=[request, made.cover_version_id],
                        task_queue=agents,
                        start_to_close_timeout=timedelta(minutes=5),
                        retry_policy=_DB_RETRY,
                    )
                await workflow.execute_activity_method(
                    A.cut_kept,
                    args=[request, size, made.version_id],
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=_DB_RETRY,
                )
            done: str = await workflow.execute_activity_method(
                A.finish,
                request,
                task_queue=agents,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_DB_RETRY,
            )
            return VideoMakerReport(status=done)
        except ActivityError as err:
            kind, detail = _reason(err)
            return await fail(kind, detail)
