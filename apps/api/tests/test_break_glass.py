"""The emergency stop (backlog 2.4.2, break-glass): any member pauses the whole organization
after confirming a second factor; releasing it stays with people who manage governance."""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub
from tests.test_api_governance import Org, publish, submit
from tests.test_connector_sync import make_org

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def stop_url(org: Org) -> str:
    return f"{org.base}/governance/pauses/break-glass"


async def active(client: AsyncClient, org: Org) -> list[dict[str, str]]:
    r = await client.get(f"{org.base}/governance/pauses", headers=auth(org.owner))
    return list(r.json()["pauses"])


async def test_any_member_stops_everything_after_a_second_factor(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    viewer, _ = await add_member(test_db, org.org_id, org.owner_id, "viewer", [org.brand_id])
    body = {"reason": "Agent posting the wrong prices"}

    refused = await client.post(stop_url(org), json=body, headers=auth(viewer))
    assert refused.status_code == 401
    assert refused.json()["detail"]["action"] == "governance.break_glass"
    assert await active(client, org) == []

    stopped = await client.post(stop_url(org), json=body, headers=auth(viewer, mfa=True))
    assert stopped.status_code == 201, stopped.text
    assert (stopped.json()["scope_type"], stopped.json()["reason"]) == (
        "org",
        "Agent posting the wrong prices",
    )
    assert [p["id"] for p in await active(client, org)] == [stopped.json()["id"]]
    denied = await submit(test_db, org, publish(org, "after-stop"))
    assert denied.request.decision == "deny"

    # Again while paused: the same pause, recorded as another use.
    again = await client.post(stop_url(org), json=body, headers=auth(org.owner, mfa=True))
    assert (again.status_code, again.json()["id"]) == (200, stopped.json()["id"])
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        uses = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "governance.break_glass")
                .order_by(AuditEvent.seq)
            )
        )
    assert [(u.data["role"], u.data["created"]) for u in uses] == [
        ("viewer", True),
        ("owner", False),
    ]

    # The viewer cannot release it; an owner can, with a second factor.
    release = f"{org.base}/governance/pauses/{stopped.json()['id']}/release"
    assert (await client.post(release, json={}, headers=auth(viewer, mfa=True))).status_code == 403
    released = await client.post(release, json={}, headers=auth(org.owner, mfa=True))
    assert released.status_code == 200, released.text


async def test_the_stop_is_for_members_and_needs_a_reason(client: AsyncClient, org: Org) -> None:
    short = await client.post(stop_url(org), json={"reason": "x"}, headers=auth(org.owner))
    assert short.status_code == 422
    stranger = new_sub()
    await new_org(client, stranger)
    outsider = await client.post(
        stop_url(org), json={"reason": "not mine"}, headers=auth(stranger, mfa=True)
    )
    assert outsider.status_code == 404
    anonymous = await client.post(stop_url(org), json={"reason": "who"})
    assert anonymous.status_code == 401
    assert await active(client, org) == []
