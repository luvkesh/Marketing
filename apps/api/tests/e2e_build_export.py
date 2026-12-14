"""Builds an organization's queued data export, as the worker would, for the browser tests
(apps/web/e2e). No Temporal worker runs there. Test data only; not part of the product.

    uv run python -m tests.e2e_build_export <org id>
"""

import asyncio
import sys
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.storage import S3ObjectStore
from mos.data_rights import exports
from mos.data_rights.models import DataExport


async def build(org_id: UUID) -> str:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        export_id = await session.scalar(
            select(DataExport.id).where(DataExport.status.in_(("queued", "running")))
        )
    if export_id is None:
        raise SystemExit("no export is queued")
    store = S3ObjectStore.from_settings(get_settings())
    built = await exports.build(maker, store, org_id, export_id, datetime.now(UTC))
    return built.status


if __name__ == "__main__":
    sys.stdout.write(f"{asyncio.run(build(UUID(sys.argv[1])))}\n")
