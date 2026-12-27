"""Invitations to join an organization (backlog 1.2.5): invite → accept → role applied."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, text, update

from mos.audit.models import AuditEvent
from mos.iam.models import Invitation, Membership
from mos.iam.permissions import permissions_for
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, user_id_of
from tests.helpers import new_sub as _sub

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def email_of(sub: str) -> str:
    # tests.helpers.token signs every person in as <sub>@example.test.
    return f"{sub}@example.test"


async def invite(
    client: AsyncClient,
    org_id: str,
    by: str,
    email: str,
    role: str = "marketer",
    *,
    mfa: bool = False,
    **extra: Any,
) -> Response:
    return await client.post(
        f"/api/v1/orgs/{org_id}/invitations",
        json={"email": email, "role": role, **extra},
        headers=auth(by, mfa=mfa),
    )


def link(org_id: str, created: Response) -> dict[str, str]:
    body = created.json()
    return {
        "organization_id": org_id,
        "invitation_id": body["invitation"]["id"],
        "token": body["token"],
    }


async def accept(client: AsyncClient, sub: str, body: dict[str, str]) -> Response:
    return await client.post("/api/v1/invitations/accept", json=body, headers=auth(sub))


async def test_invite_accept_and_the_role_applies(client: AsyncClient, test_db: DbHandles) -> None:
    owner, invitee = _sub(), _sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}"

    # Addresses are compared without case.
    created = await invite(client, org["id"], owner, email_of(invitee).upper())
    assert created.status_code == 201, created.text
    invitation = created.json()["invitation"]
    assert invitation["email"] == email_of(invitee)
    assert (invitation["role"], invitation["status"]) == ("marketer", "pending")
    assert invitation["invited_by_email"] == email_of(owner)
    expires = datetime.fromisoformat(invitation["expires_at"])
    assert timedelta(days=6, hours=23) < expires - datetime.now(UTC) <= timedelta(days=7)
    listed = (await client.get(f"{base}/invitations", headers=auth(owner))).json()
    assert [i["id"] for i in listed] == [invitation["id"]]
    assert "token" not in listed[0]
    # Only a hash of the secret is stored.
    async with test_db.owner_engine.connect() as conn:
        stored = (
            await conn.execute(
                select(Invitation.token_hash).where(Invitation.id == invitation["id"])
            )
        ).scalar_one()
    assert created.json()["token"] not in stored

    # Not a member yet.
    assert (await client.get(base, headers=auth(invitee))).status_code == 404
    body = link(org["id"], created)
    preview = await client.post("/api/v1/invitations/preview", json=body, headers=auth(invitee))
    assert preview.status_code == 200, preview.text
    assert preview.json() | {"expires_at": None} == {
        "organization_id": org["id"],
        "organization_name": org["name"],
        "email": email_of(invitee),
        "role": "marketer",
        "brand_names": None,
        "invited_by_email": email_of(owner),
        "expires_at": None,
        "for_signed_in_person": True,
    }

    accepted = await accept(client, invitee, body)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json() == {
        "organization_id": org["id"],
        "organization_name": org["name"],
        "role": "marketer",
    }
    assert (await client.get(base, headers=auth(invitee))).status_code == 200
    members = (await client.get(f"{base}/members", headers=auth(owner))).json()
    assert {(m["email"], m["role"]) for m in members} == {
        (email_of(owner), "owner"),
        (email_of(invitee), "marketer"),
    }
    # The role applies: a marketer cannot manage members.
    assert (await invite(client, org["id"], invitee, "x@example.test")).status_code == 403
    assert (await client.get(f"{base}/invitations", headers=auth(owner))).json() == []

    # A link works once.
    again = await accept(client, invitee, body)
    assert (again.status_code, again.json()["code"]) == (409, "invitation_accepted")

    async with test_db.owner_engine.connect() as conn:
        actions = (
            await conn.execute(
                select(AuditEvent.action)
                .where(AuditEvent.organization_id == UUID(org["id"]))
                .order_by(AuditEvent.seq)
            )
        ).scalars()
        assert list(actions)[-3:] == [
            "invitation.created",
            "membership.created",
            "invitation.accepted",
        ]


async def test_only_the_invited_address_with_the_right_secret_can_accept(
    client: AsyncClient,
) -> None:
    owner, invitee, someone = _sub(), _sub(), _sub()
    org = await new_org(client, owner)
    created = await invite(client, org["id"], owner, email_of(invitee))
    body = link(org["id"], created)

    preview = await client.post("/api/v1/invitations/preview", json=body, headers=auth(someone))
    assert preview.json()["for_signed_in_person"] is False
    refused = await accept(client, someone, body)
    assert (refused.status_code, refused.json()["code"]) == (403, "wrong_account")
    assert refused.json()["detail"]["invited_email"] == email_of(invitee)

    for wrong in (
        {**body, "token": body["token"][:-4] + "AAAA"},
        {**body, "invitation_id": "00000000-0000-7000-8000-000000000000"},
    ):
        for path in ("preview", "accept"):
            r = await client.post(f"/api/v1/invitations/{path}", json=wrong, headers=auth(invitee))
            assert r.status_code == 404, (path, r.text)

    # Another organization's id with this invitation is not found either.
    other = await new_org(client, someone)
    r = await accept(client, invitee, {**body, "organization_id": other["id"]})
    assert r.status_code == 404
    assert (await accept(client, invitee, body)).status_code == 200


async def test_expired_withdrawn_and_replaced_invitations(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, invitee = _sub(), _sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}/invitations"

    first = await invite(client, org["id"], owner, email_of(invitee))
    second = await invite(client, org["id"], owner, email_of(invitee), "viewer")
    assert second.status_code == 201
    assert first.json()["replaced"] is False
    # The newer invitation replaces the open one, and says so.
    assert second.json()["replaced"] is True
    r = await accept(client, invitee, link(org["id"], first))
    assert (r.status_code, r.json()["code"]) == (409, "invitation_revoked")
    listed = (await client.get(base, headers=auth(owner))).json()
    assert [(i["id"], i["role"]) for i in listed] == [(second.json()["invitation"]["id"], "viewer")]

    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Invitation)
            .where(Invitation.id == UUID(second.json()["invitation"]["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    assert (await client.get(base, headers=auth(owner))).json()[0]["status"] == "expired"
    r = await accept(client, invitee, link(org["id"], second))
    assert (r.status_code, r.json()["code"]) == (409, "invitation_expired")

    third = await invite(client, org["id"], owner, email_of(invitee))
    third_id = third.json()["invitation"]["id"]
    withdrawn = await client.post(f"{base}/{third_id}/revoke", headers=auth(owner))
    assert (withdrawn.status_code, withdrawn.json()["status"]) == (200, "revoked")
    r = await accept(client, invitee, link(org["id"], third))
    assert (r.status_code, r.json()["code"]) == (409, "invitation_revoked")
    again = await client.post(f"{base}/{third_id}/revoke", headers=auth(owner))
    assert (again.status_code, again.json()["code"]) == (409, "invitation_revoked")
    assert (await client.get(base, headers=auth(owner))).json() == []


async def test_who_may_invite_whom(client: AsyncClient, test_db: DbHandles) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    admin, _ = await add_member(test_db, org_id, owner_id, "admin")
    marketer, _ = await add_member(test_db, org_id, owner_id, "marketer")
    outsider = _sub()
    await new_org(client, outsider)

    assert (await invite(client, org["id"], marketer, "a@example.test")).status_code == 403
    assert (await invite(client, org["id"], outsider, "a@example.test")).status_code == 404
    assert (
        await client.get(f"/api/v1/orgs/{org_id}/invitations", headers=auth(outsider))
    ).status_code == 404

    # Only owners invite owners; owner, admin and approver need a recent second factor.
    r = await invite(client, org["id"], admin, "boss@example.test", "owner", mfa=True)
    assert r.status_code == 403
    r = await invite(client, org["id"], owner, "boss@example.test", "owner")
    assert (r.status_code, r.json()["code"]) == (401, "insufficient_user_authentication")
    # Nothing was kept when the step-up was refused.
    assert (
        await client.get(f"/api/v1/orgs/{org_id}/invitations", headers=auth(owner))
    ).json() == []
    r = await invite(client, org["id"], admin, "approver@example.test", "approver", mfa=True)
    assert r.status_code == 201
    owner_invite = await invite(client, org["id"], owner, "boss@example.test", "owner", mfa=True)
    assert owner_invite.status_code == 201
    # Withdrawing an owner invitation is for owners too.
    path = f"/api/v1/orgs/{org_id}/invitations/{owner_invite.json()['invitation']['id']}/revoke"
    assert (await client.post(path, headers=auth(admin))).status_code == 403

    # People who are members already are not invited.
    r = await invite(client, org["id"], owner, email_of(marketer).upper())
    assert (r.status_code, r.json()["code"]) == (409, "already_member")
    r = await invite(client, org["id"], owner, "not an address")
    assert (r.status_code, r.json()["code"]) == (422, "validation_failed")
    r = await invite(client, org["id"], owner, "a@example.test", "superuser")
    assert r.status_code == 422


async def test_brands(client: AsyncClient, test_db: DbHandles) -> None:
    owner, invitee = _sub(), _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    second = (await client.post(brands, json={"name": "Second"}, headers=auth(owner))).json()["id"]
    elsewhere = await new_org(client, _sub())
    limited, _ = await add_member(test_db, org_id, owner_id, "admin", [UUID(main)])

    r = await invite(client, org["id"], owner, "a@example.test", brand_ids=[elsewhere["id"]])
    assert (r.status_code, r.json()["code"]) == (422, "unknown_brand")
    r = await invite(client, org["id"], owner, "a@example.test", brand_ids=[])
    assert r.status_code == 422
    # People limited to brands invite only to those brands.
    assert (await invite(client, org["id"], limited, "a@example.test")).status_code == 403
    r = await invite(client, org["id"], limited, "a@example.test", brand_ids=[second])
    assert r.status_code == 403

    created = await invite(client, org["id"], limited, email_of(invitee), brand_ids=[main, main])
    assert created.status_code == 201, created.text
    assert created.json()["invitation"]["brand_ids"] == [main]
    preview = await client.post(
        "/api/v1/invitations/preview", json=link(org["id"], created), headers=auth(invitee)
    )
    assert preview.json()["brand_names"] == ["Main"]
    assert (await accept(client, invitee, link(org["id"], created))).status_code == 200
    seen = (await client.get(brands, headers=auth(invitee))).json()
    assert [b["id"] for b in seen] == [main]


async def test_a_removed_member_can_be_invited_back(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    former, membership = await add_member(test_db, org_id, owner_id, "analyst")
    members = f"/api/v1/orgs/{org_id}/members"
    removed = await client.patch(
        f"{members}/{membership}", json={"status": "revoked"}, headers=auth(owner)
    )
    assert removed.status_code == 200
    assert (await client.get(f"/api/v1/orgs/{org_id}", headers=auth(former))).status_code == 404

    created = await invite(client, org["id"], owner, email_of(former), "viewer")
    assert created.status_code == 201
    accepted = await accept(client, former, link(org["id"], created))
    assert accepted.json()["role"] == "viewer"
    rows = (await client.get(members, headers=auth(owner))).json()
    assert [(m["id"], m["role"], m["status"]) for m in rows if m["id"] == str(membership)] == [
        (str(membership), "viewer", "active")
    ]

    # Someone who is a member already cannot use another invitation.
    other = await invite(client, org["id"], owner, "later@example.test")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(Invitation)
            .where(Invitation.id == UUID(other.json()["invitation"]["id"]))
            .values(email=email_of(former))
        )
    r = await accept(client, former, link(org["id"], other))
    assert (r.status_code, r.json()["code"]) == (409, "already_member")


async def test_a_member_limited_to_brands_cannot_widen_anyones_brands(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    second = (await client.post(brands, json={"name": "Second"}, headers=auth(owner))).json()["id"]
    elsewhere = await new_org(client, _sub())
    limited, own = await add_member(test_db, org_id, owner_id, "admin", [UUID(main)])
    _, same = await add_member(test_db, org_id, owner_id, "marketer", [UUID(main)])
    _, other = await add_member(test_db, org_id, owner_id, "marketer", [UUID(second)])
    _, everywhere = await add_member(test_db, org_id, owner_id, "marketer")

    async def change(by: str, membership: UUID, **body: Any) -> tuple[int, str]:
        r = await client.patch(
            f"/api/v1/orgs/{org_id}/members/{membership}", json=body, headers=auth(by, mfa=True)
        )
        return r.status_code, r.json().get("code", "")

    # Not themselves, and nobody else, to all brands or to a brand they do not work on.
    for membership in (own, same):
        # A specific reason (t2-03): it is about the brands, not the role.
        assert await change(limited, membership, brand_ids=None) == (403, "exceeds_own_brands")
        assert await change(limited, membership, brand_ids=[main, second]) == (
            403,
            "exceeds_own_brands",
        )
    # Nor any change to a member who works on brands they do not.
    for membership in (other, everywhere):
        assert await change(limited, membership, brand_ids=[main]) == (403, "exceeds_own_brands")
        assert await change(limited, membership, status="revoked") == (403, "exceeds_own_brands")
    # Within their own brands they manage as before.
    assert await change(limited, same, brand_ids=[main, main]) == (200, "")
    assert await change(limited, same, role="analyst") == (200, "")

    # An owner gives any of the organization's brands, or all; never another's, never none.
    assert await change(owner, same, brand_ids=[elsewhere["id"]]) == (422, "unknown_brand")
    assert await change(owner, same, brand_ids=[]) == (422, "validation_failed")
    assert await change(owner, same, brand_ids=[second]) == (200, "")
    assert await change(owner, same, brand_ids=None) == (200, "")
    members = (await client.get(f"/api/v1/orgs/{org_id}/members", headers=auth(owner))).json()
    by_id = {m["id"]: m["brand_ids"] for m in members}
    assert by_id[str(own)] == [main]
    assert by_id[str(same)] is None
    assert by_id[str(other)] == [second]


async def test_what_belongs_to_the_whole_organization_needs_every_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    # An admin limited to some brands could add a brand and change the organization's
    # settings: both reach past the brands their access stops at.
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    limited, _ = await add_member(test_db, org_id, owner_id, "admin", [UUID(main)])
    everywhere, _ = await add_member(test_db, org_id, owner_id, "admin")

    added = await client.post(brands, json={"name": "Theirs"}, headers=auth(limited))
    assert (added.status_code, added.json()["code"]) == (403, "all_brands_required")
    renamed = await client.patch(
        f"/api/v1/orgs/{org_id}", json={"name": "Renamed"}, headers=auth(limited, mfa=True)
    )
    assert (renamed.status_code, renamed.json()["code"]) == (403, "all_brands_required")
    listed = (await client.get(brands, headers=auth(owner))).json()
    assert [b["name"] for b in listed if b["name"] == "Theirs"] == []
    assert (await client.get(f"/api/v1/orgs/{org_id}", headers=auth(owner))).json()["name"] != (
        "Renamed"
    )

    # An admin with every brand does both, as before.
    added = await client.post(brands, json={"name": "Second"}, headers=auth(everywhere))
    assert added.status_code == 201, added.text
    renamed = await client.patch(
        f"/api/v1/orgs/{org_id}", json={"name": "Renamed"}, headers=auth(everywhere, mfa=True)
    )
    assert renamed.status_code == 200, renamed.text


async def test_a_member_limited_to_brands_reads_only_their_brands_activity(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    second = (await client.post(brands, json={"name": "Second"}, headers=auth(owner))).json()["id"]
    limited, _ = await add_member(test_db, org_id, owner_id, "analyst", [UUID(main)])
    everywhere, _ = await add_member(test_db, org_id, owner_id, "analyst")
    # Work on each brand that the log records with its brand, and an organization change.
    task: dict[str, Any] = {
        "kind": "results_report",
        "params": {"kpis": ["impressions"]},
        "cadence": "weekly",
        "weekday": 1,
        "time_of_day": "09:00",
    }
    for brand in (main, second):
        made = await client.post(
            f"{brands}/{brand}/scheduled-tasks", json=task, headers=auth(owner)
        )
        assert made.status_code == 201, made.text
    await client.patch(f"/api/v1/orgs/{org_id}", json={"name": "Renamed"}, headers=auth(owner))

    async def log(sub: str, **params: Any) -> list[dict[str, Any]]:
        r = await client.get(f"/api/v1/orgs/{org_id}/audit", params=params, headers=auth(sub))
        assert r.status_code == 200, r.text
        items: list[dict[str, Any]] = r.json()["items"]
        return items

    def brand_of(entry: dict[str, Any]) -> str | None:
        if entry["entity_type"] == "brand":
            return str(entry["entity_id"])
        named = entry["data"].get("brand_id")
        return str(named) if named else None

    full = await log(everywhere, limit=200)
    assert {brand_of(e) for e in full} >= {main, second, None}
    for params in ({"limit": 200}, {"limit": 200, "newest_first": True}):
        own = await log(limited, **params)
        assert own, params
        assert {brand_of(e) for e in own} == {main}
        assert {e["seq"] for e in own} == {e["seq"] for e in full if brand_of(e) == main}
    # Pages still follow one another when entries are left out.
    first = await client.get(
        f"/api/v1/orgs/{org_id}/audit", params={"limit": 1}, headers=auth(limited)
    )
    rest = await log(limited, limit=200, after_seq=first.json()["next_after_seq"])
    assert [e["seq"] for e in first.json()["items"]] + [e["seq"] for e in rest] == [
        e["seq"] for e in await log(limited, limit=200)
    ]


async def test_a_brand_limited_manager_withdraws_only_invitations_to_their_brands(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """t2-02, t2-03: withdrawing (or replacing, which withdraws the old link) follows the rules
    for changing a member: only invitations to brands among the manager's, never to every
    brand, never one that gives more than they hold."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    second = (await client.post(brands, json={"name": "Second"}, headers=auth(owner))).json()["id"]
    limited, _ = await add_member(test_db, org_id, owner_id, "admin", [UUID(main)])
    to_second = await invite(
        client, org["id"], owner, "second@example.test", "viewer", brand_ids=[second]
    )
    to_all = await invite(client, org["id"], owner, "all@example.test", "viewer")
    to_main = await invite(
        client, org["id"], owner, "main@example.test", "viewer", brand_ids=[main]
    )
    for created in (to_second, to_all, to_main):
        assert created.status_code == 201, created.text

    def revoke(by: str, created: Response) -> Any:
        return client.post(
            f"/api/v1/orgs/{org_id}/invitations/{created.json()['invitation']['id']}/revoke",
            headers=auth(by),
        )

    for created in (to_second, to_all):
        r = await revoke(limited, created)
        assert (r.status_code, r.json()["code"]) == (403, "exceeds_own_brands")
    # Inviting the same address again would withdraw the old link: refused the same way.
    again = await invite(
        client, org["id"], limited, "second@example.test", "viewer", brand_ids=[main]
    )
    assert (again.status_code, again.json()["code"]) == (403, "exceeds_own_brands")
    # Giving every brand, or another brand, says so too (not a generic "forbidden").
    for r in (
        await invite(client, org["id"], limited, "new@example.test", "viewer"),
        await invite(client, org["id"], limited, "new@example.test", "viewer", brand_ids=[second]),
    ):
        assert (r.status_code, r.json()["code"]) == (403, "exceeds_own_brands")
    open_ids = {
        i["id"]
        for i in (
            await client.get(f"/api/v1/orgs/{org_id}/invitations", headers=auth(owner))
        ).json()
    }
    assert {to_second.json()["invitation"]["id"], to_all.json()["invitation"]["id"]} <= open_ids

    assert (await revoke(limited, to_main)).status_code == 200
    renewed = await invite(
        client, org["id"], owner, "main@example.test", "viewer", brand_ids=[main]
    )
    assert renewed.status_code == 201
    replaced = await invite(
        client, org["id"], limited, "main@example.test", "viewer", brand_ids=[main]
    )
    assert (replaced.status_code, replaced.json()["replaced"]) == (201, True)

    # Nor an invitation that gives more than they hold.
    lead_role = await client.post(
        f"/api/v1/orgs/{org_id}/roles",
        json={"name": "Team lead", "permissions": ["members.manage"]},
        headers=auth(owner, mfa=True),
    )
    assert lead_role.status_code == 201, lead_role.text
    lead, _ = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(lead_role.json()["id"])
    )
    to_marketer = await invite(client, org["id"], owner, "mk@example.test", "marketer")
    r = await revoke(lead, to_marketer)
    assert (r.status_code, r.json()["code"]) == (403, "exceeds_own_permissions")
    assert (await revoke(lead, to_all)).status_code == 200


