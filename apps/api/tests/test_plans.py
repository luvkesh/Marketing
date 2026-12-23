"""Plans and limits (backlog 9.2.2): the operator keeps the plan catalogue and puts
organizations on plans; seats, brands, monthly AI spend and posts are checked before the
work starts, and over a limit is refused with what is used and what the plan allows."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.plans import service as plans
from mos.publishing import service as publishing
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_org, new_sub
from tests.test_invitations import accept, email_of, invite, link

pytestmark = pytest.mark.integration

ADMIN = "plan-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def make_plan(client: AsyncClient, **limits: Any) -> str:
    key = f"p{new_sub()[1:]}"[:40]
    r = await client.post(
        "/admin/v1/plans",
        json={"key": key, "name": f"Test {key[-4:]}", **limits},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 201, r.text
    return key


async def put_on(client: AsyncClient, org_id: str, key: str) -> Response:
    return await client.put(
        f"/admin/v1/tenants/{org_id}/plan",
        json={"plan_key": key, "reason": "Signed the order form"},
        headers=admin_auth(ADMIN),
    )


async def plan_of(client: AsyncClient, org_id: str, sub: str) -> dict[str, Any]:
    r = await client.get(f"/api/v1/orgs/{org_id}/plan", headers=auth(sub))
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def limit(body: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(x for x in body["limits"] if x["limit"] == key)
    return found


def refused(r: Response, key: str, used: int, allowed: int) -> None:
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "plan_limit_reached"
    assert body["detail"]["limit"] == key
    assert body["detail"]["used"] == used
    assert body["detail"]["allowed"] == allowed


async def test_an_organization_without_a_plan_is_unlimited(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    body = await plan_of(client, org["id"], owner)
    assert body["key"] == "unlimited"
    assert body["since"] is None
    assert limit(body, "seats") == {"limit": "seats", "used": 1, "allowed": None, "reached": False}
    assert limit(body, "brands")["used"] == 1
    assert all(x["allowed"] is None for x in body["limits"])


async def test_only_the_operator_keeps_plans(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    body = {"key": "sneaky", "name": "Sneaky"}
    assert (await client.post("/admin/v1/plans", json=body, headers=auth(owner))).status_code == 401
    stranger = await client.post("/admin/v1/plans", json=body, headers=admin_auth(new_sub()))
    assert stranger.status_code == 403
    assignment = {"plan_key": "unlimited", "reason": "Because I said so"}
    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan", json=assignment, headers=auth(owner)
    )
    assert r.status_code == 401
    # Plans never change: the same key again is refused.
    key = await make_plan(client, seats=3)
    again = await client.post(
        "/admin/v1/plans", json={"key": key, "name": "Again"}, headers=admin_auth(ADMIN)
    )
    assert again.status_code == 409
    listed = (await client.get("/admin/v1/plans", headers=admin_auth(ADMIN))).json()
    assert {"unlimited", key} <= {p["key"] for p in listed}
    unknown = await put_on(client, org["id"], "no_such_plan")
    assert unknown.status_code == 404


async def test_brands_stop_at_the_plan_limit(client: AsyncClient, test_db: DbHandles) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    key = await make_plan(client, brands=2)
    assigned = await put_on(client, org["id"], key)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["set_by"]
    url = f"/api/v1/orgs/{org['id']}/brands"
    brand = {"name": "Second", "timezone": "Asia/Kolkata", "default_language": "en-IN"}
    assert (await client.post(url, json=brand, headers=auth(owner))).status_code == 201
    third = await client.post(url, json={**brand, "name": "Third"}, headers=auth(owner))
    refused(third, "brands", 2, 2)
    body = await plan_of(client, org["id"], owner)
    assert body["key"] == key
    assert body["since"] is not None
    assert limit(body, "brands") == {"limit": "brands", "used": 2, "allowed": 2, "reached": True}
    # The assignment is in the organization's own audit log, as the platform.
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == ctx.org_id, AuditEvent.action == "org.plan_set"
            )
        )
    assert event is not None
    assert event.actor_type == "platform"
    assert event.data["plan"] == key
    assert event.data["previous"] == "unlimited"


async def test_seats_count_members_and_open_invitations(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    await put_on(client, org["id"], await make_plan(client, seats=2))
    first, second = new_sub(), new_sub()
    created = await invite(client, org["id"], owner, email_of(first))
    assert created.status_code == 201, created.text
    # The owner and one open invitation take both seats.
    refused(await invite(client, org["id"], owner, email_of(second)), "seats", 2, 2)
    # Inviting the same person again replaces the open invitation: no second seat.
    again = await invite(client, org["id"], owner, email_of(first))
    assert again.status_code == 201, again.text
    assert (await accept(client, first, link(org["id"], again))).status_code == 200
    assert limit(await plan_of(client, org["id"], owner), "seats")["used"] == 2


async def test_restoring_a_removed_member_takes_a_seat(client: AsyncClient) -> None:
    """Remove someone, invite another into their seat, then restore: past the plan."""
    owner, first, second = new_sub(), new_sub(), new_sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}"
    joined = await invite(client, org["id"], owner, email_of(first))
    assert (await accept(client, first, link(org["id"], joined))).status_code == 200
    await put_on(client, org["id"], await make_plan(client, seats=2))
    members = (await client.get(f"{base}/members", headers=auth(owner))).json()
    member = next(m["id"] for m in members if m["email"] == email_of(first))
    url = f"{base}/members/{member}"
    gone = await client.patch(url, json={"status": "revoked"}, headers=auth(owner))
    assert gone.status_code == 200
    assert (await invite(client, org["id"], owner, email_of(second))).status_code == 201
    # The owner and the open invitation hold both seats.
    refused(await client.patch(url, json={"status": "active"}, headers=auth(owner)), "seats", 2, 2)
    members = (await client.get(f"{base}/members", headers=auth(owner))).json()
    assert next(m["status"] for m in members if m["id"] == member) == "revoked"


async def test_an_invitation_accepted_after_the_plan_shrank_is_refused(
    client: AsyncClient,
) -> None:
    owner, invitee = new_sub(), new_sub()
    org = await new_org(client, owner)
    created = await invite(client, org["id"], owner, email_of(invitee))
    assert created.status_code == 201
    await put_on(client, org["id"], await make_plan(client, seats=1))
    refused(await accept(client, invitee, link(org["id"], created)), "seats", 1, 1)
    # Nothing already there is removed: the owner keeps the organization.
    assert (await plan_of(client, org["id"], owner))["key"] != "unlimited"


async def test_the_plan_caps_the_monthly_model_quota(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    await put_on(client, org["id"], await make_plan(client, ai_spend_month_minor=1_000))
    quotas = (
        await client.get(f"/api/v1/orgs/{org['id']}/model-quotas", headers=auth(owner))
    ).json()
    month = next(q for q in quotas if q["period"] == "month")
    day = next(q for q in quotas if q["period"] == "day")
    assert month["source"] == "plan"
    assert month["limit_minor"] == 1_000
    # Only the month: the daily quota stays the organization's (or the default).
    assert day["source"] == "default"
    body = await plan_of(client, org["id"], owner)
    assert limit(body, "ai_spend_month_minor")["allowed"] == 1_000
    assert body["ai_currency"] == "USD"
    assert body["month_starts_at"] < body["month_resets_at"]


async def test_a_plan_above_the_quota_leaves_the_quota(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    await put_on(client, org["id"], await make_plan(client, ai_spend_month_minor=10**10))
    quotas = (
        await client.get(f"/api/v1/orgs/{org['id']}/model-quotas", headers=auth(owner))
    ).json()
    assert next(q for q in quotas if q["period"] == "month")["source"] == "default"


async def test_posts_in_the_month_are_checked(client: AsyncClient, test_db: DbHandles) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    await put_on(client, org["id"], await make_plan(client, posts_month=0))
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        current = await plans.current(session, ctx.org_id)
        with pytest.raises(ProblemError) as err:
            plans.enforce(current, "posts_month", 0)
        # Live API posts this month, counted as the publishing check counts them.
        assert await publishing.posts_in_month(session, ctx, datetime.now(UTC)) == 0
    assert err.value.status == 409
    assert err.value.detail == {
        "limit": "posts_month",
        "used": 0,
        "allowed": 0,
        "plan": current.plan.key,
    }
    assert limit(await plan_of(client, org["id"], owner), "posts_month")["reached"] is True


def test_no_limit_is_never_reached() -> None:
    class _Plan:
        key, name = "x", "X"
        seats = brands = ai_spend_month_minor = posts_month = None

    plan = plans.CurrentPlan(_Plan(), None)  # type: ignore[arg-type]
    plans.enforce(plan, "seats", 10**9)


async def test_putting_an_organization_on_its_own_plan_changes_nothing(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    key = await make_plan(client, seats=4)
    assert (await put_on(client, org["id"], key)).status_code == 200
    again = await put_on(client, org["id"], key)
    assert again.status_code == 409
    assert again.json()["code"] == "already_on_plan"
    # Only the first assignment is recorded, in the history and in the audit log.
    ctx = OrgContext(org_id=UUID(org["id"]), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = (
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.organization_id == ctx.org_id, AuditEvent.action == "org.plan_set"
                )
            )
        ).all()
    assert len(events) == 1
