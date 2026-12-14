"""Worker pools. Each pool is one task queue and one worker deployment, sized on its own."""

from dataclasses import dataclass
from typing import Literal

from mos.core.config import Settings

Pool = Literal["orchestration", "connectors", "agents"]


@dataclass(frozen=True)
class PoolConfig:
    # Activities one worker process runs at once.
    max_concurrent_activities: int
    description: str


POOLS: dict[Pool, PoolConfig] = {
    "orchestration": PoolConfig(50, "workflow logic and short database activities"),
    # Platform calls are slow and rate limited; the shared Redis limiter also applies.
    "connectors": PoolConfig(10, "reads from and actions on external platforms"),
    # Model calls take seconds to minutes; the organization's spend quotas also apply.
    "agents": PoolConfig(20, "agent runs: model calls and read-only tools"),
}


def task_queue(settings: Settings, pool: Pool) -> str:
    return f"{settings.temporal_task_queue_prefix}-{pool}"


def sibling(queue: str, pool: Pool) -> str:
    """The queue of another pool with the same prefix: workflows route activities to the
    pool that runs them without reading settings (workflow code does no IO)."""
    prefix, _, _ = queue.rpartition("-")
    return f"{prefix}-{pool}"
