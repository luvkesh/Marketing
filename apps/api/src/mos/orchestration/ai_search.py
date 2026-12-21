"""The ``AiSearchCheck`` workflow (backlog AS.2): asks the live assistants of one AI search
visibility check (``mos.ai_search``).

Started by the outbox relay from ``ai_search.check_requested``, once per check. All three
activities run on the connectors pool, the pool that calls outside services:

1. ``ai_search_waiting`` lists the check's answers still waiting;
2. ``ai_search_ask`` asks one assistant one question and stores what it said, one at a time
   (a provider's rate limit is per key, shared by every business). A busy assistant is
   tried again; after the last try the answer is ``failed`` with the reason;
3. ``ai_search_finish`` closes the check.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    import httpx
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from mos.ai_search import service
    from mos.connectors import ai_search as assistants
    from mos.orchestration.queues import sibling

ASK_TRIES: Final = 3
_ASK_RETRY: Final = RetryPolicy(
    initial_interval=timedelta(seconds=30), backoff_coefficient=2.0, maximum_attempts=ASK_TRIES
)
_DB_RETRY: Final = RetryPolicy(initial_interval=timedelta(seconds=5), maximum_attempts=5)


class AiSearchCheckRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    org_id: UUID
    check_id: UUID

    @property
    def workflow_id(self) -> str:
        return f"ai-search-check:{self.check_id}"


class AiSearchCheckReport(BaseModel):
    asked: int
    answered: int


@dataclass
class AiSearchActivities:
    maker: async_sessionmaker[AsyncSession]
    keys: assistants.Keys
    http: httpx.AsyncClient | None = None

    def _reader(self, provider: str) -> assistants.Reader | None:
        if self.http is None:
            return None
        return assistants.live_reader(provider, self.keys, self.http)

    @activity.defn(name="ai_search_waiting")
    async def waiting(self, request: AiSearchCheckRequest) -> list[UUID]:
        return await service.waiting_ids(self.maker, request.org_id, request.check_id)

    @activity.defn(name="ai_search_ask")
    async def ask(self, request: AiSearchCheckRequest, answer_id: UUID) -> str:
        last = activity.info().attempt >= ASK_TRIES
        status = await service.ask(
            self.maker, request.org_id, answer_id, self._reader, last_try=last
        )
        if status == "waiting":
            raise ApplicationError("the assistant is busy", type="assistant_busy")
        return status

    @activity.defn(name="ai_search_finish")
    async def finish(self, request: AiSearchCheckRequest) -> None:
        await service.finish(self.maker, request.org_id, request.check_id)


@workflow.defn(name="AiSearchCheck")
class AiSearchCheckWorkflow:
    @workflow.run
    async def run(self, request: AiSearchCheckRequest) -> AiSearchCheckReport:
        queue = sibling(workflow.info().task_queue, "connectors")
        ids: list[UUID] = await workflow.execute_activity_method(
            AiSearchActivities.waiting,
            request,
            task_queue=queue,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_DB_RETRY,
        )
        answered = 0
        for answer_id in ids:
            status: str = await workflow.execute_activity_method(
                AiSearchActivities.ask,
                args=[request, answer_id],
                task_queue=queue,
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=_ASK_RETRY,
            )
            answered += status == "answered"
        await workflow.execute_activity_method(
            AiSearchActivities.finish,
            request,
            task_queue=queue,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=_DB_RETRY,
        )
        return AiSearchCheckReport(asked=len(ids), answered=answered)
