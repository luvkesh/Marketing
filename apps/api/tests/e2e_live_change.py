"""Moves one task of a seeded run and publishes the event, for the browser tests
(apps/web/e2e): the workflows pages must update without a reload.

The outbox relay (``mos.cli outbox-relay``) needs Temporal, which the browser tests do not
run, so this appends the task's newest outbox event to the organization's stream with the
relay's own ``mos.outbox.stream.publish``. Test data only; it is not part of the product.

    uv run python -m tests.e2e_live_change <org id> <run id> <task key> <target state>
"""

import asyncio
import sys
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.outbox import stream
from mos.outbox.models import OutboxEvent
from mos.workflow import service as workflow
from mos.workflow.models import Task


async def change(org_id: UUID, run_id: UUID, key: str, target: str) -> str:
    settings = get_settings()
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, get_sessionmaker()) as session:
        task = await session.scalar(
            select(Task).where(Task.workflow_instance_id == run_id, Task.key == key)
        )
        if task is None:
            raise SystemExit(f"no task {key!r} in that run")
        await workflow.transition(session, ctx, task, target)
        event = await session.scalar(
            select(OutboxEvent)
            .where(OutboxEvent.entity_id == task.id)
            .order_by(OutboxEvent.id.desc())
            .limit(1)
        )
    assert event is not None
    redis = Redis.from_url(str(settings.redis_url))
    try:
        await stream.publish(redis, event, settings.outbox_stream_maxlen)
    finally:
        await redis.aclose()
    return event.event_type


if __name__ == "__main__":
    org, run, key, target = sys.argv[1:5]
    sys.stdout.write(f"{asyncio.run(change(UUID(org), UUID(run), key, target))}\n")
