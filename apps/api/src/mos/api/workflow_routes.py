"""Workflow runs (backlog 2.2.6): a brand's runs, one run's task graph, holding a run, and
live updates.

Read-only for members who can see the brand. Pausing and resuming a run needs
``governance.manage``; both are state machine transitions, audited and emitted like any
other. Live updates are server-sent events read from the organization's event stream, which
the outbox relay writes.
"""

import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from mos.agents import reports
from mos.api import sse
from mos.api.deps import BrandScope, Maker, brand_scope, still_allowed
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError, not_found
from mos.outbox.stream import STREAM_ID, EventStream
from mos.workflow import service as workflow
from mos.workflow import state_machine as sm
from mos.workflow.models import WorkflowInstance

router = APIRouter(prefix="/api/v1/orgs/{org_id}/brands/{brand_id}", tags=["workflows"])
LIVE_PERMISSION: Final = "brand.read"
BrandRead = Annotated[BrandScope, Depends(brand_scope(LIVE_PERMISSION))]
BrandGovern = Annotated[BrandScope, Depends(brand_scope("governance.manage"))]


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    definition_key: str
    definition_version: int
    state: str
    state_reason: str | None
    held_from: str | None = Field(description="Where a paused or blocked run resumes.")
    trigger_type: str
    trigger_ref: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    version: int


class RunSummaryOut(RunOut):
    tasks: dict[str, int] = Field(description="How many tasks are in each state.")


class TaskOut(BaseModel):
    id: UUID
    key: str
    agent_key: str | None = Field(description="Null: a person's task.")
    state: str
    state_reason: str | None
    depth: int
    revisions: int
    depends_on: list[UUID]
    executions: int
    cost_nanos: dict[str, int] = Field(description="Agent spend per currency, exact nanos.")
    last_execution_status: str | None
    last_execution_reason: str | None
    updated_at: datetime


class RunDetailOut(RunOut):
    tasks: list[TaskOut] = Field(description="By depth, then key.")
    cost_nanos: dict[str, int] = Field(description="All agent spend on this run.")
    can_pause: bool
    can_resume: bool


class HoldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)
    expected_version: int | None = Field(
        default=None, description="Refuse if the run changed since it was shown."
    )


class ResumeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)
    expected_version: int | None = None


def _summary(summary: workflow.RunSummary) -> RunSummaryOut:
    return RunSummaryOut(
        **RunOut.model_validate(summary.instance).model_dump(), tasks=summary.tasks
    )


async def _detail(scope: BrandScope, maker: Maker, run_id: UUID) -> RunDetailOut:
    async with tenant_session(scope.ctx, maker) as session:
        graph = await workflow.load_run(session, scope.brand_id, run_id)
        if graph is None:
            raise not_found("workflow run")
        spent = await reports.by_task(session, [t.id for t in graph.tasks])
    total: dict[str, int] = {}
    for found in spent.values():
        for currency, nanos in found.cost_nanos.items():
            total[currency] = total.get(currency, 0) + nanos
    tasks = []
    for t in graph.tasks:
        ran = spent.get(t.id)
        tasks.append(
            TaskOut(
                id=t.id,
                key=t.key,
                agent_key=t.agent_key,
                state=t.state,
                state_reason=t.state_reason,
                depth=t.depth,
                revisions=t.revisions,
                depends_on=graph.depends_on[t.id],
                executions=ran.executions if ran else 0,
                cost_nanos=ran.cost_nanos if ran else {},
                last_execution_status=ran.last_status if ran else None,
                last_execution_reason=ran.last_reason if ran else None,
                updated_at=t.updated_at,
            )
        )
    state = graph.instance.state
    return RunDetailOut(
        **RunOut.model_validate(graph.instance).model_dump(),
        tasks=tasks,
        cost_nanos=total,
        can_pause=state in sm.ACTIVE,
        can_resume=state == "paused",
    )


@router.get("/workflows", response_model=list[RunSummaryOut])
async def list_runs(
    scope: BrandRead,
    maker: Maker,
    status: workflow.RunStatus = "all",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RunSummaryOut]:
    async with tenant_session(scope.ctx, maker) as session:
        runs = await workflow.list_runs(session, scope.brand_id, status, limit)
    return [_summary(r) for r in runs]


# Event types a workflows page shows: runs and tasks changing state, and agents finishing.
LIVE_PREFIXES: Final = ("workflow.", "task.")
LIVE_TYPES: Final = frozenset({"agent.execution_finished"})
RECONNECT_MS: Final = 3000


def live_update(
    event: dict[str, Any], brand_id: UUID, run_id: UUID | None
) -> dict[str, Any] | None:
    """What a workflows page needs to know about one stream event: enough to refresh, never
    the event's data. None when it is not about this brand's runs (or this run)."""
    kind = event.get("eventType")
    if not isinstance(kind, str) or not (kind.startswith(LIVE_PREFIXES) or kind in LIVE_TYPES):
        return None
    if event.get("brandId") != str(brand_id):
        return None
    data = event.get("data")
    data = data if isinstance(data, dict) else {}
    run = (
        event.get("entityId") if kind.startswith("workflow.") else data.get("workflow_instance_id")
    )
    if run_id is not None and run != str(run_id):
        return None
    state = data.get("to", data.get("state", data.get("status")))
    return {
        "type": kind,
        "run": run if isinstance(run, str) else None,
        "entity": event.get("entity"),
        "entity_id": event.get("entityId"),
        "state": state if isinstance(state, str) else None,
    }


