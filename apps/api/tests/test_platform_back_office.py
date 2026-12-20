"""The platform back office (backlog 1.7.3): one organization's details, people, plan and
usage, costs and audit trail for the operator, read through the platform role one
organization at a time; and admin sign-in with a provider that gives every client the same
audience and no MFA claim (WorkOS AuthKit)."""

import time
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.core.config import Settings
from mos.core.db import set_tenant
from mos.core.ids import uuid7
from mos.iam.auth import TokenVerifier
from mos.main import create_app
from tests.conftest import DbHandles
from tests.helpers import AUDIENCE, ISSUER, KEY, admin_auth, auth, make_client, token
from tests.test_execution_tokens import make_org
from tests.test_invitations import invite

pytestmark = pytest.mark.integration

ADMIN = "back-office-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def spend(test_db: DbHandles, org_id: UUID, nanos: int, task: str = "agent.run") -> None:
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO model_usage (id, organization_id, generation_id, attempt, task_type,"
                " provider, model, effort, routing_version, status, input_tokens, output_tokens,"
                " cache_write_5m_tokens, cache_write_1h_tokens, cache_read_tokens, cost_nanos,"
                " currency, price_version, latency_ms, requested_by_type) VALUES (:id, :o, :g,"
                " 1, :t, 'anthropic', 'claude-opus-5-5', 'high', 1, 'succeeded', 10, 10, 0, 0,"
                " 0, :n, 'USD', 1, 100, 'system')"
            ),
            {"id": uuid7(), "o": org_id, "g": uuid7(), "t": task, "n": nanos},
        )


async def test_the_list_shows_plan_spend_and_last_activity(
    client: AsyncClient, test_db: DbHandles
) -> None:
    busy, quiet = await make_org(client), await make_org(client)
    # 1.5 cents and 0.6 cents: 2.1 cents, rounded half up to 2.
    await spend(test_db, busy.org_id, 15_000_000)
    await spend(test_db, busy.org_id, 6_000_000, "media.image")
    listed = await client.get("/admin/v1/tenants", headers=admin_auth(ADMIN))
    assert listed.status_code == 200, listed.text
    rows = {row["id"]: row for row in listed.json()}
    hot, cold = rows[str(busy.org_id)], rows[str(quiet.org_id)]
    assert hot["plan_key"] == cold["plan_key"] == "unlimited"
    [cost] = hot["ai_cost_month"]
    assert (cost["kpi"], cost["currency"], cost["value"], cost["rows"]) == (
        "usage.ai_and_media_cost",
        "USD",
        "2",
        2,
    )
    assert cost["inputs"] == {"cost_nanos": "21000000"}
    # Nothing spent is a measured zero from the ledger, not a missing number.
    [none] = cold["ai_cost_month"]
    assert (none["status"], none["value"], none["rows"]) == ("ok", "0", 0)
    # Creating the organization is its first audit event.
    assert hot["last_activity_at"] is not None
    assert cold["last_activity_at"] is not None


async def test_one_organization_in_full(client: AsyncClient, test_db: DbHandles) -> None:
    org = await make_org(client)
    invited = await invite(client, str(org.org_id), org.owner, "new.person@example.test")
    assert invited.status_code == 201, invited.text
    await spend(test_db, org.org_id, 40_000_000)
    other = await make_org(client)

    detail = await client.get(f"/admin/v1/tenants/{org.org_id}", headers=admin_auth(ADMIN))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["tenant"]["id"] == str(org.org_id)
    assert (body["default_currency"], body["region"]) == ("INR", "ap-south-1")
    assert [b["id"] for b in body["brands"]] == [str(org.brand_id)]
    [owner] = body["people"]
    assert (owner["email"], owner["role"], owner["status"], owner["all_brands"]) == (
        f"{org.owner}@example.test",
        "owner",
        "active",
        True,
    )
    assert [i["email"] for i in body["invitations"]] == ["new.person@example.test"]
    limits = {u["limit"]: u for u in body["plan"]["limits"]}
    # The owner and the open invitation take two seats; 4 cents of AI spend.
    assert limits["seats"]["used"] == 2
    assert limits["ai_spend_month_minor"]["used"] == 4
    assert body["plan"]["key"] == "unlimited"
    assert body["plan_history"] == []
    # Nothing of another organization leaks in.
    assert str(other.org_id) not in detail.text

    missing = await client.get(f"/admin/v1/tenants/{uuid7()}", headers=admin_auth(ADMIN))
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")


