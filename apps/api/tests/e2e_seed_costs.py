"""Runs one agent task, as the agents worker would, for the browser tests (apps/web/e2e).

The costs page needs model calls in the ledger. Nothing in the web app starts an agent yet
(the weekly review runs from Temporal), so this adds a weekly review with one Data Analyst
task and runs it through ``mos.orchestration.agent_tasks`` with this process's gateway
(the fake provider locally and in CI). Test data only; it is not part of the product.

    uv run python -m tests.e2e_seed_costs <org id> <brand id>
"""

import asyncio
import sys
from uuid import UUID

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import build_gateway
from mos.orchestration import agent_tasks
from mos.orchestration.agent_tasks import AgentServices
from mos.workflow import service as workflow
from tests.test_agent_runtime import REQUEST


async def seed(org_id: UUID, brand_id: UUID) -> str:
    settings = get_settings()
    if settings.model_gateway != "fake":
        raise SystemExit("seeding runs on the fake model provider only")
    maker = get_sessionmaker()
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        instance = await workflow.create_instance(
            session,
            ctx,
            brand_id=brand_id,
            definition_key="weekly_review",
            definition_version=1,
            trigger_type="manual",
        )
        task = await agent_tasks.add_agent_task(
            session, ctx, instance, key="analyse", agent_key="d10.data_analyst", payload=REQUEST
        )
        for target in ("planned", "assigned"):
            await workflow.transition(session, ctx, task, target)
        task_id = task.id
    async with tenant_session(ctx, maker) as session:
        await agent_tasks.claim(session, ctx, task_id)
    services = AgentServices(build_gateway(settings, ledger=maker), LocalHashingEmbedder())
    async with tenant_session(ctx, maker) as session:
        outcome = await agent_tasks.run(session, ctx, services, task_id, final_attempt=True)
    return outcome.task_state


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(f"{asyncio.run(seed(UUID(org), UUID(brand)))}\n")
