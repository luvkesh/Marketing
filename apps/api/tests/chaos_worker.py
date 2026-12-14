"""An agents-pool worker for the chaos test, run as its own process so the test can kill it
with SIGKILL: ``python -m tests.chaos_worker <app database url> <queue prefix> <marker>``.

Its model provider writes the marker file when called and then never answers, so the test
knows the worker is mid-run, holding an open transaction, when it kills it."""

import asyncio
import os
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mos.core.config import Settings
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.worker import Dependencies, build_worker
from tests.test_model_gateway import BACKUP_PRICES, ROUTES


class Hangs:
    name = "scripted"

    def __init__(self, marker: Path) -> None:
        self.marker = marker

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        self.marker.write_text(route.model)
        await asyncio.sleep(3600)
        raise AssertionError("the test kills this worker first")


async def main(app_url: str, prefix: str, marker: Path) -> None:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    settings = Settings(
        environment="ci", temporal_address=address, temporal_task_queue_prefix=prefix
    )
    provider = Hangs(marker)
    deps = Dependencies(
        maker=async_sessionmaker(create_async_engine(app_url), expire_on_commit=False),
        store=S3ObjectStore.from_settings(settings),
        limiter=None,
        agents=AgentServices(
            Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES),
            LocalHashingEmbedder(),
        ),
    )
    client = await temporal.connect(settings)
    async with build_worker(client, settings, "agents", deps):
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2], Path(sys.argv[3])))