async def test_nobody_joins_a_suspended_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """t5-10: suspension stops every read and change in the business; joining it too."""
    owner, invitee = _sub(), _sub()
    org = await new_org(client, owner)
    created = await invite(client, org["id"], owner, email_of(invitee), "viewer")
    assert created.status_code == 201
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = 'suspended' WHERE id = :o"), {"o": org["id"]}
        )
    preview = await client.post(
        "/api/v1/invitations/preview", json=link(org["id"], created), headers=auth(invitee)
    )
    assert (preview.status_code, preview.json()["code"]) == (409, "organization_suspended")
    r = await accept(client, invitee, link(org["id"], created))
    assert (r.status_code, r.json()["code"]) == (409, "organization_suspended")
    async with test_db.owner_engine.connect() as conn:
        joined = await conn.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == UUID(org["id"]))
        )
    assert joined == 1  # the owner only
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET status = 'active' WHERE id = :o"), {"o": org["id"]}
        )
    assert (await accept(client, invitee, link(org["id"], created))).status_code == 200


async def test_accepting_an_invitation_back_drops_an_old_own_role(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Invitations give built-in roles: someone removed while on an own role comes back on the
    invited role alone, not labelled with the old own role."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    role = await client.post(
        f"/api/v1/orgs/{org_id}/roles",
        json={"name": "Writers", "permissions": ["creative.write"]},
        headers=auth(owner, mfa=True),
    )
    former, membership = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(role.json()["id"])
    )
    members = f"/api/v1/orgs/{org_id}/members"
    await client.patch(f"{members}/{membership}", json={"status": "revoked"}, headers=auth(owner))
    created = await invite(client, org["id"], owner, email_of(former), "viewer")
    assert (await accept(client, former, link(org["id"], created))).status_code == 200
    mine = (await client.get("/api/v1/me", headers=auth(former))).json()["memberships"][0]
    assert (mine["role"], mine["role_name"]) == ("viewer", None)
    row = next(
        m
        for m in (await client.get(members, headers=auth(owner))).json()
        if m["id"] == str(membership)
    )
    assert (row["role"], row["custom_role_id"]) == ("viewer", None)