async def test_usage_and_costs_by_month(client: AsyncClient, test_db: DbHandles) -> None:
    org, other = await make_org(client), await make_org(client)
    await spend(test_db, org.org_id, 25_000_000)
    await spend(test_db, other.org_id, 990_000_000)
    got = await client.get(f"/admin/v1/tenants/{org.org_id}/usage", headers=admin_auth(ADMIN))
    assert got.status_code == 200, got.text
    figures = {
        (f["kpi"], f.get("currency")): f for f in got.json()["figures"] if f["unit"] == "minor"
    }
    # Only this organization's 2.5 cents (rounded half up), never the other's.
    assert figures[("usage.ai_cost", "USD")]["value"] == "3"
    assert got.json()["meter"] == "usage_meter@1"
    future = await client.get(
        f"/admin/v1/tenants/{org.org_id}/usage?month=2999-01", headers=admin_auth(ADMIN)
    )
    assert (future.status_code, future.json()["code"]) == (422, "month_in_future")
    # A month that ended before the business joined: unavailable with the reason, not zero.
    before = await client.get(
        f"/admin/v1/tenants/{org.org_id}/usage?month=1999-01", headers=admin_auth(ADMIN)
    )
    assert before.status_code == 200, before.text
    assert before.json()["figures"]
    for f in before.json()["figures"]:
        assert (f["status"], f["value"]) == ("unavailable", None)
        assert f["classification"] == "unavailable"
        assert "joined" in f["reason"]


async def test_the_audit_trail_pages_newest_first(client: AsyncClient) -> None:
    org = await make_org(client)
    for n in range(3):
        changed = await client.post(
            f"/admin/v1/tenants/{org.org_id}/{'suspend' if n % 2 == 0 else 'resume'}",
            json={"reason": f"Check {n}"},
            headers=admin_auth(ADMIN),
        )
        assert changed.status_code == 200, changed.text
        # The answer reads like the list: the plan, this month's cost and the last activity.
        assert changed.json()["plan_key"] is not None
        assert changed.json()["ai_cost_month"]
        assert changed.json()["last_activity_at"] is not None
    base = f"/admin/v1/tenants/{org.org_id}/audit"
    first = (await client.get(f"{base}?limit=2", headers=admin_auth(ADMIN))).json()
    assert [e["action"] for e in first["events"]] == ["org.suspended", "org.resumed"]
    assert first["events"][0]["data"]["reason"] == "Check 2"
    assert first["events"][0]["actor_type"] == "platform"
    older = (
        await client.get(
            f"{base}?limit=2&before_seq={first['next_before_seq']}", headers=admin_auth(ADMIN)
        )
    ).json()
    seqs = [e["seq"] for e in first["events"] + older["events"]]
    assert seqs == sorted(seqs, reverse=True)
    assert older["events"][0]["action"] == "org.suspended"
    # The owner's own events name them.
    everything = (await client.get(f"{base}?limit=200", headers=admin_auth(ADMIN))).json()
    assert everything["next_before_seq"] is None
    users = [e for e in everything["events"] if e["actor_type"] == "user"]
    assert users
    assert {e["actor_email"] for e in users} == {f"{org.owner}@example.test"}
    only = (await client.get(f"{base}?action=org.re", headers=admin_auth(ADMIN))).json()
    assert {e["action"] for e in only["events"]} == {"org.resumed"}
    bad = await client.get(f"{base}?action=org%25", headers=admin_auth(ADMIN))
    assert bad.status_code == 422


async def test_members_and_strangers_get_nothing(client: AsyncClient) -> None:
    org = await make_org(client)
    for path in ("", "/usage", "/audit"):
        url = f"/admin/v1/tenants/{org.org_id}{path}"
        # The organization's own owner is not an operator, with either kind of token.
        assert (await client.get(url, headers=auth(org.owner, mfa=True))).status_code == 401
        refused = await client.get(url, headers=admin_auth(org.owner))
        assert (refused.status_code, refused.json()["code"]) == (403, "not_platform_admin")
        # The refusal names the caller's own account id, to add to the allow list.
        assert refused.json()["detail"] == {"subject": org.owner}


