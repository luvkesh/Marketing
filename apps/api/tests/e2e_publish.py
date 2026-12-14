"""Publishes a brand's scheduled posts on its simulated accounts, as the publish workflow
would at their time, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is published there. This runs the publish
engine (``mos.publishing.engine.attempt``: pre-publish QA, the Action Gateway, the connector
worker, the platform's read) once per scheduled publication in this process, as if its
time had come. The twin's post lives in this process's memory only; the publication row
says published, which is what the Studio reads. Test data only; not part of the product.

    uv run python -m tests.e2e_publish <org id> <brand id>
"""

import asyncio
import json
import sys
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.service import TokenConfig
from mos.publishing import engine
from mos.publishing.models import MAX_ATTEMPTS, Publication


async def publish(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, maker) as session:
        due = list(
            await session.execute(
                select(Publication.id, Publication.scheduled_at).where(
                    Publication.brand_id == brand_id,
                    Publication.mode == "api",
                    Publication.status == "scheduled",
                )
            )
        )
    out: dict[str, str] = {}
    for publication_id, at in due:
        for _ in range(MAX_ATTEMPTS):
            async with tenant_session(ctx, maker) as session:
                done = await engine.attempt(
                    session, ctx, store, tokens, publication_id, now=at + timedelta(minutes=1)
                )
            if done.final:
                break
        out[str(publication_id)] = done.status
    return out


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(json.dumps(asyncio.run(publish(UUID(org), UUID(brand)))) + "\n")