async def _live(
    request: Request,
    events: EventStream,
    settings: Settings,
    scope: BrandScope,
    maker: Maker,
    run_id: UUID | None,
    after: str,
) -> AsyncIterator[str]:
    deadline = time.monotonic() + settings.events_stream_seconds
    yield sse.retry(RECONNECT_MS)
    while (left := deadline - time.monotonic()) > 0:
        if await request.is_disconnected():
            return
        wait = min(settings.events_heartbeat_seconds, left)
        found = await events.read(scope.ctx.org_id, after, block_ms=max(1, int(wait * 1000)))
        # Access is read again after every wait (at most a heartbeat apart) and before
        # anything is sent: someone removed from the team, or from this brand, gets nothing
        # more and the stream ends (reconnecting is refused).
        if not await still_allowed(maker, scope, LIVE_PERMISSION):
            return
        sent = False
        for entry in found:
            after = entry.stream_id
            update = live_update(entry.event, scope.brand_id, run_id)
            if update is not None:
                sent = True
                yield sse.frame("change", update, entry.stream_id)
        if not sent:
            yield sse.KEEP_ALIVE
    # The browser reconnects with Last-Event-ID, which authorizes the reader again.


@router.get(
    "/workflows/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-sent events: `change` with {type, run, entity, entity_id, state} for "
                "each workflow, task or agent event of this brand (or of `run_id`). The "
                "connection closes after `MOS_EVENTS_STREAM_SECONDS`; reconnect with "
                "`Last-Event-ID` to continue."
            ),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def workflow_events(
    request: Request,
    scope: BrandRead,
    maker: Maker,
    run_id: UUID | None = None,
    last_event_id: Annotated[str | None, Header(max_length=50)] = None,
) -> StreamingResponse:
    """Live updates for the workflows pages. Starts with what happens from now on, or after
    ``Last-Event-ID`` when the browser reconnects (events trimmed from the stream are gone:
    the page reloads its state anyway)."""
    if run_id is not None:
        async with tenant_session(scope.ctx, maker) as session:
            if await workflow.load_run(session, scope.brand_id, run_id) is None:
                raise not_found("workflow run")
    events: EventStream = request.app.state.events
    after = (
        last_event_id
        if last_event_id and STREAM_ID.match(last_event_id)
        else await events.latest(scope.ctx.org_id)
    )
    return StreamingResponse(
        _live(request, events, request.app.state.settings, scope, maker, run_id, after),
        media_type="text/event-stream",
        headers=sse.SSE_HEADERS,
    )


@router.get("/workflows/{run_id}", response_model=RunDetailOut)
async def get_run(run_id: UUID, scope: BrandRead, maker: Maker) -> RunDetailOut:
    return await _detail(scope, maker, run_id)


async def _hold(
    scope: BrandScope, maker: Maker, run_id: UUID, expected: int | None, change: Any
) -> None:
    async with tenant_session(scope.ctx, maker) as session:
        instance = await session.get(WorkflowInstance, run_id, with_for_update=True)
        if instance is None or instance.brand_id != scope.brand_id:
            raise not_found("workflow run")
        if expected is not None and instance.version != expected:
            raise ProblemError(409, "concurrent_change", "the run changed; reload and decide again")
        try:
            await change(session, instance)
        except sm.InvalidTransitionError as exc:
            raise ProblemError(
                409,
                "workflow_transition_refused",
                "the run cannot change that way",
                {"state": exc.current, "why": exc.why},
            ) from exc
        except workflow.ConcurrentChangeError as exc:
            raise ProblemError(409, "concurrent_change", str(exc)) from exc


@router.post("/workflows/{run_id}/pause", response_model=RunDetailOut)
async def pause_run(run_id: UUID, body: HoldIn, scope: BrandGovern, maker: Maker) -> RunDetailOut:
    """Holds the run: its task graph starts nothing new until it is resumed."""

    async def change(session: Any, instance: WorkflowInstance) -> None:
        await workflow.pause_run(session, scope.ctx, instance, body.reason)

    await _hold(scope, maker, run_id, body.expected_version, change)
    return await _detail(scope, maker, run_id)


@router.post("/workflows/{run_id}/resume", response_model=RunDetailOut)
async def resume_run(
    run_id: UUID, body: ResumeIn, scope: BrandGovern, maker: Maker
) -> RunDetailOut:
    """Returns a paused run to the state it was paused in."""

    async def change(session: Any, instance: WorkflowInstance) -> None:
        await workflow.resume_run(session, scope.ctx, instance, body.reason)

    await _hold(scope, maker, run_id, body.expected_version, change)
    return await _detail(scope, maker, run_id)
