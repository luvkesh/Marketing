"""Writes a reply draft for a brand's best thread found in a watched community, as a second
person of the organization, for the browser tests (apps/web/e2e).

The person who approves a reply may not be the one who wrote it, and a browser test signs in
as one person. This adds a marketer to the organization (a login that never signs in) and
writes, as them, a draft that says it comes from the brand through the real path
(``community.drafts.write`` runs the reply checks), so the signed-in owner can approve it.
Test data only; it is not part of the product.

    uv run python -m tests.e2e_seed_community_draft <org id> <brand id>
"""

import asyncio
import json
import sys
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.community import drafts
from mos.community.models import CommunityThread
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.core.ids import uuid7
from mos.iam.models import AppUser, Membership
from mos.iam.permissions import permissions_for
from mos.tenancy.models import Brand


async def seed(org_id: UUID, brand_id: UUID) -> dict[str, str | bool]:
    maker = get_sessionmaker()
    marketer = uuid7()
    async with maker() as session, session.begin():
        session.add(
            AppUser(
                id=marketer,
                oidc_issuer="https://e2e.invalid",
                oidc_subject=f"writer-{marketer}",
                email=f"writer-{marketer.hex[-8:]}@example.test",
                status="active",
            )
        )
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        session.add(
            Membership(id=uuid7(), organization_id=org_id, user_id=marketer, role="marketer")
        )
    ctx = OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=marketer,
        user_id=marketer,
        role="marketer",
        permissions=permissions_for("marketer"),
    )
    async with tenant_session(ctx, maker) as session:
        brand = await session.get(Brand, brand_id)
        thread = await session.scalar(
            select(CommunityThread)
            .where(
                CommunityThread.brand_id == brand_id,
                CommunityThread.status == "new",
                CommunityThread.relevance >= 1,
            )
            .order_by(
                CommunityThread.relevance.desc(),
                CommunityThread.posted_at.desc(),
                CommunityThread.id,
            )
            .limit(1)
        )
        if brand is None or thread is None:
            raise SystemExit("read a community first")
        made = await drafts.write(
            session,
            ctx,
            brand_id,
            thread.id,
            text=f"Ask at the counter first; it is usually quicker. I work at {brand.name}.",
            claim_ids=[],
        )
        return {"thread": str(thread.id), "draft": str(made.id), "qa_passed": made.qa_passed}


if __name__ == "__main__":
    org, brand = sys.argv[1:3]
    sys.stdout.write(json.dumps(asyncio.run(seed(UUID(org), UUID(brand)))) + "\n")
