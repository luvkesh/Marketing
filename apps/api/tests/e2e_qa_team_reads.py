"""Finishes the brand's open QA team runs as the QA team workflow would, for the browser
tests (apps/web/e2e). Browser tests run no worker and no live model, and approving a version
waits until every QA reviewer has read it (``mos.creative.qa.not_passed_reason``): this has
each reviewer pass it through the same service calls the workflow makes
(``tests.helpers.qa_team_reads``). Test data only; not part of the product.

    uv run python -m tests.e2e_qa_team_reads <org id> <brand id>

Prints ``read <n>`` on its last line: how many runs it finished.
"""

import asyncio
import sys
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.creative.models import OPEN_QA_TEAM_RUN, QaTeamRun
from tests.helpers import qa_team_reads


async def read(org: UUID, brand: UUID) -> int:
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        versions = list(
            await session.scalars(
                select(QaTeamRun.version_id).where(
                    QaTeamRun.organization_id == org,
                    QaTeamRun.brand_id == brand,
                    QaTeamRun.status.in_(OPEN_QA_TEAM_RUN),
                )
            )
        )
    for version in versions:
        await qa_team_reads(maker, org, version)
    return len(versions)


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(f"read {asyncio.run(read(UUID(org), UUID(brand)))}\n")
