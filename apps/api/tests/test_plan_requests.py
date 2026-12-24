"""Asking for another plan (owner, 2026-12-22: "option to upgrade plan is not visible even for
super admin"). Paying online is not built, so the Super Admin asks on Plan & usage and the
platform operator sets the plan in the back office, which closes the ask."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.plans import price_list
from tests.conftest import DbHandles
from tests.helpers import add_member, admin_auth, auth, make_client, new_org, new_sub, user_id_of
from tests.test_invitations import accept, email_of, invite, link

pytestmark = pytest.mark.integration

ADMIN = "plan-request-operator"


@pytest.fixture
async def client(
    test_db: DbHandles, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    settings = Settings(environment="ci", platform_admin_subjects=(ADMIN,))
    async for c in make_client(test_db, settings=settings, platform_maker=platform_maker):
        yield c


async def sync_prices(client: AsyncClient) -> str:
    """Puts the newest price list's plans in the catalogue (as `mos.cli plans-sync` does) and
    returns Growth's catalogue key."""
    prices = price_list.load()
    listed = {
        p["key"] for p in (await client.get("/admin/v1/plans", headers=admin_auth(ADMIN))).json()
    }
    for p in prices.plans:
        key = prices.catalogue_key(p)
        if key in listed:
            continue
        r = await client.post(
            "/admin/v1/plans",
            json={
                "key": key,
                "name": p.name,
                "seats": p.seats,
                "brands": p.brands,
                "posts_month": p.posts_month,
                "ai_spend_month_minor": p.ai_spend_month_cents,
            },
            headers=admin_auth(ADMIN),
        )
        assert r.status_code in (201, 409), r.text
    return prices.catalogue_key(prices.plan("growth"))


async def events(test_db: DbHandles, org_id: str, action: str) -> list[AuditEvent]:
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == ctx.org_id, AuditEvent.action == action
            )
        )
        return list(rows)


async def test_the_owner_sees_the_plans_and_asks_for_one(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}/plan"
    r = await client.get(f"{base}/choices", headers=auth(owner))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["key"] for p in body["plans"]] == ["payg", "starter", "growth", "scale"]
    # On the default (unlimited) plan, none of the price list's plans is the current one.
    assert not any(p["current"] for p in body["plans"])
    assert body["request"] is None
    assert body["pay_online"] is False
    growth = next(p for p in body["plans"] if p["key"] == "growth")
    assert growth["price_month_minor"] == 599900
    assert growth["price_month_with_gst_minor"] == 707882
    assert growth["price_year_minor"] == 5999000
    assert growth["price_year_with_gst_minor"] == 7078820
    assert growth["features"] == ["campaigns", "ads", "insights"]

    asked = await client.put(
        f"{base}/request", json={"plan": "growth", "note": "Ads next month"}, headers=auth(owner)
    )
    assert asked.status_code == 200, asked.text
    assert asked.json()["status"] == "open"
    assert asked.json()["billing"] == "monthly"
    # Asking again changes the open ask; there is still only one.
    again = await client.put(
        f"{base}/request", json={"plan": "scale", "billing": "yearly"}, headers=auth(owner)
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == asked.json()["id"]
    shown = (await client.get(f"{base}/choices", headers=auth(owner))).json()["request"]
    assert shown["plan"] == "scale"
    assert shown["billing"] == "yearly"
    assert shown["note"] is None
    # Nothing changed about the plan itself.
    assert (await client.get(base, headers=auth(owner))).json()["key"] == "unlimited"
    assert len(await events(test_db, org["id"], "org.plan_requested")) == 2

    gone = await client.delete(f"{base}/request", headers=auth(owner))
    assert gone.status_code == 204
    after = (await client.get(f"{base}/choices", headers=auth(owner))).json()
    # Taken back by the business itself: nothing says it was declined.
    assert (after["request"], after["declined"]) == (None, None)
    assert (await client.delete(f"{base}/request", headers=auth(owner))).status_code == 404
    assert len(await events(test_db, org["id"], "org.plan_request_withdrawn")) == 1


async def test_bad_asks_are_refused(client: AsyncClient) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    url = f"/api/v1/orgs/{org['id']}/plan/request"
    unknown = await client.put(url, json={"plan": "platinum"}, headers=auth(owner))
    assert unknown.status_code == 404
    yearly_payg = await client.put(
        url, json={"plan": "payg", "billing": "yearly"}, headers=auth(owner)
    )
    assert yearly_payg.status_code == 422


async def test_only_people_who_manage_the_business_may_ask(client: AsyncClient) -> None:
    owner, marketer = new_sub(), new_sub()
    org = await new_org(client, owner)
    created = await invite(client, org["id"], owner, email_of(marketer), "marketer")
    assert created.status_code == 201, created.text
    assert (await accept(client, marketer, link(org["id"], created))).status_code == 200
    base = f"/api/v1/orgs/{org['id']}/plan"
    # Anyone in the business may see the plans; only managers may ask.
    assert (await client.get(f"{base}/choices", headers=auth(marketer))).status_code == 200
    r = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(marketer))
    assert r.status_code == 403
    # Another business cannot see or touch this one's.
    stranger = new_sub()
    await new_org(client, stranger)
    assert (await client.get(f"{base}/choices", headers=auth(stranger))).status_code in (403, 404)
    r = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(stranger))
    assert r.status_code in (403, 404)


