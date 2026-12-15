"""Reads the messages customers sent a brand's simulated WhatsApp numbers into its community
inbox, as the account's sync would, or sends the brand's queued WhatsApp replies, as the
reply workflow would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is read or sent there. ``read`` syncs each
connected simulated WhatsApp account's ``messages`` through the real path
(``integrations.sync`` stores Meta's webhook bodies, ``community.whatsapp.ingest`` keeps the
messages and acts on a STOP) and prints how many comments wait. ``send`` runs each waiting
WhatsApp reply's attempts (``community.replies.attempt``: the Action Gateway's execution, the
connector worker's send) and prints, per reply text, its status. The twin keeps its messages
in this process's memory, so a send reads the account first. Test data only; not part of
the product.

    uv run python -m tests.e2e_whatsapp_messages read|send <org id> <brand id>
"""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.community import replies
from mos.community import service as community
from mos.community import whatsapp as inbox
from mos.community.models import REPLY_FINAL, CommunityReply
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.whatsapp import MESSAGES
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig

ROUNDS = 10


async def read(org_id: UUID, brand_id: UUID) -> dict[str, int]:
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(get_settings())
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    today = datetime.now(UTC).date()
    window = SyncWindow(today - timedelta(days=1), today)
    async with tenant_session(ctx, maker) as session:
        accounts = list(
            await session.scalars(
                select(IntegrationAccount)
                .where(
                    IntegrationAccount.brand_id == brand_id,
                    IntegrationAccount.platform == "simulated_whatsapp",
                    IntegrationAccount.status == "connected",
                )
                .order_by(IntegrationAccount.id)
            )
        )
        if not accounts:
            raise SystemExit("connect a Simulated WhatsApp account first")
        for account in accounts:
            outcome = await integrations.sync(
                session, ctx, store, account, resource=MESSAGES, window=window
            )
            if outcome.problem is not None or outcome.ingest is None:
                raise SystemExit(f"sync failed: {outcome.problem}")
            await inbox.ingest(
                session, ctx, account, outcome.ingest.run.id, outcome.whatsapp_messages
            )
        return await community.waiting(session, brand_id)


async def send(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    await read(org_id, brand_id)
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        waiting = list(
            await session.scalars(
                select(CommunityReply.id)
                .where(
                    CommunityReply.brand_id == brand_id,
                    CommunityReply.channel == inbox.CHANNEL,
                    CommunityReply.status.not_in(REPLY_FINAL),
                )
                .order_by(CommunityReply.created_at)
            )
        )
    for reply_id in waiting:
        for _ in range(ROUNDS):
            async with tenant_session(ctx, maker) as session:
                done = await replies.attempt(session, ctx, store, tokens, reply_id)
            if done.final:
                break
    async with tenant_session(ctx, maker) as session:
        rows = await session.scalars(
            select(CommunityReply)
            .where(CommunityReply.brand_id == brand_id, CommunityReply.channel == inbox.CHANNEL)
            .order_by(CommunityReply.created_at)
        )
        return {r.text: r.status for r in rows}


if __name__ == "__main__":
    mode, org, brand = sys.argv[1:4]
    run = read if mode == "read" else send
    sys.stdout.write(json.dumps(asyncio.run(run(UUID(org), UUID(brand)))) + "\n")