async def test_new_reads_stay_scoped_to_one_organization(
    client: AsyncClient, platform_maker: async_sessionmaker[AsyncSession], test_db: DbHandles
) -> None:
    org, other = await make_org(client), await make_org(client)
    await spend(test_db, org.org_id, 1_000)
    await spend(test_db, other.org_id, 1_000)
    for table in ("model_usage", "invitation", "publication", "action_request"):
        async with platform_maker() as session, session.begin():
            unscoped = await session.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
            await set_tenant(session, org.org_id, None)
            foreign = await session.scalar(
                text(f"SELECT count(*) FROM {table} WHERE organization_id = :o"),  # noqa: S608
                {"o": other.org_id},
            )
        assert (unscoped, foreign) == (0, 0), table
    # Still no writes, and the aggregate functions are the platform role's only.
    async with platform_maker() as session:
        with pytest.raises(DBAPIError) as refused:
            async with session.begin():
                await set_tenant(session, org.org_id, None)
                await session.execute(
                    text("DELETE FROM model_usage WHERE organization_id = :o"), {"o": org.org_id}
                )
        assert "permission denied" in str(refused.value.orig)
    async with test_db.app_maker() as session:
        with pytest.raises(DBAPIError) as app_refused:
            async with session.begin():
                await session.execute(text("SELECT * FROM mos_platform_last_activity()"))
        assert "permission denied" in str(app_refused.value.orig)


# --- one audience for every client, no MFA claim (WorkOS AuthKit) ---------------------------

WEB_CLIENT, ADMIN_CLIENT = "client_web", "client_admin"


@pytest.fixture
async def workos(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci",
        platform_admin_subjects=(ADMIN,),
        admin_audience=AUDIENCE,
        admin_client_ids=(ADMIN_CLIENT,),
        step_up_provider_requires_mfa=True,
    )
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _t: KEY.public_key()
    )
    app = create_app(
        settings,
        {},
        verifier=verifier,
        admin_verifier=verifier,
        maker=test_db.app_maker,
        platform_maker=platform_maker,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def bearer(sub: str, client_id: str, signed_in_ago: int | None = 0) -> dict[str, str]:
    signed = (
        token(sub, client_id=client_id)
        if signed_in_ago is None
        else token(sub, client_id=client_id, auth_time=int(time.time()) - signed_in_ago)
    )
    return {"Authorization": f"Bearer {signed}"}


async def test_admin_sign_in_is_told_apart_by_its_client(workos: AsyncClient) -> None:
    ok = await workos.get("/admin/v1/tenants", headers=bearer(ADMIN, ADMIN_CLIENT))
    assert ok.status_code == 200, ok.text
    # The product sign-in has the same audience, but not the admin sign-in's client.
    product = await workos.get("/admin/v1/tenants", headers=bearer(ADMIN, WEB_CLIENT))
    assert (product.status_code, product.json()["code"]) == (401, "unauthenticated")
    # And the admin sign-in is no use on the product API.
    me = await workos.get("/api/v1/me", headers=bearer(ADMIN, ADMIN_CLIENT))
    assert (me.status_code, me.json()["code"]) == (401, "unauthenticated")
    assert (await workos.get("/api/v1/me", headers=bearer(ADMIN, WEB_CLIENT))).status_code == 200


async def test_a_recent_sign_in_counts_when_the_provider_requires_mfa(
    workos: AsyncClient,
) -> None:
    # No amr at all: the provider refuses sign-ins without a second factor.
    stale = await workos.get("/admin/v1/tenants", headers=bearer(ADMIN, ADMIN_CLIENT, 7200))
    assert (stale.status_code, stale.json()["code"]) == (401, "insufficient_user_authentication")
    unknown = await workos.get("/admin/v1/tenants", headers=bearer(ADMIN, ADMIN_CLIENT, None))
    assert unknown.status_code == 401


def test_one_audience_needs_the_admin_client() -> None:
    with pytest.raises(ValueError, match="MOS_ADMIN_CLIENT_IDS"):
        Settings(environment="ci", admin_audience="mos-api", auth_audience="mos-api")
    Settings(
        environment="ci", admin_audience="mos-api", auth_audience="mos-api", admin_client_ids=("c",)
    )
