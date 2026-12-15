"""Asks the real Action Gateway for an ads spend, for the browser tests (apps/web/e2e).

No ads engine exists yet (backlog 7.2), so nothing in the product asks to spend. This goes
through the gateway service as the organization's owner: an ``ads.budget_change`` whose
``payload.spend`` may cost ``total_minor`` INR on ``first_day``, which holds that much
against every budget covering it. Prints the gateway's decision. Test data only; it is
not part of the product.

    uv run python -m tests.e2e_budget_spend <org id> <brand id> <first day> <total minor>
"""

import asyncio
import sys
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.governance import service
from mos.governance.gateway import IntegrationState
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for


class Connected:
    async def state(
        self, session: AsyncSession, brand_id: UUID, channel: str | None, action_type: str
    ) -> IntegrationState:
        return "connected"


async def spend(org_id: UUID, brand_id: UUID, day: date, total_minor: int) -> str:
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
        submitted = await service.submit(
            session,
            ctx,
            service.ActionRequestIn(
                brand_id=brand_id,
                action_type="ads.budget_change",
                department="paid_media",
                channel="meta_ads",
                idempotency_key=f"e2e-{uuid7()}",
                payload={
                    "campaign_ref": "e2e",
                    "spend": {
                        "currency": "INR",
                        "first_day": day.isoformat(),
                        "last_day": day.isoformat(),
                        "time_zone": "Asia/Kolkata",
                        "total_minor": total_minor,
                    },
                },
            ),
            service.user_requester(ctx),
            integrations=Connected(),
        )
        return submitted.request.decision


if __name__ == "__main__":
    org, brand, first, total = sys.argv[1:5]
    print(asyncio.run(spend(UUID(org), UUID(brand), date.fromisoformat(first), int(total))))
