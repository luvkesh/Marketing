"""Worker processes: ``python -m mos.cli worker --pool <pool>`` (Temporal docs, "Run a Worker
process", read 2026-12-13: https://docs.temporal.io/develop/python/workers/run-worker-process).
"""

import asyncio
import signal
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client
from temporalio.worker import Worker

from mos.connectors.ratelimit import RateLimiter
from mos.core.config import Settings
from mos.core.db import get_sessionmaker
from mos.core.storage import ObjectStore, S3ObjectStore
from mos.orchestration import client as temporal
from mos.orchestration.activities import SyncActivities
from mos.orchestration.queues import POOLS, Pool, task_queue
from mos.orchestration.workflows import IntegrationSyncWorkflow

# In-flight activities get this long to finish when a worker is stopped (deploys).
SHUTDOWN_GRACE = timedelta(seconds=60)


@dataclass(frozen=True)
class Dependencies:
    maker: async_sessionmaker[AsyncSession]
    store: ObjectStore
    limiter: RateLimiter | None


def registrations(pool: Pool, deps: Dependencies) -> tuple[list[type], list[Any]]:
    """The workflows and activities each pool runs. Every worker on a task queue must
    register the same types."""
    if pool == "orchestration":
        return [IntegrationSyncWorkflow], []
    sync = SyncActivities(deps.maker, deps.store, deps.limiter)
    return [], [sync.sync]


def build_worker(
    client: Client,
    settings: Settings,
    pool: Pool,
    deps: Dependencies,
    *,
    queue: str | None = None,
) -> Worker:
    workflows, activities = registrations(pool, deps)
    return Worker(
        client,
        task_queue=queue or task_queue(settings, pool),
        workflows=workflows,
        activities=activities,
        max_concurrent_activities=POOLS[pool].max_concurrent_activities,
        graceful_shutdown_timeout=SHUTDOWN_GRACE,
    )


async def run(settings: Settings, pool: Pool) -> None:
    """Runs until SIGTERM or SIGINT, then drains in-flight work."""
    deps = Dependencies(
        maker=get_sessionmaker(),
        store=S3ObjectStore.from_settings(settings),
        limiter=RateLimiter(Redis.from_url(str(settings.redis_url))),
    )
    client = await temporal.connect(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    async with build_worker(client, settings, pool, deps):
        await stop.wait()
