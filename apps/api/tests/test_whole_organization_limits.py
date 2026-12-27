"""What belongs to the whole organization needs access to every brand (owner decision
2026-12-20, SECURITY_AND_GOVERNANCE.md "Brand access of members"): someone limited to some
brands, whatever their role (an owner too), gets 403 ``all_brands_required`` on the
organization's export and deletion, organization-wide budgets, and the organization-wide
overspend alert and optimization thresholds. Their own brands' budgets stay theirs."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response

from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Org:
    def __init__(self, owner: str, org: dict[str, str], main: str, second: str) -> None:
        self.owner, self.id, self.name = owner, org["id"], org["name"]
        self.main, self.second = main, second
        self.base = f"/api/v1/orgs/{org['id']}"


async def two_brands(client: AsyncClient) -> Org:
    owner = new_sub()
    org = await new_org(client, owner)
    brands = f"/api/v1/orgs/{org['id']}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    made = await client.post(brands, json={"name": "Second"}, headers=auth(owner))
    assert made.status_code == 201, made.text
    return Org(owner, org, main, made.json()["id"])


async def member(
    client: AsyncClient, test_db: DbHandles, org: Org, role: str, brands: list[str] | None
) -> dict[str, str]:
    owner_id = await user_id_of(client, org.owner)
    sub, _ = await add_member(
        test_db,
        UUID(org.id),
        owner_id,
        role,
        [UUID(b) for b in brands] if brands is not None else None,
    )
    return auth(sub, mfa=True)


def refused(resp: Response) -> None:
    assert (resp.status_code, resp.json().get("code")) == (403, "all_brands_required"), resp.text


def budget(brand_id: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "name": "Budget",
        "brand_id": brand_id,
        "period": "month",
        "starts_on": "2027-01-01",
        "limit_minor": 10_000_000,
        "currency": "INR",
        **extra,
    }


async def test_a_brand_limited_owner_neither_exports_nor_deletes_the_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await two_brands(client)
    limited = await member(client, test_db, org, "owner", [org.second])
    owner = auth(org.owner, mfa=True)

    refused(await client.post(f"{org.base}/exports", headers=limited))
    made = await client.post(f"{org.base}/exports", headers=owner)
    assert made.status_code == 202, made.text
    refused(await client.post(f"{org.base}/exports/{made.json()['id']}/download", headers=limited))

    deletion = {"confirm_name": org.name}
    refused(await client.post(f"{org.base}/deletion", json=deletion, headers=limited))
    assert (await client.get(f"{org.base}/deletion", headers=owner)).json() is None
    scheduled = await client.post(f"{org.base}/deletion", json=deletion, headers=owner)
    assert scheduled.status_code == 201, scheduled.text
    refused(await client.post(f"{org.base}/deletion/cancel", headers=limited))
    cancelled = await client.post(f"{org.base}/deletion/cancel", headers=owner)
    assert cancelled.status_code == 200, cancelled.text


async def test_organization_wide_budgets_need_every_brand_and_brand_budgets_do_not(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await two_brands(client)
    limited_owner = await member(client, test_db, org, "owner", [org.second])
    limited_admin = await member(client, test_db, org, "admin", [org.second])
    owner = auth(org.owner, mfa=True)
    budgets = f"{org.base}/budgets"

    refused(await client.post(budgets, json=budget(), headers=limited_owner))
    whole = await client.post(budgets, json=budget(), headers=owner)
    assert whole.status_code == 201, whole.text
    whole_id, version = whole.json()["id"], whole.json()["version"]
    # Seen (it limits their brand too), but not changed nor retired.
    seen = await client.get(f"{budgets}/{whole_id}", headers=limited_admin)
    assert seen.status_code == 200, seen.text
    cut = {"version": version, "limit_minor": 1}
    refused(await client.patch(f"{budgets}/{whole_id}", json=cut, headers=limited_admin))
    refused(
        await client.post(
            f"{budgets}/{whole_id}/retire", json={"version": version}, headers=limited_owner
        )
    )
    after = (await client.get(f"{budgets}/{whole_id}", headers=owner)).json()
    assert (after["version"], after["limit_minor"], after["status"]) == (
        version,
        10_000_000,
        "active",
    )

    # Their own brand's budget: made, changed and retired as before.
    own = await client.post(budgets, json=budget(org.second), headers=limited_owner)
    assert own.status_code == 201, own.text
    own_id = own.json()["id"]
    changed = await client.patch(
        f"{budgets}/{own_id}", json={"version": 1, "limit_minor": 5_000_000}, headers=limited_admin
    )
    assert changed.status_code == 200, changed.text
    retired = await client.post(
        f"{budgets}/{own_id}/retire", json={"version": 2}, headers=limited_owner
    )
    assert retired.status_code == 200, retired.text
    # Another brand's budget stays out of reach.
    theirs = await client.post(budgets, json=budget(org.main), headers=limited_owner)
    assert theirs.status_code == 404, theirs.text

    # Someone with every brand changes the organization's budget.
    everywhere = await member(client, test_db, org, "admin", None)
    changed = await client.patch(f"{budgets}/{whole_id}", json=cut, headers=everywhere)
    assert changed.status_code == 200, changed.text


async def test_organization_wide_thresholds_need_every_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await two_brands(client)
    limited = await member(client, test_db, org, "admin", [org.second])
    everywhere = await member(client, test_db, org, "admin", None)
    spend = f"{org.base}/spend-alert-thresholds/INR"
    loud = {"amount_minor": 1_000_000_000, "percent": 1000}
    refused(await client.put(spend, json=loud, headers=limited))
    assert (await client.get(f"{org.base}/spend-alert-thresholds", headers=limited)).json()[
        "thresholds"
    ] == []
    assert (await client.put(spend, json=loud, headers=everywhere)).status_code == 200

    thresholds = f"{org.base}/optimization/thresholds"
    current = (await client.get(thresholds, headers=limited)).json()["thresholds"]
    body = {
        k: current[k]
        for k in ("min_impressions", "min_conversions", "min_clicks", "cooling_off_hours")
    }
    refused(await client.put(thresholds, json=body, headers=limited))
    assert (await client.put(thresholds, json=body, headers=everywhere)).status_code == 200
