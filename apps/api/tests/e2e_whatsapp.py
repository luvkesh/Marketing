"""Submits a brand's queued WhatsApp templates on its simulated account, as the
WhatsAppTemplate workflow would, then reads the account's templates as its hourly sync
would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is submitted there. This runs the
template's attempts (``mos.whatsapp.templates.attempt``: the Action Gateway's execution,
the connector worker's submission) in this process until each queued template is with
Meta, then syncs each account's ``message_templates`` through the real sync path
(``integrations.sync`` stores the payload, ``templates.mirror`` keeps Meta's review). The
twin's templates live in this process's memory only, so both happen here. It prints, per
template, its status. Test data only; not part of the product.

    uv run python -m tests.e2e_whatsapp <org id> <brand id>
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.connectors.sdk import SyncWindow
from mos.connectors.simulated.whatsapp import TEMPLATES
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.whatsapp import templates
from mos.whatsapp.models import IN_FLIGHT, WhatsAppTemplate

ROUNDS = 10


async def submit(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        queued = list(
            await session.scalars(
                select(WhatsAppTemplate.id)
                .where(
                    WhatsAppTemplate.brand_id == brand_id, WhatsAppTemplate.status.in_(IN_FLIGHT)
                )
                .order_by(WhatsAppTemplate.created_at)
            )
        )
    for template_id in queued:
        for _ in range(ROUNDS):
            async with tenant_session(ctx, maker) as session:
                done = await templates.attempt(session, ctx, store, tokens, template_id)
            if done.final:
                break
    today = datetime.now(UTC).date()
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
        for account in accounts:
            outcome = await integrations.sync(
                session, ctx, store, account, resource=TEMPLATES, window=SyncWindow(today, today)
            )
            if outcome.problem is not None:
                raise SystemExit(f"sync failed: {outcome.problem}")
            await templates.mirror(session, ctx, account, outcome.whatsapp_templates or ())
    async with tenant_session(ctx, maker) as session:
        rows = await session.scalars(
            select(WhatsAppTemplate)
            .where(WhatsAppTemplate.brand_id == brand_id)
            .order_by(WhatsAppTemplate.created_at)
        )
        return {r.name: r.status for r in rows}


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(json.dumps(asyncio.run(submit(UUID(org), UUID(brand)))) + "\n")
