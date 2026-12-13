"""The outbox relay process (``python -m mos.cli outbox-relay``; ORCHESTRATION_DESIGN.md §2).

Each pending event is appended to its organization's Redis stream (``mos:events:<org id>``,
trimmed to about ``outbox_stream_maxlen`` entries), and events that workflows act on are
turned into Temporal calls:

- ``governance.approval.requested`` starts ``ApprovalWait`` for the approval (an existing
  run under the same id is joined, a finished one is left alone), so every approval expires
  at its deadline;
- ``governance.approval.decided`` signals that run to read the decision now. A run that is
  not there is fine: the decision is in Postgres, which is what the workflow reads.

Delivery is at least once (``mos.outbox.relay``): stream readers deduplicate on ``id``, and
the Temporal calls are idempotent.
"""

import asyncio
import json
import logging
import signal
from collections.abc import Awaitable, Callable
from contextlib import suppress
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from mos.core.config import Settings
from mos.core.observability import configure_logging
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.types import APPROVAL_DECIDED, ApprovalWaitRequest
from mos.orchestration.workflows import ApprovalWaitWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import envelope, relay_batch

logger = logging.getLogger("mos.orchestration.relay")

# Longest pause between attempts while the database, Redis or Temporal is failing.
MAX_BACKOFF_SECONDS = 60.0


def stream_key(org_id: UUID) -> str:
    return f"mos:events:{org_id}"


class Relay:
    """Delivers one event: the stream first, then the workflow call it stands for."""

    def __init__(self, redis: Redis, client: Client, queue: str, maxlen: int) -> None:
        self._redis = redis
        self._client = client
        self._queue = queue
        self._maxlen = maxlen
        self._handlers: dict[str, Callable[[OutboxEvent], Awaitable[None]]] = {
            "governance.approval.requested": self._start_approval_wait,
            "governance.approval.decided": self._signal_approval_wait,
        }

    async def deliver(self, event: OutboxEvent) -> None:
        await self._redis.xadd(
            stream_key(event.organization_id),
            {"id": str(event.id), "event": json.dumps(envelope(event), sort_keys=True)},
            maxlen=self._maxlen,
            approximate=True,
        )
        handler = self._handlers.get(event.event_type)
        if handler is not None:
            await handler(event)

    async def _start_approval_wait(self, event: OutboxEvent) -> None:
        request = ApprovalWaitRequest(org_id=event.organization_id, approval_id=event.entity_id)
        with suppress(WorkflowAlreadyStartedError):  # it ran already: the approval is decided
            await self._client.start_workflow(
                ApprovalWaitWorkflow.run,
                request,
                id=request.workflow_id,
                task_queue=self._queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            )

    async def _signal_approval_wait(self, event: OutboxEvent) -> None:
        request = ApprovalWaitRequest(org_id=event.organization_id, approval_id=event.entity_id)
        try:
            await self._client.get_workflow_handle(request.workflow_id).signal(APPROVAL_DECIDED)
        except RPCError as err:
            if err.status != RPCStatusCode.NOT_FOUND:
                raise


def backoff(failures: int, poll_seconds: float) -> float:
    """Doubling waits after failures, capped; the normal poll interval otherwise."""
    if failures == 0:
        return poll_seconds
    return min(poll_seconds * 2.0**failures, MAX_BACKOFF_SECONDS)


async def run(settings: Settings, stop: asyncio.Event | None = None) -> None:
    """Relays until SIGTERM or SIGINT (or ``stop``). A full batch is followed at once by the
    next; otherwise the relay polls every ``outbox_poll_seconds``."""
    configure_logging(settings.resolved_log_format, settings.log_level)
    if stop is None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
    engine = create_async_engine(str(settings.relay_database_url), pool_pre_ping=True)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    redis = Redis.from_url(str(settings.redis_url))
    relay = Relay(
        redis,
        await temporal.connect(settings),
        task_queue(settings, "orchestration"),
        settings.outbox_stream_maxlen,
    )
    failures = 0
    try:
        while not stop.is_set():
            try:
                relayed = await relay_batch(maker, relay.deliver, limit=settings.outbox_batch_size)
                failures = 0
            except Exception:  # every failure is retried; the batch stays pending
                failures += 1
                relayed = 0
                logger.exception("outbox relay batch failed", extra={"failures": failures})
            if relayed == settings.outbox_batch_size:
                continue
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), backoff(failures, settings.outbox_poll_seconds))
    finally:
        await redis.aclose()
        await engine.dispose()
