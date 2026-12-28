"""The ``MapGridCheck`` workflow: ranks the points of one live Map Grid check
(``mos.map_grid``).

Started by the outbox relay from ``map_grid.check_requested``, once per check. Both
activities run on the connectors pool, the pool that calls outside services:

1. ``map_grid_rank`` reads the business's centre from Google and ranks every waiting point,
   storing each as it comes. When Google is busy it stops and is tried again; ranked points
   are kept. After the last try what is left fails with the reason;
2. ``map_grid_finish`` closes the check, also when ranking gave up.
"""

from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, SecretStr
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.connectors import google_places as gp
    from mos.map_grid import service
    from mos.orchestration.queues import sibling

RANK_TRIES: Final = 4
_RANK_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=30), backoff_coefficient=2.0, maximum_attempts=RANK_TRIES
)
_DB_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=5), maximum_attempts=5)


class MapGridCheckRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    check_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"map-grid-check:{self.check_id}"


@dataclass
class MapGridActivities:
    maker: async_sessionmaker[AsyncSession]
    key: SecretStr | None = None
    http: httpx.AsyncClient | None = None

    @activity.defn(name="map_grid_rank")
    async def rank(self, request: MapGridCheckRequest) -> None:
        last = activity.info().attempt >= RANK_TRIES
        places = gp.LivePlaces(self.key, self.http) if self.key and self.http else None
        left = await service.run(
            self.maker, request.org_id, request.check_id, places, last_try=last
        )
        if left:
            raise ApplicationError(f"Google is busy; {left} points left", type="places_busy")

    @activity.defn(name="map_grid_finish")
    async def finish(self, request: MapGridCheckRequest) -> None:
        await service.finish(self.maker, request.org_id, request.check_id)


@workflow.defn(name="MapGridCheck")
class MapGridCheckWorkflow:
    @workflow.run
    async def run(self, request: MapGridCheckRequest) -> None:
        queue = sibling(workflow.info().task_queue, "connectors")
        # What was not ranked fails as not asked in finish; the check still ends.
        with suppress(ActivityError):
            await workflow.execute_activity_method(
                MapGridActivities.rank,
                request,
                task_queue=queue,
                start_to_close_timeout=timedelta(minutes=15),
                retry_policy=_RANK_RETRY,
            )
        await workflow.execute_activity_method(
            MapGridActivities.finish,
            request,
            task_queue=queue,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_DB_RETRY,
        )
