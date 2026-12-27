"""Alerts (growth backlog G.7.2): an approval waiting alerts everyone who may decide it who
can see the brand, never whoever asked; one approval alerts a person once; a person reads
and marks only their own alerts, and other organizations see none."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.alerts import service as alerts
from mos.core.db import tenant_session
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
from tests.test_approvals import approval_of, ask

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient, test_db: DbHandles) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    org = Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, 3, department="organic_social")
    return org


async def listed(client: AsyncClient, org: Org, sub: str) -> dict[str, Any]:
    r = await client.get(f"/api/v1/orgs/{org.org_id}/alerts", headers=auth(sub))
    assert r.status_code == 200, r.text
    out: dict[str, object] = r.json()
    return out


async def test_an_approval_alerts_the_people_who_may_decide_it(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    other_brand, _ = await add_member(test_db, org.org_id, org.owner_id, "approver", [uuid4()])
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer")

    request = await ask(test_db, org)
    mine = await listed(client, org, approver)
    assert mine["unread"] == 1
    (alert,) = mine["alerts"]
    assert alert["kind"] == "approval_waiting"
    assert alert["link_path"] == f"/o/{org.org_id}/b/{org.brand_id}/approvals"
    assert alert["body"] == "Waiting for your decision: Publish content."
    # Not the person who asked, not someone who cannot decide, not another brand's approver.
    for sub in (org.owner, viewer, other_brand):
        assert (await listed(client, org, sub))["alerts"] == []

    # The same approval alerts once.
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        again = await alerts.notify_permission(
            session,
            org.ctx(),
            "approvals.decide",
            kind="approval_waiting",
            title="again",
            body="again",
            link_path="/",
            brand_id=org.brand_id,
            source_key=f"approval:{(await approval_of(test_db, org, request)).id}",
        )
    assert again == 0

    # Only its person can mark it read.
    path = f"/api/v1/orgs/{org.org_id}/alerts/{alert['id']}/read"
    assert (await client.post(path, headers=auth(viewer))).status_code == 404
    done = await client.post(path, headers=auth(approver))
    assert done.status_code == 200, done.text
    assert done.json()["read_at"] is not None
    assert (await listed(client, org, approver))["unread"] == 0
    everything = await client.post(
        f"/api/v1/orgs/{org.org_id}/alerts/read-all", headers=auth(approver)
    )
    assert everything.json() == {"read": 0}


async def test_an_own_role_holding_the_permission_gets_the_alert(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """A member with the organization's own role is alerted when that role holds the
    permission, and not when it does not."""
    made = []
    for name, perms in (
        ("Reviewers", ["org.read", "brand.read", "approvals.decide"]),
        ("Readers", ["org.read", "brand.read"]),
    ):
        r = await client.post(
            f"/api/v1/orgs/{org.org_id}/roles",
            json={"name": name, "permissions": perms},
            headers=auth(org.owner, mfa=True),
        )
        assert r.status_code == 201, r.text
        made.append(UUID(r.json()["id"]))
    reviewer, _ = await add_member(
        test_db, org.org_id, org.owner_id, "custom", custom_role_id=made[0]
    )
    reader, _ = await add_member(
        test_db, org.org_id, org.owner_id, "custom", custom_role_id=made[1]
    )

    await ask(test_db, org)
    assert (await listed(client, org, reviewer))["unread"] == 1
    assert (await listed(client, org, reader))["alerts"] == []


async def test_other_organizations_never_see_an_alert(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    approver, _ = await add_member(test_db, org.org_id, org.owner_id, "approver")
    await ask(test_db, org)
    (alert,) = (await listed(client, org, approver))["alerts"]
    stranger = new_sub()
    theirs = await new_org(client, stranger)
    r = await client.get(f"/api/v1/orgs/{theirs['id']}/alerts", headers=auth(stranger))
    assert r.json() == {"unread": 0, "total": 0, "alerts": []}
    # Another organization's alert is not found, even by id, in either organization.
    for org_id in (theirs["id"], org.org_id):
        r = await client.post(
            f"/api/v1/orgs/{org_id}/alerts/{alert['id']}/read", headers=auth(stranger)
        )
        assert r.status_code in (403, 404)
