"""The ``VideoGeneration`` workflow (OD-16): makes one requested video (``mos.creative.videos``).

Started by the outbox relay from ``creative.video_requested``, once per job. The provider
calls run on the agents pool (the media gateway lives there); the workflow only waits:

1. ``video_start`` starts the provider's job (or records why it could not start);
2. ``video_state`` is asked every ``CHECK_EVERY`` until the job ends, for at most
   ``MAX_WAIT`` (Luma Ray2 makes a clip in minutes);
3. ``video_finish`` keeps the made video as a version and bills it, then ``video_verify``
   runs the asset checks; or ``video_fail`` records why it ended;
4. ``video_discard`` deletes the provider's copy.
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
    from mos.creative import assets, videos
    from mos.creative.video_models import VideoJob
    from mos.knowledge.documents import UploadLimits
    from mos.model_gateway.media import MediaGateway, MediaRoute
    from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError
    from mos.orchestration.queues import sibling

CHECK_EVERY: Final = timedelta(seconds=20)
MAX_WAIT: Final = timedelta(minutes=30)
_DB_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=5)
# Recording the failure (and its credit refund) is retried until it gets through (t5-01).
_CLOSE_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=5),
    maximum_attempts=0,
)
# While the provider cannot answer: retried with backoff, then the job fails.
_PROVIDER_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=10),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=2),
    maximum_attempts=6,
    non_retryable_error_types=["rejected"],
)


class VideoRunRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    job_id: UUID
    # Seconds between checks of the provider's job (tests shorten it).
    check_seconds: int = Field(default=int(CHECK_EVERY.total_seconds()), ge=1, le=300)

    @property
    def workflow_id(self) -> str:
        return f"video-generation:{self.job_id}"


class VideoStartStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    provider: str | None = None
    model: str | None = None
    provider_job: str | None = None


class VideoStateStep(BaseModel):
    model_config = ConfigDict(frozen=True)
    state: str
    error_kind: str | None = None
    detail: str | None = None


class VideoReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: str
    asset_version_id: UUID | None = None
    reason: str | None = None


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


def _provider_error(exc: ProviderUnavailableError | ProviderRejectedError) -> ApplicationError:
    rejected = isinstance(exc, ProviderRejectedError)
    return ApplicationError(
        exc.detail or exc.kind,
        exc.kind,
        type="rejected" if rejected else "unavailable",
        non_retryable=rejected,
    )


@dataclass
class VideoActivities:
    """Video steps on the agents pool: each database step its own transaction."""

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

    @activity.defn(name="video_start")
    async def start(self, request: VideoRunRequest) -> VideoStartStep:
        ctx = _system(request.org_id)
        media = self._gateway()
        try:
            async with tenant_session(ctx, self.maker) as session:
                done = await videos.start(session, ctx, media, self.store, request.job_id)
        except ProblemError as problem:
            raise ApplicationError(problem.title, type=problem.code, non_retryable=True) from None
        return VideoStartStep(
            status=done.status,
            provider=done.provider,
            model=done.model,
            provider_job=done.provider_job,
        )

    @activity.defn(name="video_state")
    async def state(self, step: VideoStartStep) -> VideoStateStep:
        try:
            found = await videos.state(
                self._gateway(),
                videos.Started(step.status, step.provider, step.model, step.provider_job),
            )
        except (ProviderUnavailableError, ProviderRejectedError) as exc:
            raise _provider_error(exc) from None
        return VideoStateStep(state=found.state, error_kind=found.error_kind, detail=found.detail)

    @activity.defn(name="video_finish")
    async def finish(self, request: VideoRunRequest) -> UUID:
        ctx = _system(request.org_id)
        try:
            async with tenant_session(ctx, self.maker) as session:
                return await videos.finish(
                    session, ctx, self._gateway(), self.store, request.job_id
                )
        except (ProviderUnavailableError, ProviderRejectedError) as exc:
            raise _provider_error(exc) from None
        except ProblemError as problem:
            raise ApplicationError(problem.title, type=problem.code, non_retryable=True) from None

    @activity.defn(name="video_verify")
    async def verify(self, request: VideoRunRequest, version_id: UUID) -> None:
        if self.scanner is None:
            raise ApplicationError("no malware scanner", type="no_scanner", non_retryable=True)
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            job = await session.get(VideoJob, request.job_id)
            brand_id = job.brand_id if job else None
        if brand_id is not None:
            await assets.verify(
                self.maker, ctx, self.store, self.scanner, self.limits, brand_id, version_id
            )

    @activity.defn(name="video_fail")
    async def fail(self, request: VideoRunRequest, kind: str, detail: str | None) -> str:
        ctx = _system(request.org_id)
        async with tenant_session(ctx, self.maker) as session:
            return await videos.fail(session, ctx, self.media, request.job_id, kind, detail)

    @activity.defn(name="video_discard")
    async def discard(self, step: VideoStartStep) -> None:
        if not (step.provider and step.model and step.provider_job):
            return
        try:
            await self._gateway().discard_video(
                MediaRoute(step.provider, step.model), step.provider_job
            )
        except (ProviderUnavailableError, ProviderRejectedError) as exc:
            raise _provider_error(exc) from None


def _reason(err: ActivityError) -> tuple[str, str | None]:
    cause = err.cause
    if isinstance(cause, ApplicationError):
        kind = cause.details[0] if cause.details and isinstance(cause.details[0], str) else None
        return (kind or cause.type or "video_failed")[:40], cause.message[:300] or None
    return "video_failed", None


@workflow.defn(name="VideoGeneration")
class VideoGenerationWorkflow:
    async def _fail(
        self, request: VideoRunRequest, agents: str, reason: tuple[str, str | None]
    ) -> str:
        status: str = await workflow.execute_activity_method(
            VideoActivities.fail,
            args=[request, reason[0], reason[1]],
            task_queue=agents,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_CLOSE_RETRY,
        )
        return status

    @workflow.run
    async def run(self, request: VideoRunRequest) -> VideoReport:
        agents = sibling(workflow.info().task_queue, "agents")
        try:
            step: VideoStartStep = await workflow.execute_activity_method(
                VideoActivities.start,
                request,
                task_queue=agents,
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=_DB_RETRY,
            )
        except ActivityError as err:
            # The start never got through (t5-01): the job fails with the reason and its
            # credit back, instead of staying "in progress" for good.
            failed = _reason(err)
            status = await self._fail(request, agents, failed)
            return VideoReport(status=status, reason=failed[0])
        if step.status != "running":
            return VideoReport(status=step.status)
        waited = timedelta()
        outcome: VideoStateStep | None = None
        reason: tuple[str, str | None] = ("timed_out", "the video took too long")
        every = timedelta(seconds=request.check_seconds)
        while waited < MAX_WAIT:
            await workflow.sleep(every)
            waited += every
            try:
                outcome = await workflow.execute_activity_method(
                    VideoActivities.state,
                    step,
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=_PROVIDER_RETRY,
                )
            except ActivityError as err:
                reason, outcome = _reason(err), None
                break
            if outcome.state != "running":
                break
        report: VideoReport
        if outcome is not None and outcome.state == "succeeded":
            try:
                version_id: UUID = await workflow.execute_activity_method(
                    VideoActivities.finish,
                    request,
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=_PROVIDER_RETRY,
                )
                await workflow.execute_activity_method(
                    VideoActivities.verify,
                    args=[request, version_id],
                    task_queue=agents,
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=_DB_RETRY,
                )
                report = VideoReport(status="succeeded", asset_version_id=version_id)
            except ActivityError as err:
                reason, outcome = _reason(err), None
        if outcome is None or outcome.state != "succeeded":
            if outcome is not None and outcome.state == "failed":
                reason = (outcome.error_kind or "video_failed", outcome.detail)
            report = VideoReport(status=await self._fail(request, agents, reason), reason=reason[0])
        try:
            await workflow.execute_activity_method(
                VideoActivities.discard,
                step,
                task_queue=agents,
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_PROVIDER_RETRY,
            )
        except ActivityError:
            # The provider's copy stays; the output bucket's lifecycle rule removes it.
            workflow.logger.warning("video %s: provider copy not deleted", request.job_id)
        return report
