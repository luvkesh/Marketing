"""Seeds an agent's action that waits for approval, for the browser tests (apps/web/e2e).

Agents do not submit actions through the product yet (publishing arrives in P4 and P5), so
the approvals page would have nothing to show. This goes through the real gateway service:
autonomy L3 for organic_social, then an agent's ``content.publish`` request, which opens an
approval. Test data only; it is not part of the product.

    uv run python -m tests.e2e_seed_approval <org id> <brand id> <text>
"""

import asyncio
import sys
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.governance import service
from mos.governance.autonomy import Proposed
from mos.governance.gateway import IntegrationState, Requester
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for

AGENT = "d6.channel_specialist@1"


class Connected:
    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState:
        return "connected"


class MayPublish:
    def delegated(self, agent_ref: str) -> frozenset[str]:
        return frozenset({"content.publish"})


async def seed(org_id: UUID, brand_id: UUID, text: str) -> str:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        owner = await session.scalar(
            select(Membership.user_id).where(Membership.role == "owner").limit(1)
        )
    if owner is None:
        raise SystemExit("no owner in that organization")
    ctx = OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=owner,
        user_id=owner,
        role="owner",
        permissions=permissions_for("owner"),
    )
    async with tenant_session(ctx, maker) as session:
        found = await service.preview_autonomy(
            session, ctx, Proposed(3, department="organic_social")
        )
        await service.set_autonomy(
            session, ctx, level=3, department="organic_social", acknowledged=found.digest
        )
        submitted = await service.submit(
            session,
            ctx,
            service.ActionRequestIn(
                brand_id=brand_id,
                action_type="content.publish",
                department="organic_social",
                channel="instagram",
                idempotency_key=f"e2e-{uuid7()}",
                payload={"text": text},
            ),
            Requester("agent", AGENT),
            integrations=Connected(),
            delegations=MayPublish(),
        )
        return submitted.request.decision


if __name__ == "__main__":
    org, brand, content = sys.argv[1:4]
    print(asyncio.run(seed(UUID(org), UUID(brand), content)))
