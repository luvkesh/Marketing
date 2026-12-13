import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles, TwoTenants

pytestmark = pytest.mark.integration


def _ctx(t: TwoTenants) -> OrgContext:
    return OrgContext(
        org_id=t.a.organization.id, actor_type="user", actor_id=t.user_a, user_id=t.user_a
    )


async def test_org_creation_is_audited_and_chain_valid(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    async with tenant_session(_ctx(two_tenants), test_db.app_maker) as session:
        report = await audit.verify_chain(session, two_tenants.a.organization.id)
        actions = (
            (await session.execute(text("SELECT action FROM audit_event ORDER BY seq")))
            .scalars()
            .all()
        )
    assert report.ok
    assert actions == ["organization.created", "brand.created", "membership.created"]


async def test_concurrent_appends_stay_linear(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    ctx = _ctx(two_tenants)

    async def append(i: int) -> None:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await audit.record(session, ctx, "test.event", "test", None, {"i": i})

    await asyncio.gather(*(append(i) for i in range(20)))
    async with tenant_session(ctx, test_db.app_maker) as session:
        report = await audit.verify_chain(session, ctx.org_id)
    assert report.ok
    assert report.events_checked == 23


async def test_app_role_cannot_rewrite_history(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    for statement in ("UPDATE audit_event SET action = 'x'", "DELETE FROM audit_event"):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(_ctx(two_tenants), test_db.app_maker) as session:
                await session.execute(text(statement))


async def test_tampering_is_detected(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    org = two_tenants.a.organization.id
    async with test_db.owner_engine.begin() as conn:  # schema owner (superuser locally/CI)
        await conn.execute(
            text(
                'UPDATE audit_event SET data = \'{"name": "forged"}\' '
                "WHERE organization_id = :o AND seq = 1"
            ),
            {"o": org},
        )
    async with tenant_session(_ctx(two_tenants), test_db.app_maker) as session:
        report = await audit.verify_chain(session, org)
    assert not report.ok
    assert report.first_broken_seq == 1
