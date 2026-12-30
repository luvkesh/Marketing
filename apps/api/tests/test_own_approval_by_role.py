"""Who may approve their own content follows their role (ADR-047, owner 2026-12-30): a Super
Admin may, a role with the approve right may unless the business asks for a second person,
and a role that may only ask never does. Always with the tick, recorded as self-approved."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_calendar import Team, problem, team
from tests.test_content_briefs import entry, move, ready

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    made = await team(client, test_db)
    owner_id = await user_id_of(client, made.subs["owner"])
    made.subs["admin"], _ = await add_member(test_db, UUID(made.org), owner_id, "admin")
    return made


async def approve_own(t: Team, who: str, b: dict[str, Any]) -> Any:
    return await t.call(
        who, "POST", f"/briefs/{b['id']}/status", {"status": "approved", "self_approve": True}
    )


async def second_approver(t: Team, required: bool, *, mfa: bool = True) -> Any:
    return await t.client.put(
        f"/api/v1/orgs/{t.org}/second-approver",
        json={"required": required},
        headers=auth(t.subs["owner"], mfa=mfa),
    )


async def test_a_super_admin_approves_their_own_content_with_the_tick(t: Team) -> None:
    turned_on = await second_approver(t, True)
    assert turned_on.status_code == 200, turned_on.text
    assert turned_on.json()["second_approver"] is True
    mine = await ready(t, await entry(t), "owner")
    shown = (await t.call("owner", "GET", f"/briefs/{mine['id']}")).json()
    assert shown["you_may_self_approve"] is True
    # Even a Super Admin ticks that it is their own.
    plain = await move(t, "owner", mine, "approved")
    assert problem(plain) == (403, "creator_cannot_approve")
    assert plain.json()["detail"] == {"only_approver": True}
    done = await approve_own(t, "owner", mine)
    assert done.status_code == 200, done.text
    assert done.json()["self_approved"] is True


async def test_an_approver_role_follows_the_business_setting(t: Team) -> None:
    first = await ready(t, await entry(t), "admin")
    # The business does not ask for a second person: the admin's role approves.
    assert (await t.call("admin", "GET", f"/briefs/{first['id']}")).json()[
        "you_may_self_approve"
    ] is True
    done = await approve_own(t, "admin", first)
    assert done.status_code == 200, done.text
    assert done.json()["self_approved"] is True

    assert (await second_approver(t, True)).status_code == 200
    second = await ready(t, await entry(t, topic="Winter treks"), "admin")
    assert problem(await approve_own(t, "admin", second)) == (403, "other_approver_exists")
    assert (await t.call("admin", "GET", f"/briefs/{second['id']}")).json()[
        "you_may_self_approve"
    ] is False
    # Someone else decides it.
    assert (await move(t, "approver", second, "approved")).status_code == 200


async def test_a_role_that_may_only_ask_never_approves(t: Team) -> None:
    mine = await ready(t, await entry(t), "marketer")
    assert (await t.call("marketer", "GET", f"/briefs/{mine['id']}")).json()[
        "you_may_self_approve"
    ] is False
    assert (await approve_own(t, "marketer", mine)).status_code == 403


async def test_who_may_change_the_setting_and_turning_it_off_asks_for_a_code(
    t: Team, test_db: DbHandles
) -> None:
    for who in ("marketer", "approver", "viewer"):
        r = await t.client.put(
            f"/api/v1/orgs/{t.org}/second-approver",
            json={"required": True},
            headers=auth(t.subs[who]),
        )
        assert r.status_code == 403, (who, r.text)
    # Turning it on tightens a rule: no code needed.
    assert (await second_approver(t, True, mfa=False)).status_code == 200
    assert (await second_approver(t, True, mfa=False)).status_code == 200
    refused = await second_approver(t, False, mfa=False)
    assert (refused.status_code, refused.json()["code"]) == (
        401,
        "insufficient_user_authentication",
    )
    off = await second_approver(t, False)
    assert (off.status_code, off.json()["second_approver"]) == (200, False)
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        events = list(
            await s.scalars(
                select(AuditEvent.data)
                .where(AuditEvent.action == "organization.second_approver_set")
                .order_by(AuditEvent.seq)
            )
        )
    # Setting it to what it already is records nothing.
    assert events == [{"before": False, "after": True}, {"before": True, "after": False}]
