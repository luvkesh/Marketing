"""Platform admin (backlog 1.7.1): the operator lists organizations and suspends or resumes
them. Admin-audience tokens from allow-listed subjects with a recent second factor only;
a suspended organization is closed to its members and to the Action Gateway."""

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import set_tenant, tenant_session
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.governance import execution, service
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_sub
from tests.test_api_governance import Connected, Org, publish
from tests.test_execution_tokens import KEY, TTL, decide, make_org, redeem

pytestmark = pytest.mark.integration

ADMIN = "platform-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def change(
    client: AsyncClient, org_id: UUID, to: str, reason: str = "Unpaid invoices"
) -> httpx.Response:
    return await client.post(
        f"/admin/v1/tenants/{org_id}/{to}", json={"reason": reason}, headers=admin_auth(ADMIN)
    )


async def test_only_allow_listed_admins_with_a_second_factor_get_in(client: AsyncClient) -> None:
    assert (await client.get("/admin/v1/tenants")).status_code == 401
    # A product token, even for the operator's own subject, is for another audience.
    product = await client.get("/admin/v1/tenants", headers=auth(ADMIN, mfa=True))
    assert (product.status_code, product.json()["code"]) == (401, "unauthenticated")
    stranger = await client.get("/admin/v1/tenants", headers=admin_auth(new_sub()))
    assert (stranger.status_code, stranger.json()["code"]) == (403, "not_platform_admin")
    no_mfa = await client.get("/admin/v1/tenants", headers=admin_auth(ADMIN, mfa=False))
    assert no_mfa.status_code == 401
    assert no_mfa.json()["code"] == "insufficient_user_authentication"
    assert (await client.get("/admin/v1/tenants", headers=admin_auth(ADMIN))).status_code == 200
    # And an admin token is no use on the product API.
    assert (await client.get("/api/v1/me", headers=admin_auth(ADMIN))).status_code == 401


async def test_the_operator_sees_every_organization(client: AsyncClient) -> None:
    first, second = await make_org(client), await make_org(client)
    listed = await client.get("/admin/v1/tenants", headers=admin_auth(ADMIN))
    assert listed.status_code == 200, listed.text
    rows = {row["id"]: row for row in listed.json()}
    for org in (first, second):
        row = rows[str(org.org_id)]
        assert (row["name"], row["status"], row["data_realm"]) == (
            f"Org {org.owner}",
            "active",
            "live",
        )
        assert (row["brands"], row["members"], row["purge_after"]) == (1, 1, None)


