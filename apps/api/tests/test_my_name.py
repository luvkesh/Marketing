"""A person's own name (Preferences): shown to teammates on Team instead of only an email."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub, token


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def test_a_person_names_themselves_and_teammates_see_it(client: AsyncClient) -> None:
    sub = new_sub()
    org = await new_org(client, sub)
    assert (await client.get("/api/v1/me", headers=auth(sub))).json()["name"] is None

    saved = await client.patch("/api/v1/me", json={"name": "  Priya   Sharma "}, headers=auth(sub))
    assert saved.status_code == 200, saved.text
    assert saved.json()["name"] == "Priya Sharma"
    members = (await client.get(f"/api/v1/orgs/{org['id']}/members", headers=auth(sub))).json()
    assert [m["name"] for m in members] == ["Priya Sharma"]

    # The change is in the organization's activity history.
    events = (await client.get(f"/api/v1/orgs/{org['id']}/audit", headers=auth(sub))).json()
    changed = [e for e in events["items"] if e["action"] == "user.name_changed"]
    assert len(changed) == 1
    assert changed[0]["data"] == {"before": {"name": None}, "after": {"name": "Priya Sharma"}}

    # A later sign-in whose token carries another name does not undo the person's choice.
    signed = {"Authorization": f"Bearer {token(sub, name='P. S.')}"}
    assert (await client.get("/api/v1/me", headers=signed)).json()["name"] == "Priya Sharma"

    # Blank clears it; too long is refused in plain words.
    cleared = await client.patch("/api/v1/me", json={"name": "   "}, headers=auth(sub))
    assert cleared.json()["name"] is None
    long = await client.patch("/api/v1/me", json={"name": "x" * 81}, headers=auth(sub))
    assert long.status_code == 422
    assert "80 characters" in long.json()["detail"]


async def test_a_sign_in_name_fills_an_empty_name(client: AsyncClient) -> None:
    sub = new_sub()
    signed = {"Authorization": f"Bearer {token(sub, name='Arjun Rao')}"}
    assert (await client.get("/api/v1/me", headers=signed)).json()["name"] == "Arjun Rao"


async def test_one_person_cannot_name_another(client: AsyncClient) -> None:
    a, b = new_sub(), new_sub()
    await new_org(client, a)
    await new_org(client, b)
    await client.patch("/api/v1/me", json={"name": "Asha"}, headers=auth(a))
    assert (await client.get("/api/v1/me", headers=auth(b))).json()["name"] is None
