"""Has an AI agent run propose a change to a calendar entry, as an agent workflow would, for
the browser tests (apps/web/e2e). No agent proposes calendar changes in the product yet (the
monthly planning workflow will). The agent is the test strategist of
tests/test_calendar_proposals.py, delegated ``calendar.revise_future``. Test data only; it is
not part of the product.

    uv run python -m tests.e2e_propose_calendar_change <org id> <brand id> <entry id> \\
        topic=<new topic> | status=<target status>  <reason>

Prints the proposal's status (pending, applied or refused).
"""

import asyncio
import sys
from uuid import UUID

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.planning import calendar, proposals
from tests.test_calendar_proposals import DELEGATED, agent_run


async def propose(org: UUID, brand: UUID, entry_id: UUID, change: str, reason: str) -> str:
    maker = get_sessionmaker()
    key, _, value = change.partition("=")
    agent = OrgContext(org_id=org, actor_type="agent", actor_id=await agent_run(maker, org, brand))
    async with tenant_session(agent, maker) as session:
        entry = await calendar.get(session, brand, entry_id)
        proposal = await proposals.propose(
            session,
            agent,
            brand,
            entry_id,
            version=entry.version,
            reason=reason,
            changes={"topic": value} if key == "topic" else None,
            target=value if key == "status" else None,
            agents=DELEGATED,
        )
        return proposal.status


if __name__ == "__main__":
    org, brand, entry, change, reason = sys.argv[1:6]
    status = asyncio.run(propose(UUID(org), UUID(brand), UUID(entry), change, reason))
    sys.stdout.write(f"{status}\n")
