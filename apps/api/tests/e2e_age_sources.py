"""Moves a brand's last syncs into the past, for the browser tests (apps/web/e2e).

Waiting a day and a half for a source to go stale is not possible in a test, so this
backdates ``last_synced_at`` for every data source of one brand. Test data only; it is not
part of the product (people cannot change when a source last synced).

    uv run python -m tests.e2e_age_sources <org id> <brand id> <hours>
"""

import asyncio
import sys
from datetime import timedelta
from uuid import UUID

from sqlalchemy import update

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.measurement.models import DataSource


async def age(org_id: UUID, brand_id: UUID, hours: int) -> int:
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, get_sessionmaker()) as session:
        moved = await session.execute(
            update(DataSource)
            .where(DataSource.brand_id == brand_id, DataSource.last_synced_at.is_not(None))
            .values(last_synced_at=DataSource.last_synced_at - timedelta(hours=hours))
        )
        return int(moved.rowcount)  # type: ignore[attr-defined]


if __name__ == "__main__":
    org, brand, hours = sys.argv[1:4]
    sys.stdout.write(f"{asyncio.run(age(UUID(org), UUID(brand), int(hours)))}\n")