async def test_suspension_closes_the_organization_until_it_is_resumed(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org, other = await make_org(client), await make_org(client)
    # Allowed before the suspension; the token must not work during it.
    allowed = await decide(test_db, org)
    token = execution.issue(KEY, org.ctx(), allowed, TTL)

    suspended = await change(client, org.org_id, "suspend")
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["status"] == "suspended"
    again = await change(client, org.org_id, "suspend")
    assert (again.status_code, again.json()["code"]) == (409, "already_suspended")

    # Members, owners included, are shut out; other organizations carry on.
    shut = await client.get(f"{org.base}/brands", headers=auth(org.owner))
    assert (shut.status_code, shut.json()["code"]) == (403, "organization_suspended")
    # They still see it listed, marked suspended, so the web app can explain.
    me = (await client.get("/api/v1/me", headers=auth(org.owner))).json()
    assert [m["organization_status"] for m in me["memberships"]] == ["suspended"]
    assert (await client.get(f"{other.base}/brands", headers=auth(other.owner))).status_code == 200
    # The Action Gateway refuses new requests and the execution of earlier ones.
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        denied = await service.submit(
            session,
            ctx,
            publish(org, "during"),
            service.user_requester(ctx),
            integrations=Connected(),
        )
    assert denied.request.decision == "deny"
    assert denied.request.reasons[-1]["code"] == "organization_suspended"
    with pytest.raises(ProblemError) as refused:
        await redeem(test_db, org, token)
    assert refused.value.code == "organization_suspended"

    resumed = await change(client, org.org_id, "resume", "Paid in full")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "active"
    assert (await client.get(f"{org.base}/brands", headers=auth(org.owner))).status_code == 200
    assert (await redeem(test_db, org, token)).execution.status == "executing"

    # Both changes are in the organization's own audit log, by the platform, in the chain.
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.in_(["org.suspended", "org.resumed"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
        assert (await audit.verify_chain(session, org.org_id)).ok
    assert [(e.action, e.actor_type, e.actor_id) for e in events] == [
        ("org.suspended", "platform", None),
        ("org.resumed", "platform", None),
    ]
    assert [e.data for e in events] == [
        {"reason": "Unpaid invoices", "admin": f"{ADMIN}@example.test"},
        {"reason": "Paid in full", "admin": f"{ADMIN}@example.test"},
    ]


async def test_unknown_and_deleted_organizations(client: AsyncClient, test_db: DbHandles) -> None:
    missing = await change(client, uuid7(), "suspend")
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    org = await make_org(client)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = 'deleted' WHERE id = :o"), {"o": org.org_id}
        )
    gone = await change(client, org.org_id, "suspend")
    assert (gone.status_code, gone.json()["code"]) == (409, "organization_deleted")
    assert (await client.get(f"{org.base}/brands", headers=auth(org.owner))).status_code == 404
    # Former members no longer see a deleted organization at all.
    me = (await client.get("/api/v1/me", headers=auth(org.owner))).json()
    assert me["memberships"] == []


async def test_the_reason_is_required(client: AsyncClient) -> None:
    org = await make_org(client)
    short = await change(client, org.org_id, "suspend", "x")
    assert short.status_code == 422


async def test_the_platform_role_can_do_nothing_else(
    client: AsyncClient, platform_maker: async_sessionmaker[AsyncSession]
) -> None:
    org: Org = await make_org(client)
    statements = [
        # Only status (and updated_at) may change, and never to or from deleted.
        ("UPDATE organization SET name = 'Renamed' WHERE id = :o", True, "permission denied"),
        (
            "UPDATE organization SET status = 'deleted' WHERE id = :o",
            True,
            'row-level security policy "platform_status"',
        ),
        # No writes to tenant data, and no reads beyond the tenant list.
        ("UPDATE brand SET name = 'Renamed' WHERE organization_id = :o", False, "permission"),
        ("DELETE FROM membership WHERE organization_id = :o", False, "permission denied"),
        ("SELECT count(*) FROM business_objective", False, "permission denied"),
        ("SELECT count(*) FROM integration_credential", False, "permission denied"),
        ("SELECT count(*) FROM content_brief", False, "permission denied"),
        ("DELETE FROM audit_event WHERE organization_id = :o", True, "permission denied"),
    ]
    for sql, in_scope, why in statements:
        async with platform_maker() as session:
            with pytest.raises(DBAPIError) as refused:
                async with session.begin():
                    if in_scope:
                        await set_tenant(session, org.org_id, None)
                    await session.execute(text(sql), {"o": org.org_id})
            assert why in str(refused.value.orig), sql
    # The audit log is read only for the organization the session is set to.
    async with platform_maker() as session, session.begin():
        unscoped = await session.scalar(
            text("SELECT count(*) FROM audit_event WHERE organization_id = :o"), {"o": org.org_id}
        )
        await set_tenant(session, org.org_id, None)
        scoped = await session.scalar(
            text("SELECT count(*) FROM audit_event WHERE organization_id = :o"), {"o": org.org_id}
        )
    assert unscoped == 0
    assert scoped is not None
    assert scoped > 0


async def test_a_reason_of_only_spaces_is_refused(client: AsyncClient) -> None:
    org = await make_org(client)
    blank = await change(client, org.org_id, "suspend", reason="     ")
    assert (blank.status_code, blank.json()["code"]) == (422, "validation_failed")
    # Nothing changed: the organization is still active.
    assert (await change(client, org.org_id, "resume")).json()["code"] == "already_active"
    plan = await client.put(
        f"/admin/v1/tenants/{org.org_id}/plan",
        json={"plan_key": "unlimited", "reason": "    "},
        headers=admin_auth(ADMIN),
    )
    assert (plan.status_code, plan.json()["code"]) == (422, "validation_failed")
