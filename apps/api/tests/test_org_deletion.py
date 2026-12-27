"""Scheduling an organization's deletion (backlog 1.7.2): owners only, with the name typed
and a recent second factor; the organization is paused at once and the purge is 30 days out
unless an owner cancels."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.data_rights import deletion
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def owner_org(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    return owner, org["id"], org["name"]


async def schedule(
    client: AsyncClient, org_id: str, sub: str, name: str, *, mfa: bool = True, **extra: Any
) -> httpx.Response:
    return await client.post(
        f"/api/v1/orgs/{org_id}/deletion",
        json={"confirm_name": name, **extra},
        headers=auth(sub, mfa=mfa),
    )


async def scheduled(client: AsyncClient, org_id: str, sub: str) -> Any:
    got = await client.get(f"/api/v1/orgs/{org_id}/deletion", headers=auth(sub))
    assert got.status_code == 200, got.text
    return got.json()


async def org_pauses(client: AsyncClient, org_id: str, sub: str) -> list[dict[str, Any]]:
    got = await client.get(f"/api/v1/orgs/{org_id}/governance/pauses", headers=auth(sub))
    assert got.status_code == 200, got.text
    return [p for p in got.json()["pauses"] if p["scope_type"] == "org"]


async def test_an_owner_schedules_the_deletion_and_the_organization_pauses(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, name = await owner_org(client)
    viewer, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "viewer")
    assert await scheduled(client, org_id, viewer) is None
    assert await org_pauses(client, org_id, owner) == []

    before = datetime.now(UTC)
    # Spaces around the name and letter case are forgiven.
    made = await schedule(client, org_id, owner, f"  {name.upper()} ", reason="Closing down")
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["status"], body["reason"]) == ("scheduled", "Closing down")
    assert body["requested_by_email"] == f"{owner}@example.test"
    assert body["requested_by_name"] is None
    purge_after = datetime.fromisoformat(body["purge_after"])
    assert before + timedelta(days=30) <= purge_after <= datetime.now(UTC) + timedelta(days=30)

    # Every member sees it, and the whole organization is paused.
    assert (await scheduled(client, org_id, viewer))["id"] == body["id"]
    # Named by the name the owner gave themselves, once they have one (r1-02).
    named = await client.patch("/api/v1/me", json={"name": "Ravi Owner"}, headers=auth(owner))
    assert named.status_code == 200, named.text
    assert (await scheduled(client, org_id, viewer))["requested_by_name"] == "Ravi Owner"
    pauses = await org_pauses(client, org_id, viewer)
    assert [p["reason"] for p in pauses] == [deletion.PAUSE_REASON]

    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = (
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(body["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
        events = (
            await session.scalars(
                select(OutboxEvent.event_type).where(OutboxEvent.entity_id == UUID(body["id"]))
            )
        ).all()
    assert actions == ["org.deletion_scheduled"]
    assert events == ["org.deletion_scheduled"]

    again = await schedule(client, org_id, owner, name)
    assert (again.status_code, again.json()["code"]) == (409, "deletion_scheduled")


async def test_only_owners_with_the_name_and_a_second_factor_schedule_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, name = await owner_org(client)
    admin, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "admin")
    assert (await schedule(client, org_id, admin, name)).status_code == 403

    wrong = await schedule(client, org_id, owner, f"{name} Ltd")
    assert (wrong.status_code, wrong.json()["code"]) == (422, "confirmation_mismatch")
    blank = await schedule(client, org_id, owner, "")
    assert blank.status_code == 422

    no_mfa = await schedule(client, org_id, owner, name, mfa=False)
    assert no_mfa.status_code == 401
    assert no_mfa.json()["code"] == "insufficient_user_authentication"
    # Rolled back: nothing scheduled and nothing paused.
    assert await scheduled(client, org_id, owner) is None
    assert await org_pauses(client, org_id, owner) == []

    # Another organization's owner can neither see nor schedule it.
    stranger, _, _ = await owner_org(client)
    seen = await client.get(f"/api/v1/orgs/{org_id}/deletion", headers=auth(stranger))
    assert seen.status_code in (403, 404)
    assert (await schedule(client, org_id, stranger, name)).status_code in (403, 404)


async def test_an_owner_cancels_and_the_pause_stays_until_released(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, name = await owner_org(client)
    admin, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "admin")
    made = (await schedule(client, org_id, owner, name)).json()

    refused = await client.post(f"/api/v1/orgs/{org_id}/deletion/cancel", headers=auth(admin))
    assert refused.status_code == 403
    # Cancelling only makes things safer: no second factor needed.
    kept = await client.post(f"/api/v1/orgs/{org_id}/deletion/cancel", headers=auth(owner))
    assert kept.status_code == 200, kept.text
    assert (kept.json()["id"], kept.json()["status"]) == (made["id"], "cancelled")
    assert await scheduled(client, org_id, owner) is None
    # Work does not restart by itself: the pause is released like any other.
    assert len(await org_pauses(client, org_id, owner)) == 1

    gone = await client.post(f"/api/v1/orgs/{org_id}/deletion/cancel", headers=auth(owner))
    assert (gone.status_code, gone.json()["code"]) == (404, "no_deletion")

    # It can be scheduled again; the organization is still paused by the same switch.
    again = await schedule(client, org_id, owner, name)
    assert again.status_code == 201
    assert again.json()["id"] != made["id"]
    assert len(await org_pauses(client, org_id, owner)) == 1

    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = (
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(made["id"]))
                .order_by(AuditEvent.seq)
            )
        ).all()
    assert actions == ["org.deletion_scheduled", "org.deletion_cancelled"]


async def test_the_deletion_pause_cannot_be_lifted_until_the_deletion_is_cancelled(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, name = await owner_org(client)
    admin, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "admin")
    assert (await schedule(client, org_id, owner, name)).status_code == 201
    [held] = await org_pauses(client, org_id, owner)

    async def lift(sub: str) -> httpx.Response:
        return await client.post(
            f"/api/v1/orgs/{org_id}/governance/pauses/{held['id']}/release",
            json={"reason": "back to work"},
            headers=auth(sub, mfa=True),
        )

    # Neither an admin nor the Super Admin lifts it while the deletion is open.
    for sub in (admin, owner):
        refused = await lift(sub)
        assert (refused.status_code, refused.json()["code"]) == (409, "deletion_pause")
    assert len(await org_pauses(client, org_id, owner)) == 1

    # Once the deletion is cancelled the pause is lifted like any other.
    cancelled = await client.post(f"/api/v1/orgs/{org_id}/deletion/cancel", headers=auth(owner))
    assert cancelled.status_code == 200
    lifted = await lift(admin)
    assert lifted.status_code == 200, lifted.text
    assert await org_pauses(client, org_id, owner) == []
