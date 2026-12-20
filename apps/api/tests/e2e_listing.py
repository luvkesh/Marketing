"""Sends a brand's queued changes to its simulated Google listing, as the listing update
workflow would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing reaches the twin there. This runs the
listing engine (``mos.listing.service.attempt``: the Action Gateway, the connector worker,
the twin's read) for each change that is not settled. Test data only; not part of the
product.

    uv run python -m tests.e2e_listing <org id> <brand id>
"""

import asyncio
import json
import sys
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.service import TokenConfig
from mos.listing import service as listing
from mos.listing.models import FINAL, MAX_ATTEMPTS, ListingUpdate


async def send(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        waiting = list(
            await session.scalars(
                select(ListingUpdate.id)
                .where(ListingUpdate.brand_id == brand_id, ListingUpdate.status.not_in(FINAL))
                .order_by(ListingUpdate.created_at, ListingUpdate.id)
            )
        )
    out: dict[str, str] = {}
    for update_id in waiting:
        for _ in range(MAX_ATTEMPTS):
            async with tenant_session(ctx, maker) as session:
                done = await listing.attempt(session, ctx, store, tokens, update_id)
            if done.final or done.status == "awaiting_approval":
                break
        out[str(update_id)] = done.status
    return out


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(json.dumps(asyncio.run(send(UUID(org), UUID(brand)))) + "\n")
