"""Invitations to join an organization (backlog 1.2.5): invite → accept → role applied."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.iam.models import Invitation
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
    # The newer invitation replaces the open one.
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
        assert await change(limited, membership, brand_ids=None) == (403, "forbidden")
        assert await change(limited, membership, brand_ids=[main, second]) == (403, "forbidden")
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
