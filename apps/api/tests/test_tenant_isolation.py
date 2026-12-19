"""Tenant isolation suite (TESTING_STRATEGY.md §4). Must pass on every PR touching data.

Tenant tables are discovered from ORM metadata, so a new table with an
``organization_id`` column fails here until it has forced RLS and a policy.
"""

from uuid import UUID

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

import mos.registry  # noqa: F401
from mos.core.db import Base, OrgContext, set_tenant, tenant_session, user_session
from mos.iam.models import Membership
from mos.tenancy.models import Brand, Organization
from tests.conftest import DbHandles, TwoTenants

pytestmark = pytest.mark.integration

TENANT_TABLES = sorted(t.name for t in Base.metadata.sorted_tables if "organization_id" in t.c)
ALL_RLS_TABLES = [*TENANT_TABLES, "organization"]


def ctx_for(org_id: UUID, user_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="user", actor_id=user_id, user_id=user_id)


def test_tenant_tables_discovered() -> None:
    assert {"brand", "membership", "audit_event"} <= set(TENANT_TABLES)


@pytest.mark.parametrize("table", ALL_RLS_TABLES)
async def test_every_tenant_table_has_forced_rls_and_policy(test_db: DbHandles, table: str) -> None:
    async with test_db.owner_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity, "
                    "(SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname "
                    " AND p.policyname = 'tenant_isolation') "
                    "FROM pg_class c WHERE c.relname = :t AND c.relkind IN ('r', 'p')"
                ),
                {"t": table},
            )
        ).one()
    assert row == (True, True, 1), f"{table}: rls={row[0]} forced={row[1]} policies={row[2]}"


@pytest.mark.parametrize("table", ALL_RLS_TABLES)
async def test_no_context_sees_nothing(
    test_db: DbHandles, two_tenants: TwoTenants, table: str
) -> None:
    async with test_db.app_maker() as session, session.begin():
        count = (await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
    assert count == 0


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_context_a_never_sees_b(
    test_db: DbHandles, two_tenants: TwoTenants, table: str
) -> None:
    a, b = two_tenants.a.organization.id, two_tenants.b.organization.id
    async with tenant_session(ctx_for(a, two_tenants.user_a), test_db.app_maker) as session:
        orgs = (
            (
                await session.execute(text(f"SELECT DISTINCT organization_id FROM {table}"))  # noqa: S608
            )
            .scalars()
            .all()
        )
        leaked = (
            await session.execute(
                text(f"SELECT count(*) FROM {table} WHERE organization_id = :b"),  # noqa: S608
                {"b": b},
            )
        ).scalar_one()
    assert set(orgs) <= {a}
    assert leaked == 0


async def test_cannot_insert_into_other_org(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    a, b = two_tenants.a.organization.id, two_tenants.b.organization.id
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(ctx_for(a, two_tenants.user_a), test_db.app_maker) as session:
            session.add(
                Brand(
                    organization_id=b,
                    name="sneaky",
                    timezone="UTC",
                    default_language="en",
                    status="active",
                )
            )
            await session.flush()


async def test_cannot_update_or_move_other_org_rows(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    a, b = two_tenants.a.organization.id, two_tenants.b.organization.id
    async with tenant_session(ctx_for(a, two_tenants.user_a), test_db.app_maker) as session:
        result = await session.execute(
            update(Brand).where(Brand.id == two_tenants.b.brand.id).values(name="hijacked")
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(ctx_for(a, two_tenants.user_a), test_db.app_maker) as session:
            await session.execute(
                update(Brand).where(Brand.id == two_tenants.a.brand.id).values(organization_id=b)
            )


async def test_setting_does_not_leak_across_transactions(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    a = two_tenants.a.organization.id
    async with test_db.app_maker() as session:
        async with session.begin():
            await set_tenant(session, a, two_tenants.user_a)
            assert (await session.execute(text("SELECT count(*) FROM brand"))).scalar_one() >= 1
        async with session.begin():  # same connection, new transaction
            assert (await session.execute(text("SELECT count(*) FROM brand"))).scalar_one() == 0


async def test_user_sees_only_own_orgs_and_memberships(
    test_db: DbHandles, two_tenants: TwoTenants
) -> None:
    async with user_session(two_tenants.user_a, test_db.app_maker) as session:
        orgs = (await session.scalars(select(Organization.id))).all()
        members = (await session.scalars(select(Membership.organization_id))).all()
        brands = (await session.scalars(select(Brand.id))).all()
    assert set(orgs) == {two_tenants.a.organization.id}
    assert set(members) == {two_tenants.a.organization.id}
    assert brands == []  # brand data still needs an org context


async def test_revoked_membership_hides_org(test_db: DbHandles, two_tenants: TwoTenants) -> None:
    a = two_tenants.a.organization.id
    async with tenant_session(ctx_for(a, two_tenants.user_a), test_db.app_maker) as session:
        await session.execute(
            update(Membership)
            .where(Membership.user_id == two_tenants.user_a)
            .values(status="revoked")
        )
    async with user_session(two_tenants.user_a, test_db.app_maker) as session:
        assert (await session.scalars(select(Organization.id))).all() == []
