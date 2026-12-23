"""Gives a business another name, for the video recordings (tools/video).

Every recording starts with the demo owner making "Sunrise Holidays". An owner cannot have
two businesses with one name, and the app has no screen that renames one, so a recording
renames the one the recording before it left. Test data only; not part of the product.

    uv run python -m tests.e2e_rename_business <org id> <new name>
"""

import asyncio
import sys
from uuid import UUID

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.audit import service as audit
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.tenancy.models import Organization


async def rename(org_id: UUID, name: str) -> None:
    ctx = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(ctx, get_sessionmaker()) as session:
        org = await session.get_one(Organization, org_id)
        before, org.name = org.name, name
        await audit.record(
            session,
            ctx,
            "organization.updated",
            "organization",
            org_id,
            {"before": {"name": before}, "after": {"name": name}},
        )


if __name__ == "__main__":
    asyncio.run(rename(UUID(sys.argv[1]), sys.argv[2]))