async def _status(test_db: DbHandles, invitation_id: str) -> str:
    """The invitation's status; a revoked one must say when."""
    async with test_db.owner_engine.connect() as conn:
        found = (
            await conn.execute(
                select(Invitation.status, Invitation.revoked_at).where(
                    Invitation.id == UUID(invitation_id)
                )
            )
        ).one()
    assert (found.status == "revoked") == (found.revoked_at is not None)
    return str(found.status)


async def _revoked_reasons(test_db: DbHandles, invitation_id: str) -> list[Any]:
    async with test_db.owner_engine.connect() as conn:
        rows = await conn.scalars(
            select(AuditEvent.data).where(
                AuditEvent.action == "invitation.revoked",
                AuditEvent.entity_id == UUID(invitation_id),
            )
        )
        return [(d or {}).get("reason") for d in rows]


async def test_removing_a_member_withdraws_their_open_invitations(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """An admin about to be removed invites a second address of theirs: once removed, that
    link no longer brings them (or anyone they chose) back."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    admin, admin_m = await add_member(test_db, org_id, owner_id, "admin")
    alt, other = _sub(), _sub()
    as_admin = await invite(client, org["id"], admin, email_of(alt), "admin", mfa=True)
    as_marketer = await invite(client, org["id"], admin, email_of(other), "marketer")
    by_owner = await invite(client, org["id"], owner, email_of(_sub()), "marketer")
    assert {as_admin.status_code, as_marketer.status_code, by_owner.status_code} == {201}

    removed = await client.patch(
        f"/api/v1/orgs/{org_id}/members/{admin_m}",
        json={"status": "revoked"},
        headers=auth(owner, mfa=True),
    )
    assert removed.status_code == 200, removed.text
    for made in (as_admin, as_marketer):
        made_id = made.json()["invitation"]["id"]
        assert await _status(test_db, made_id) == "revoked"
        assert await _revoked_reasons(test_db, made_id) == ["inviter_removed"]
    # Someone else's invitation stays open.
    assert await _status(test_db, by_owner.json()["invitation"]["id"]) == "pending"

    accepted = await accept(client, alt, link(org["id"], as_admin))
    assert (accepted.status_code, accepted.json()["code"]) == (409, "invitation_revoked")
    accepted = await accept(client, other, link(org["id"], as_marketer))
    assert (accepted.status_code, accepted.json()["code"]) == (409, "invitation_revoked")


async def test_narrowing_a_member_withdraws_the_invitations_beyond_what_they_hold(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Lowering someone's role or brands withdraws their open invitations that now give more
    than they hold; the ones still within their rights stay open."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    brands = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(brands, headers=auth(owner))).json()[0]["id"]
    second = (await client.post(brands, json={"name": "Second"}, headers=auth(owner))).json()
    admin, admin_m = await add_member(test_db, org_id, owner_id, "admin")
    x, y, z = _sub(), _sub(), _sub()
    as_admin = await invite(client, org["id"], admin, email_of(x), "admin", mfa=True)
    everywhere = await invite(client, org["id"], admin, email_of(y), "viewer")
    on_main = await invite(client, org["id"], admin, email_of(z), "viewer", brand_ids=[main])
    assert {as_admin.status_code, everywhere.status_code, on_main.status_code} == {201}
    member = f"/api/v1/orgs/{org_id}/members/{admin_m}"

    lowered = await client.patch(member, json={"role": "marketer"}, headers=auth(owner, mfa=True))
    assert lowered.status_code == 200, lowered.text
    assert await _status(test_db, as_admin.json()["invitation"]["id"]) == "revoked"
    assert await _revoked_reasons(test_db, as_admin.json()["invitation"]["id"]) == [
        "inviter_narrowed"
    ]
    assert await _status(test_db, everywhere.json()["invitation"]["id"]) == "pending"

    limited = await client.patch(member, json={"brand_ids": [main]}, headers=auth(owner, mfa=True))
    assert limited.status_code == 200, limited.text
    # Limited to one brand, they could no longer invite to every brand.
    assert await _status(test_db, everywhere.json()["invitation"]["id"]) == "revoked"
    assert await _status(test_db, on_main.json()["invitation"]["id"]) == "pending"

    moved = await client.patch(
        member, json={"brand_ids": [second["id"]]}, headers=auth(owner, mfa=True)
    )
    assert moved.status_code == 200, moved.text
    assert await _status(test_db, on_main.json()["invitation"]["id"]) == "revoked"
    accepted = await accept(client, z, link(org["id"], on_main))
    assert (accepted.status_code, accepted.json()["code"]) == (409, "invitation_revoked")


async def test_accepting_checks_the_inviter_still_may_give_the_access(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Accepting checks the invitation against whoever made it, as they stand now, however
    their rights shrank (here, a change made outside the member routes): it is withdrawn for
    good and refused, and the invited person does not join."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    admin, admin_m = await add_member(test_db, org_id, owner_id, "admin")
    invitee, fine = _sub(), _sub()
    as_admin = await invite(client, org["id"], admin, email_of(invitee), "admin", mfa=True)
    as_viewer = await invite(client, org["id"], admin, email_of(fine), "viewer")
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE membership SET role = 'marketer' WHERE id = :m"), {"m": admin_m}
        )

    accepted = await accept(client, invitee, link(org["id"], as_admin))
    assert (accepted.status_code, accepted.json()["code"]) == (409, "invitation_revoked")
    made_id = as_admin.json()["invitation"]["id"]
    assert await _status(test_db, made_id) == "revoked"
    assert await _revoked_reasons(test_db, made_id) == ["inviter_no_longer_may_invite"]
    mine = (await client.get("/api/v1/me", headers=auth(invitee))).json()["memberships"]
    assert mine == []
    # Still within what the inviter holds: it works.
    assert (await accept(client, fine, link(org["id"], as_viewer))).status_code == 200

    # An inviter no longer a member (removed outside the member routes): refused too.
    second, second_m = await add_member(test_db, org_id, owner_id, "admin")
    other = _sub()
    by_second = await invite(client, org["id"], second, email_of(other), "viewer")
    assert by_second.status_code == 201, by_second.text
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE membership SET status = 'revoked' WHERE id = :m"), {"m": second_m}
        )
    accepted = await accept(client, other, link(org["id"], by_second))
    assert (accepted.status_code, accepted.json()["code"]) == (409, "invitation_revoked")


async def test_narrowing_an_own_role_withdraws_its_holders_invitations_beyond_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Security round: taking rights out of an own role withdraws the open invitations its
    holders made that now give more than the role holds; the rest stay open."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    lead_perms = sorted(permissions_for("analyst") | {"members.read", "members.manage"})
    made = await client.post(
        f"/api/v1/orgs/{org_id}/roles",
        json={"name": "Team lead", "permissions": lead_perms},
        headers=auth(owner, mfa=True),
    )
    assert made.status_code == 201, made.text
    role_id = made.json()["id"]
    lead, _ = await add_member(test_db, org_id, owner_id, "custom", custom_role_id=UUID(role_id))
    as_analyst = await invite(client, org["id"], lead, email_of(_sub()), "analyst")
    as_viewer = await invite(client, org["id"], lead, email_of(_sub()), "viewer")
    assert {as_analyst.status_code, as_viewer.status_code} == {201}, as_analyst.text

    narrower = [p for p in lead_perms if p != "reports.write"]
    changed = await client.patch(
        f"/api/v1/orgs/{org_id}/roles/{role_id}",
        json={"permissions": narrower},
        headers=auth(owner, mfa=True),
    )
    assert changed.status_code == 200, changed.text
    assert await _status(test_db, as_analyst.json()["invitation"]["id"]) == "revoked"
    assert await _status(test_db, as_viewer.json()["invitation"]["id"]) == "pending"


async def test_the_history_keeps_no_address_or_name_of_its_own(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Owner 2026-12-27: nothing personal outlives a deleted business in the kept history.
    Entries record neither an invitee's address nor a brand's or the business's name; the
    history reads them from the rows (``about``), which the purge removes."""
    owner = _sub()
    org = await new_org(client, owner)
    invitee = _sub()
    made = await invite(client, org["id"], owner, email_of(invitee), "viewer")
    assert made.status_code == 201, made.text
    async with test_db.owner_engine.connect() as conn:
        kept = (
            await conn.execute(
                text("SELECT action, data::text FROM audit_event WHERE organization_id = :o"),
                {"o": UUID(org["id"])},
            )
        ).all()
    for action, data in kept:
        assert email_of(invitee) not in data, action
        assert org["name"] not in data, action
    page = await client.get(
        f"/api/v1/orgs/{org['id']}/audit", params={"limit": 200}, headers=auth(owner)
    )
    assert page.status_code == 200, page.text
    about = {(i["action"], i["entity_id"]): i["about"] for i in page.json()["items"]}
    invitation_id = made.json()["invitation"]["id"]
    assert about[("invitation.created", invitation_id)] == {"email": email_of(invitee)}
    assert about[("organization.created", org["id"])] == {"name": org["name"]}
