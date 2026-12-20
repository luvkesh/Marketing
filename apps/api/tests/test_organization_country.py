"""The organization's country: default, change (audited, owners and admins), isolation."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, user_id_of
from tests.helpers import new_sub as _sub

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def test_country_defaults_to_india_and_changes_with_an_audit_event(
    client: AsyncClient,
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}"
    assert org["country"] == "IN"

    changed = await client.patch(base, json={"country": "AE"}, headers=auth(owner))
    assert changed.status_code == 200
    assert changed.json()["country"] == "AE"
    assert (await client.get(base, headers=auth(owner))).json()["country"] == "AE"

    events = (await client.get(f"{base}/audit", headers=auth(owner))).json()["items"]
    update = [e for e in events if e["action"] == "organization.updated"][-1]
    assert update["data"] == {"before": {"country": "IN"}, "after": {"country": "AE"}}


@pytest.mark.parametrize("bad", ["in", "IND", "1N", ""])
async def test_country_must_be_a_two_letter_code(client: AsyncClient, bad: str) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    resp = await client.patch(
        f"/api/v1/orgs/{org['id']}", json={"country": bad}, headers=auth(owner)
    )
    assert resp.status_code == 422


async def test_country_is_not_changed_by_a_marketer_or_another_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    marketer, _ = await add_member(
        test_db, org_id, await user_id_of(client, owner), "marketer", None
    )
    base = f"/api/v1/orgs/{org_id}"
    resp = await client.patch(base, json={"country": "US"}, headers=auth(marketer))
    assert resp.status_code == 403

    stranger = _sub()
    await new_org(client, stranger)
    resp = await client.patch(base, json={"country": "US"}, headers=auth(stranger))
    assert resp.status_code in (403, 404)
    assert (await client.get(base, headers=auth(owner))).json()["country"] == "IN"
