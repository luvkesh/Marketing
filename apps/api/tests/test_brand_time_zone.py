"""A brand's time zone and language: change (audited, brand.manage), validation, isolation."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, user_id_of
from tests.helpers import new_sub as _sub

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def test_owner_changes_the_time_zone_with_an_audit_event(client: AsyncClient) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    url = f"/api/v1/orgs/{org['id']}/brands/{brand}"
    assert (await client.get(url, headers=auth(owner))).json()["timezone"] == "Asia/Kolkata"

    changed = await client.patch(url, json={"timezone": "Europe/London"}, headers=auth(owner))
    assert changed.status_code == 200, changed.text
    assert changed.json()["timezone"] == "Europe/London"
    assert changed.json()["default_language"] == "en-IN"
    assert (await client.get(url, headers=auth(owner))).json()["timezone"] == "Europe/London"

    changed = await client.patch(url, json={"default_language": "en-GB"}, headers=auth(owner))
    assert changed.status_code == 200, changed.text
    assert changed.json()["timezone"] == "Europe/London"
    assert changed.json()["default_language"] == "en-GB"

    events = (await client.get(f"/api/v1/orgs/{org['id']}/audit", headers=auth(owner))).json()[
        "items"
    ]
    updates = [e for e in events if e["action"] == "brand.updated"]
    assert {"before": {"timezone": "Asia/Kolkata"}, "after": {"timezone": "Europe/London"}} in [
        u["data"] for u in updates
    ]

    # Saving the same value again changes nothing and records nothing.
    again = await client.patch(url, json={"timezone": "Europe/London"}, headers=auth(owner))
    assert again.status_code == 200
    events = (await client.get(f"/api/v1/orgs/{org['id']}/audit", headers=auth(owner))).json()[
        "items"
    ]
    assert len([e for e in events if e["action"] == "brand.updated"]) == len(updates)


@pytest.mark.parametrize(
    "body",
    [{"timezone": "Mars/Olympus"}, {"timezone": ""}, {"timezone": None}, {"default_language": "x"}],
)
async def test_bad_values_are_refused(client: AsyncClient, body: dict[str, object]) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    resp = await client.patch(
        f"/api/v1/orgs/{org['id']}/brands/{brand}", json=body, headers=auth(owner)
    )
    assert resp.status_code == 422


async def test_not_changed_by_a_marketer_another_brand_or_another_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    brand = await first_brand(client, owner, org["id"])
    url = f"/api/v1/orgs/{org_id}/brands/{brand}"
    owner_id = await user_id_of(client, owner)
    body = {"timezone": "America/New_York"}

    marketer, _ = await add_member(test_db, org_id, owner_id, "marketer", None)
    assert (await client.patch(url, json=body, headers=auth(marketer))).status_code == 403

    # An admin limited to another brand cannot reach this one.
    other = await client.post(
        f"/api/v1/orgs/{org_id}/brands", json={"name": "Second"}, headers=auth(owner)
    )
    assert other.status_code == 201, other.text
    limited, _ = await add_member(test_db, org_id, owner_id, "admin", [UUID(other.json()["id"])])
    assert (await client.patch(url, json=body, headers=auth(limited))).status_code in (403, 404)

    stranger = _sub()
    stranger_org = await new_org(client, stranger)
    assert (await client.patch(url, json=body, headers=auth(stranger))).status_code in (403, 404)
    # Nor through the stranger's own organization's path.
    resp = await client.patch(
        f"/api/v1/orgs/{stranger_org['id']}/brands/{brand}", json=body, headers=auth(stranger)
    )
    assert resp.status_code == 404

    assert (await client.get(url, headers=auth(owner))).json()["timezone"] == "Asia/Kolkata"
