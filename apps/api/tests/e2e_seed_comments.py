"""Reads comments into a brand's community inbox, as a scheduled sync would, for the browser
tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is published to a twin there, and a twin
comments only on its own posts. This makes posts on the brand's connected Simulated
Instagram account in this process (as the connector worker would once the gateway allowed
it), dates them ten days back, and syncs ``post_comments`` through the real path
(``integrations.sync`` stores the platform response, ``community.ingest`` keeps the
comments). It adds posts until the inbox has at least one escalated and one new comment.
Test data only; it is not part of the product.

    uv run python -m tests.e2e_seed_comments <org id> <brand id> <account ref>
"""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.community import service as community
from mos.connectors import registry
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.publishing import POST_COMMENTS, SimulatedPublisher
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from tests.connector_conformance import approved

DAYS = 10


async def seed(org_id: UUID, brand_id: UUID, account_ref: str) -> dict[str, int]:
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(get_settings())
    twin = cast("SimulatedPublisher", registry.get("simulated_instagram"))
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    today = datetime.now(UTC).date()
    window = SyncWindow(today - timedelta(days=DAYS), today)
    counts = {"new": 0, "escalated": 0}
    for n in range(8):
        async with tenant_session(ctx, maker) as session:
            row = await session.scalar(
                select(IntegrationAccount).where(
                    IntegrationAccount.brand_id == brand_id,
                    IntegrationAccount.platform == "simulated_instagram",
                    IntegrationAccount.account_ref == account_ref,
                )
            )
            if row is None:
                raise SystemExit("connect a Simulated Instagram account first")
            account = integrations.account_for(row)
            sent = await twin.execute(
                account,
                approved("content.publish", f"seed-{n}", format="post", copy={"text": "Hills"}),
            )
            assert sent.platform_ref is not None
            twin.backdate(sent.platform_ref, DAYS)
            outcome = await integrations.sync(
                session, ctx, store, row, resource=POST_COMMENTS, window=window
            )
            if outcome.problem is not None or outcome.ingest is None:
                raise SystemExit(f"sync failed: {outcome.problem}")
            await community.ingest(session, ctx, row, outcome.ingest.run.id, outcome.comments)
            counts = await community.waiting(session, brand_id)
        if counts["new"] and counts["escalated"]:
            break
    return counts


if __name__ == "__main__":
    org, brand, ref = sys.argv[1:4]
    sys.stdout.write(json.dumps(asyncio.run(seed(UUID(org), UUID(brand), ref))) + "\n")
