"""Publishes an approved adaptation on many Simulated accounts and reads their numbers,
then scores the brand's posts, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is published there, and a twin's posts
live in the process that made them. This runs the real engine and syncs here
(``tests.hero_seed``), as the brand's owner, until there are enough posts for a baseline
and one is doing much better than usual. Test data only; it is not part of the product.

    uv run python -m tests.e2e_seed_hero <org id> <brand id> <adaptation id>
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
from mos.iam.models import Membership
from mos.integrations.service import TokenConfig
from mos.publishing import hero
from tests.hero_seed import person, verified_posts


async def seed(org_id: UUID, brand_id: UUID, adaptation_id: UUID) -> dict[str, int]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    async with tenant_session(OrgContext(org_id, "system", None), maker) as session:
        owner = await session.scalar(
            select(Membership.user_id)
            .where(Membership.organization_id == org_id, Membership.role == "owner")
            .order_by(Membership.created_at)
            .limit(1)
        )
    if owner is None:
        raise SystemExit("the organization has no owner")
    made = await verified_posts(maker, store, tokens, org_id, brand_id, owner, adaptation_id)
    async with tenant_session(person(org_id, owner), maker) as session:
        scored = await hero.latest(session, brand_id)
    return {"posts": len(made), "candidates": sum(1 for s, _ in scored if s.candidate)}


if __name__ == "__main__":
    org, brand, adaptation = sys.argv[1:4]
    result = asyncio.run(seed(UUID(org), UUID(brand), UUID(adaptation)))
    sys.stdout.write(json.dumps(result) + "\n")
