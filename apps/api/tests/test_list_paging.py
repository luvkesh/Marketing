"""Long lists come a page at a time and say how many there are (speed hunt 3, t1)."""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import (
    add_member,
    auth,
    first_brand,
    make_client,
    new_org,
    new_sub,
    set_level,
    user_id_of,
)
from tests.test_api_governance import Org
from tests.test_approvals import ask
from tests.test_calendar import Team, team
from tests.test_content_briefs import entry
from tests.test_reviews import synced
from tests.test_tracked_links import link

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def _brand(client: AsyncClient) -> tuple[str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    return owner, f"/api/v1/orgs/{org['id']}/brands/{brand}"


async def test_products_page_search_and_count(client: AsyncClient) -> None:
    owner, base = await _brand(client)
    h = auth(owner)
    for sku, name in [("A-1", "Goa 3N"), ("B-2", "Kerala 5N"), ("C-3", "Goa 5N"), ("D_4", "Delhi")]:
        r = await client.post(
            f"{base}/products", json={"sku": sku, "name": name, "currency": "INR"}, headers=h
        )
        assert r.status_code == 201
    kerala = (await client.get(f"{base}/products?q=kerala", headers=h)).json()[0]
    r = await client.patch(
        f"{base}/products/{kerala['id']}", json={"status": "archived"}, headers=h
    )
    assert r.status_code == 200

    page = (await client.get(f"{base}/products?limit=2&offset=1", headers=h)).json()
    assert [p["sku"] for p in page] == ["B-2", "C-3"]
    active = (await client.get(f"{base}/products?status=active", headers=h)).json()
    assert [p["sku"] for p in active] == ["A-1", "C-3", "D_4"]
    assert (await client.get(f"{base}/products/count?status=active", headers=h)).json() == {
        "count": 3
    }
    assert (await client.get(f"{base}/products/count", headers=h)).json() == {"count": 4}
    # The search reads the name and the code; LIKE wildcards in it are taken literally.
    goa = (await client.get(f"{base}/products?q=goa", headers=h)).json()
    assert [p["sku"] for p in goa] == ["A-1", "C-3"]
    assert [p["sku"] for p in (await client.get(f"{base}/products?q=d_", headers=h)).json()] == [
        "D_4"
    ]
    assert (await client.get(f"{base}/products/count?q=_", headers=h)).json() == {"count": 1}
    assert (await client.get(f"{base}/products/count?q=goa", headers=h)).json() == {"count": 2}
    assert (await client.get(f"{base}/products?limit=501", headers=h)).status_code == 422
    assert (await client.get(f"{base}/products?status=gone", headers=h)).status_code == 422


async def test_products_count_is_isolated(client: AsyncClient) -> None:
    owner_a, base_a = await _brand(client)
    owner_b, base_b = await _brand(client)
    r = await client.post(
        f"{base_a}/products",
        json={"sku": "A", "name": "Goa", "currency": "INR"},
        headers=auth(owner_a),
    )
    assert r.status_code == 201
    assert (await client.get(f"{base_b}/products/count", headers=auth(owner_b))).json() == {
        "count": 0
    }
    assert (await client.get(f"{base_b}/products?q=goa", headers=auth(owner_b))).json() == []
    # Another organisation's brand is not found, for the list and for the count.
    for path in ("/products/count", "/products?q=goa"):
        assert (await client.get(f"{base_a}{path}", headers=auth(owner_b))).status_code == 404


@pytest.fixture
async def s3_client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def _paged(t: Team, path: str, n: int, query: str = "") -> None:
    """``path`` lists ``n`` rows: ``/count`` says so, and two pages give them all once."""
    sep = "&" if query else "?"
    everything = (await t.call("viewer", "GET", f"{path}{query}{sep}limit=200")).json()
    assert len(everything) == n
    assert (await t.made("viewer", "GET", f"{path}/count{query}", None)) == {"count": n}
    half = max(1, n // 2)
    first = (await t.call("viewer", "GET", f"{path}{query}{sep}limit={half}")).json()
    rest = (await t.call("viewer", "GET", f"{path}{query}{sep}limit=200&offset={half}")).json()
    assert [r["id"] for r in [*first, *rest]] == [r["id"] for r in everything]


async def test_links_ideas_briefs_and_reviews_page_and_count(
    s3_client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(s3_client, test_db)
    for i in range(3):
        await t.made("marketer", "POST", "/tracked-links", link(name=f"Link {i}"))
        await t.made("marketer", "POST", "/opportunities", {"topic": f"Idea {i}"})
        e = await entry(t, topic=f"Entry {i}")
        await t.made("marketer", "POST", "/briefs", {"calendar_entry_id": e["id"]})
    await synced(t, "simulated_google_play", f"com.example.{uuid4().hex[:6]}")
    reviews = (await t.call("viewer", "GET", "/reviews?limit=200")).json()
    assert reviews
    await _paged(t, "/tracked-links", 3)
    await _paged(t, "/opportunities", 3)
    await _paged(t, "/briefs", 3)
    await _paged(t, "/reviews", len(reviews))
    await _paged(t, "/creators", 0)
    flagged = (await t.call("viewer", "GET", "/reviews?flag=complaint")).json()
    count = await t.made("viewer", "GET", "/reviews/count?flag=complaint", None)
    assert count == {"count": len(flagged)}

    # Another organisation counts none of them, and cannot ask for this brand's counts.
    other = await team(s3_client, test_db)
    for path in ("/tracked-links", "/opportunities", "/briefs", "/reviews", "/creators"):
        assert (await other.made("viewer", "GET", f"{path}/count", None)) == {"count": 0}
        r = await t.client.get(f"{t.base}{path}/count", headers=auth(other.subs["owner"]))
        assert r.status_code in (403, 404)


async def test_approvals_and_alerts_page_and_count(client: AsyncClient, test_db: DbHandles) -> None:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    org = Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        await set_level(session, org.ctx(), 3, department="organic_social")
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    for i in range(3):
        await ask(test_db, org, key=f"a-{i}")
    base = f"/api/v1/orgs/{org.org_id}/brands/{org.brand_id}"
    h = auth(owner)
    listed = (await client.get(f"{base}/approvals?status=pending", headers=h)).json()
    assert len(listed) == 3
    assert (await client.get(f"{base}/approvals/count?status=pending", headers=h)).json() == {
        "count": 3
    }
    assert (await client.get(f"{base}/approvals/count?status=expired", headers=h)).json() == {
        "count": 0
    }
    page = (await client.get(f"{base}/approvals?limit=2&offset=2", headers=h)).json()
    assert [a["id"] for a in page] == [listed[2]["id"]]

    alerts = f"/api/v1/orgs/{org.org_id}/alerts"
    mine = (await client.get(alerts, headers=auth(approver))).json()
    assert (mine["unread"], mine["total"], len(mine["alerts"])) == (3, 3, 3)
    later = (await client.get(f"{alerts}?limit=2&offset=2", headers=auth(approver))).json()
    assert (later["total"], [a["id"] for a in later["alerts"]]) == (3, [mine["alerts"][2]["id"]])
    # Someone else's alerts are not counted, and another organisation's brand is not found.
    assert (await client.get(alerts, headers=h)).json()["total"] == 0
    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(f"{base}/approvals/count", headers=auth(stranger))
    assert r.status_code in (403, 404)