async def test_people_limited_to_some_brands_may_not_ask(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """t2-10: the plan is the whole business's, as its currency and country are."""
    owner = new_sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brand = (await client.get(f"/api/v1/orgs/{org_id}/brands", headers=auth(owner))).json()[0]
    limited, _ = await add_member(test_db, org_id, owner_id, "admin", [UUID(brand["id"])])
    everywhere, _ = await add_member(test_db, org_id, owner_id, "admin")
    base = f"/api/v1/orgs/{org_id}/plan"
    r = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(limited))
    assert (r.status_code, r.json()["code"]) == (403, "all_brands_required")
    r = await client.delete(f"{base}/request", headers=auth(limited))
    assert (r.status_code, r.json()["code"]) == (403, "all_brands_required")
    assert (await client.get(f"{base}/choices", headers=auth(limited))).status_code == 200
    r = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(everywhere))
    assert r.status_code == 200, r.text


async def test_the_operator_sees_the_ask_and_setting_the_plan_closes_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    growth_key = await sync_prices(client)
    owner = new_sub()
    org = await new_org(client, owner)
    other = await new_org(client, new_sub())
    base = f"/api/v1/orgs/{org['id']}/plan"
    asked = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(owner))
    assert asked.status_code == 200, asked.text

    listed = (await client.get("/admin/v1/tenants", headers=admin_auth(ADMIN))).json()
    mine = next(t for t in listed if t["id"] == org["id"])
    assert mine["plan_request"]["plan"] == "growth"
    assert mine["plan_request"]["name"] == "Growth"
    assert mine["plan_request"]["catalogue_key"] == growth_key
    assert next(t for t in listed if t["id"] == other["id"])["plan_request"] is None
    detail = (await client.get(f"/admin/v1/tenants/{org['id']}", headers=admin_auth(ADMIN))).json()
    assert detail["tenant"]["plan_request"]["billing"] == "monthly"

    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan",
        json={"plan_key": growth_key, "reason": "Asked on Plan & usage"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    choices = (await client.get(f"{base}/choices", headers=auth(owner))).json()
    assert choices["request"] is None
    assert next(p for p in choices["plans"] if p["key"] == "growth")["current"] is True
    # On Growth already: asking for it again is refused.
    same = await client.put(f"{base}/request", json={"plan": "growth"}, headers=auth(owner))
    assert same.status_code == 409
    (set_event,) = await events(test_db, org["id"], "org.plan_set")
    assert set_event.data["request"] == asked.json()["id"]


async def test_the_operator_can_decline_an_ask_and_set_a_listed_plan_not_yet_in_the_catalogue(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}/plan"
    decline = f"/admin/v1/tenants/{org['id']}/plan-request/decline"
    # Pay as you go has no monthly fee: the operator is told billing means nothing for it.
    assert (
        await client.put(f"{base}/request", json={"plan": "payg"}, headers=auth(owner))
    ).status_code == 200
    detail = (await client.get(f"/admin/v1/tenants/{org['id']}", headers=admin_auth(ADMIN))).json()
    assert detail["tenant"]["plan_request"]["has_fee"] is False

    # The back office offers every plan a business can ask for.
    prices = price_list.load()
    listed = (await client.get("/admin/v1/price-list", headers=admin_auth(ADMIN))).json()
    assert [p["plan"] for p in listed] == [p.key for p in prices.plans]
    assert listed[0]["catalogue_key"] == prices.catalogue_key(prices.plans[0])

    # Members cannot close it from the operator's side; a reason is needed.
    assert (
        await client.post(decline, json={"reason": "No"}, headers=admin_auth(ADMIN))
    ).status_code == 422
    assert (
        await client.post(decline, json={"reason": "Talked"}, headers=auth(owner))
    ).status_code in (401, 403)
    r = await client.post(
        decline, json={"reason": "Talked, staying put"}, headers=admin_auth(ADMIN)
    )
    assert r.status_code == 204, r.text
    choices = (await client.get(f"{base}/choices", headers=auth(owner))).json()
    assert choices["request"] is None
    # The business is told it was declined, and why.
    assert (choices["declined"]["plan"], choices["declined"]["reason"]) == (
        "payg",
        "Talked, staying put",
    )
    # Another business sees nothing of it.
    other = new_sub()
    elsewhere = await new_org(client, other)
    assert (
        await client.get(f"/api/v1/orgs/{elsewhere['id']}/plan/choices", headers=auth(other))
    ).json()["declined"] is None
    (declined,) = await events(test_db, org["id"], "org.plan_request_declined")
    assert declined.data["reason"] == "Talked, staying put"
    assert declined.data["plan"] == "payg"
    assert (
        await client.post(decline, json={"reason": "Again"}, headers=admin_auth(ADMIN))
    ).status_code == 404

    # A price-list plan is set even before plans-sync added it (it is added then).
    starter = prices.catalogue_key(prices.plan("starter"))
    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan",
        json={"plan_key": starter, "reason": "Asked by phone"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 200, r.text
    assert (await client.get(base, headers=auth(owner))).json()["key"] == starter
    listed = (await client.get("/admin/v1/price-list", headers=admin_auth(ADMIN))).json()
    assert next(p for p in listed if p["plan"] == "starter")["in_catalogue"] is True
    # A key in no price list is still refused.
    r = await client.put(
        f"/admin/v1/tenants/{org['id']}/plan",
        json={"plan_key": "platinum_v9", "reason": "Nope"},
        headers=admin_auth(ADMIN),
    )
    assert r.status_code == 404
