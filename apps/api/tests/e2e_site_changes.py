"""Publishes a brand's queued site changes on their simulated CMS, as the SiteChange
workflow would, for the browser tests (apps/web/e2e).

Browser tests run no Temporal worker, so nothing is published there. ``publish`` runs the
engine (``mos.website.publishing.attempt``: zones, pre-publish checks, the Action Gateway,
the connector worker, the CMS read and the public address) for every queued change of the
brand in this process. The twin's pages are shared with the API through Redis
(mos.connectors.simulated.shared); the rows say what happened, which is what the Website
page reads. ``rollback <change id>`` first makes sure the twin's page holds the published
fields (what the CMS holds after publishing an update), then asks,
as the person who published the change, for its rollback and publishes that the same way.
Test data only; not part of the product.

    uv run python -m tests.e2e_site_changes publish <org id> <brand id>
    uv run python -m tests.e2e_site_changes rollback <org id> <brand id> <change id>
"""

import asyncio
import json
import sys
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.connectors import registry
from mos.connectors.simulated.website import SimulatedSite
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.iam import service as iam
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import TokenConfig
from mos.website import publishing
from mos.website.models import IN_FLIGHT, MAX_PUBLISH_ATTEMPTS, Site, SiteChange


async def _send_all(org_id: UUID, brand_id: UUID) -> dict[str, str]:
    settings = get_settings()
    maker = get_sessionmaker()
    store = S3ObjectStore.from_settings(settings)
    tokens = TokenConfig(settings.execution_token_key, settings.execution_token_ttl_seconds)
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    out: dict[str, str] = {}
    # A change that does not verify queues its rollback: send until nothing is queued.
    for _ in range(3):
        async with tenant_session(ctx, maker) as session:
            due = list(
                await session.scalars(
                    select(SiteChange.id)
                    .where(SiteChange.brand_id == brand_id, SiteChange.status.in_(IN_FLIGHT))
                    .order_by(SiteChange.created_at)
                )
            )
        if not due:
            break
        for change_id in due:
            for _ in range(MAX_PUBLISH_ATTEMPTS + 1):
                async with tenant_session(ctx, maker) as session:
                    done = await publishing.attempt(session, ctx, store, tokens, change_id)
                if done.final or done.status == "awaiting_approval":
                    break
            out[str(change_id)] = done.status
    return out


async def rollback(org_id: UUID, brand_id: UUID, change_id: UUID) -> dict[str, str]:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        row = await session.get(SiteChange, change_id)
        assert row is not None
        assert row.requested_by is not None
        person = await iam.context_for(session, org_id, row.requested_by)
        site_row = await session.get(Site, row.site_id)
        assert site_row is not None
        account = await session.get(IntegrationAccount, site_row.integration_account_id)
        assert account is not None
    twin = registry.get(account.platform)
    assert isinstance(twin, SimulatedSite)
    # Twins share their state through Redis (mos.connectors.simulated.shared), so the page
    # usually reads as published already; write the fields only when it does not.
    pages = await twin.pages(integrations.account_for(account))
    page = next((p for p in pages if p.path == row.path), None)
    if page is None or any(page.fields.get(k) != v for k, v in row.fields.items()):
        twin.edit_on_site(account.account_ref, row.path, **row.fields)
    async with tenant_session(person, maker) as session:
        site = await session.get(Site, row.site_id)
        assert site is not None
        await publishing.request_rollback(
            session, person, site, change_id, f"e2e-rollback-{change_id}"
        )
    return await _send_all(org_id, brand_id)


if __name__ == "__main__":
    command, org, brand = sys.argv[1:4]
    if command == "publish":
        result = asyncio.run(_send_all(UUID(org), UUID(brand)))
    else:
        result = asyncio.run(rollback(UUID(org), UUID(brand), UUID(sys.argv[4])))
    sys.stdout.write(json.dumps(result) + "\n")
