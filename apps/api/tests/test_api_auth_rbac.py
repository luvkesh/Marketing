"""HTTP-level tests: authentication, cross-tenant access, role matrix, owner rules."""

import asyncio
import time
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.iam import service as iam
from mos.iam.auth import verifier_from_settings
from mos.iam.permissions import OWNER_ONLY_PERMISSIONS, ROLE_PERMISSIONS
from tests.conftest import DbHandles
from tests.helpers import OTHER_KEY, add_member, auth, make_client, new_org, token, user_id_of
from tests.helpers import new_sub as _sub

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


# --- authentication ------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "not-a-jwt",
        token("x", key=OTHER_KEY),
        token("x", exp=int(time.time()) - 3600),
        token("x", aud="someone-else"),
        token("x", iss="https://evil.test"),
        token("x", email=""),
    ],
)
async def test_rejects_missing_or_invalid_tokens(client: AsyncClient, bad: str | None) -> None:
    headers = {"Authorization": f"Bearer {bad}"} if bad else {}
    resp = await client.get("/api/v1/me", headers=headers)
    assert resp.status_code == 401
    assert resp.headers["content-type"] == "application/problem+json"
    assert resp.json()["code"] == "unauthenticated"


def test_dev_secret_refused_outside_local_and_ci() -> None:
    with pytest.raises(RuntimeError):
        verifier_from_settings(
            Settings(
                environment="production",
                av_scanner="clamd",
                embedding_provider="bedrock_cohere",
                execution_token_secret=SecretStr("t" * 40),
                auth_dev_secret=SecretStr("x"),
            )
        )


async def test_first_login_provisions_user_and_org_flow(client: AsyncClient) -> None:
    sub = _sub()
    me = (await client.get("/api/v1/me", headers=auth(sub))).json()
    assert me["memberships"] == []
    org = await new_org(client, sub)
    me = (await client.get("/api/v1/me", headers=auth(sub))).json()
    assert me["memberships"] == [
        {
            "organization_id": org["id"],
            "organization_name": org["name"],
            "role": "owner",
            "organization_status": "active",
            "role_name": None,
            "permissions": sorted(ROLE_PERMISSIONS["owner"]),
            # Every brand (None); a member limited to some brands gets their ids.
            "brand_ids": None,
        }
    ]
    brands = (await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(sub))).json()
    assert [b["name"] for b in brands] == ["Main"]


async def test_concurrent_first_requests_share_one_user(client: AsyncClient) -> None:
    # A new user's first page load sends several API calls at once.
    sub = _sub()
    responses = await asyncio.gather(
        *(client.get("/api/v1/me", headers=auth(sub)) for _ in range(6))
    )
    assert [r.status_code for r in responses] == [200] * 6
    assert len({r.json()["id"] for r in responses}) == 1


# --- cross-tenant ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ""),
        ("PATCH", ""),
        ("GET", "/brands"),
        ("POST", "/brands"),
        ("GET", "/members"),
        ("GET", "/audit"),
        ("GET", "/audit/verify"),
    ],
)
async def test_other_org_is_invisible(client: AsyncClient, method: str, path: str) -> None:
    owner, outsider = _sub(), _sub()
    org = await new_org(client, owner)
    await client.get("/api/v1/me", headers=auth(outsider))
    resp = await client.request(
        method, f"/api/v1/orgs/{org['id']}{path}", headers=auth(outsider), json={"name": "x"}
    )
    assert resp.status_code == 404


async def test_another_orgs_brand_under_my_org_is_not_found(client: AsyncClient) -> None:
    # Regression (black-box isolation suite, 9.6.1): an owner's own organization with
    # another organization's brand id used to pass the brand check, so a unique index on
    # that brand answered 409 "already has a contact with this address" for the other
    # organization, lists answered 200 and some writes failed on a foreign key with 500.
    mine, theirs = _sub(), _sub()
    org = await new_org(client, mine)
    other = await new_org(client, theirs)
    their_brand = (
        await client.get(f"/api/v1/orgs/{other['id']}/brands", headers=auth(theirs))
    ).json()[0]["id"]
    their_base = f"/api/v1/orgs/{other['id']}/brands/{their_brand}"
    contact = {"email": "secret@example.test"}
    made = await client.post(f"{their_base}/contacts", json=contact, headers=auth(theirs))
    assert made.status_code == 201, made.text

    crossed = f"/api/v1/orgs/{org['id']}/brands/{their_brand}"
    probe = await client.post(f"{crossed}/contacts", json=contact, headers=auth(mine))
    assert (probe.status_code, probe.json()["code"]) == (404, "not_found")
    for path in ("/contacts", "/suppressions", "/campaigns"):
        assert (await client.get(f"{crossed}{path}", headers=auth(mine))).status_code == 404


# --- role matrix -------------------------------------------------------------------------

ROLE_EXPECTATIONS = {
    # role: (patch org, create brand, read members, patch member, read audit)
    "owner": (200, 201, 200, 200, 200),
    "admin": (200, 201, 200, 200, 200),
    "marketer": (403, 403, 200, 403, 403),
    "approver": (403, 403, 200, 403, 200),
    "analyst": (403, 403, 200, 403, 200),
    "viewer": (403, 403, 200, 403, 403),
}


@pytest.mark.parametrize("custom", [False, True], ids=["built_in", "custom_copy"])
@pytest.mark.parametrize("role", list(ROLE_EXPECTATIONS))
async def test_role_matrix(
    client: AsyncClient, test_db: DbHandles, role: str, custom: bool
) -> None:
    """Each built-in role, and a custom role with the same permissions (backlog 9.1.2;
    an owner's copy drops the owner-only ones, which none of these calls needs)."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    if custom:
        made = await client.post(
            f"/api/v1/orgs/{org_id}/roles",
            json={
                "name": f"Copy of {role}",
                "permissions": sorted(ROLE_PERMISSIONS[role] - OWNER_ONLY_PERMISSIONS),
            },
            headers=auth(owner, mfa=True),
        )
        assert made.status_code == 201, made.text
        sub, _ = await add_member(
            test_db, org_id, owner_id, "custom", custom_role_id=UUID(made.json()["id"])
        )
    else:
        sub, _ = await add_member(test_db, org_id, owner_id, role)
    _, target = await add_member(test_db, org_id, owner_id, "viewer")
    base = f"/api/v1/orgs/{org_id}"
    h = auth(sub)
    got = (
        (await client.patch(base, json={"legal_name": "X Pvt Ltd"}, headers=h)).status_code,
        (await client.post(f"{base}/brands", json={"name": f"B {sub}"}, headers=h)).status_code,
        (await client.get(f"{base}/members", headers=h)).status_code,
        (
            await client.patch(f"{base}/members/{target}", json={"role": "analyst"}, headers=h)
        ).status_code,
        (await client.get(f"{base}/audit", headers=h)).status_code,
    )
    assert got == ROLE_EXPECTATIONS[role]
    assert (await client.get(base, headers=h)).status_code == 200


async def test_owner_rules(client: AsyncClient, test_db: DbHandles) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    base = f"/api/v1/orgs/{org_id}/members"
    members = (await client.get(base, headers=auth(owner))).json()
    own_membership = members[0]["id"]

    resp = await client.patch(
        f"{base}/{own_membership}", json={"role": "admin"}, headers=auth(owner)
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "last_owner"

    admin_sub, _ = await add_member(test_db, org_id, owner_id, "admin")
    resp = await client.patch(
        f"{base}/{own_membership}", json={"status": "revoked"}, headers=auth(admin_sub)
    )
    assert resp.status_code == 403
    _, viewer = await add_member(test_db, org_id, owner_id, "viewer")
    resp = await client.patch(f"{base}/{viewer}", json={"role": "owner"}, headers=auth(admin_sub))
    assert resp.status_code == 403
    resp = await client.patch(
        f"{base}/{viewer}", json={"role": "owner"}, headers=auth(owner, mfa=True)
    )
    assert resp.status_code == 200
    resp = await client.patch(
        f"{base}/{own_membership}", json={"role": "admin"}, headers=auth(owner, mfa=True)
    )
    assert resp.status_code == 200  # another owner now exists


async def test_brand_scoped_member(client: AsyncClient, test_db: DbHandles) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    base = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(base, headers=auth(owner))).json()[0]
    other = (await client.post(base, json={"name": "Second"}, headers=auth(owner))).json()
    sub, _ = await add_member(test_db, org_id, owner_id, "marketer", [UUID(main["id"])])

    listed = (await client.get(base, headers=auth(sub))).json()
    assert [b["id"] for b in listed] == [main["id"]]
    assert (await client.get(f"{base}/{main['id']}", headers=auth(sub))).status_code == 200
    assert (await client.get(f"{base}/{other['id']}", headers=auth(sub))).status_code == 404


async def test_audit_pagination_and_verify(client: AsyncClient) -> None:
    owner = _sub()
    org = await new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}"
    for i in range(3):
        await client.patch(base, json={"legal_name": f"L{i}"}, headers=auth(owner))
    page = (await client.get(f"{base}/audit?limit=4", headers=auth(owner))).json()
    assert [e["seq"] for e in page["items"]] == [1, 2, 3, 4]
    assert page["next_after_seq"] == 4
    page2 = (await client.get(f"{base}/audit?after_seq=4", headers=auth(owner))).json()
    assert [e["action"] for e in page2["items"]] == ["organization.updated"] * 2
    assert page2["next_after_seq"] is None
    # Newest first, as a person reads the history: the latest page, then the older ones.
    latest = (
        await client.get(f"{base}/audit?newest_first=true&limit=4", headers=auth(owner))
    ).json()
    assert [e["seq"] for e in latest["items"]] == [6, 5, 4, 3]
    assert (latest["next_after_seq"], latest["next_before_seq"]) == (None, 3)
    older = (
        await client.get(f"{base}/audit?newest_first=true&before_seq=3", headers=auth(owner))
    ).json()
    assert [e["seq"] for e in older["items"]] == [2, 1]
    assert older["next_before_seq"] is None
    report = (await client.get(f"{base}/audit/verify", headers=auth(owner))).json()
    assert report == {"ok": True, "events_checked": 6, "first_broken_seq": None}


async def test_validation_errors_are_problem_json(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/orgs", json={"name": ""}, headers=auth(_sub()))
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_failed"


async def test_an_unknown_time_zone_or_a_blank_name_never_makes_a_brand(
    client: AsyncClient,
) -> None:
    # A brand in "Mars/Phobos" used to be made, and then every dated page of it was a 500.
    owner = _sub()
    org = await new_org(client, owner)
    brands = f"/api/v1/orgs/{org['id']}/brands"
    for body in (
        {"name": "Mars", "timezone": "Mars/Phobos"},
        {"name": "Long", "timezone": "x" * 65},
        {"name": "   "},
    ):
        resp = await client.post(brands, json=body, headers=auth(owner))
        assert resp.status_code == 422, body
        assert resp.json()["code"] == "validation_failed"
    made = await client.post(
        brands, json={"name": "  Europe  ", "timezone": "Europe/London"}, headers=auth(owner)
    )
    assert made.status_code == 201
    assert made.json()["name"] == "Europe"
    blanked = await client.patch(
        f"/api/v1/orgs/{org['id']}", json={"name": None}, headers=auth(owner)
    )
    assert blanked.status_code == 422


async def test_a_second_brand_with_the_same_name_is_a_conflict(client: AsyncClient) -> None:
    # Regression: the unique index answered with a server error.
    owner = _sub()
    org = await new_org(client, owner)
    brands = f"/api/v1/orgs/{org['id']}/brands"
    assert (
        await client.post(brands, json={"name": "Second"}, headers=auth(owner))
    ).status_code == 201
    again = await client.post(brands, json={"name": "Second"}, headers=auth(owner))
    assert (again.status_code, again.json()["code"]) == (409, "brand_name_taken")
    listed = (await client.get(brands, headers=auth(owner))).json()
    assert sorted(b["name"] for b in listed) == ["Main", "Second"]


async def test_a_nul_character_in_text_is_refused_not_a_server_error(client: AsyncClient) -> None:
    # Regression: Postgres stores no NUL in text, so any text field answered 500.
    owner = _sub()
    org = await new_org(client, owner)
    brands = f"/api/v1/orgs/{org['id']}/brands"
    made = await client.post(brands, json={"name": "Sec\x00ond"}, headers=auth(owner))
    assert (made.status_code, made.json()["code"]) == (422, "invalid_text")
    listed = (await client.get(brands, headers=auth(owner))).json()
    assert [b["name"] for b in listed] == ["Main"]


async def test_nobody_removes_themselves(client: AsyncClient, test_db: DbHandles) -> None:
    """Members cannot leave a business on their own (owner, 2026-12-23), whatever their role:
    another member who manages the team removes them."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    base = f"/api/v1/orgs/{org_id}/members"
    second_owner, _ = await add_member(test_db, org_id, owner_id, "owner")
    admin, admin_membership = await add_member(test_db, org_id, owner_id, "admin")
    mine = {m["user_id"]: m["id"] for m in (await client.get(base, headers=auth(owner))).json()}
    for sub, membership in ((owner, mine[str(owner_id)]), (admin, admin_membership)):
        resp = await client.patch(
            f"{base}/{membership}", json={"status": "revoked"}, headers=auth(sub, mfa=True)
        )
        assert (resp.status_code, resp.json()["code"]) == (403, "cannot_remove_self")
    del second_owner
    # Someone else who manages the team still removes them.
    resp = await client.patch(
        f"{base}/{admin_membership}", json={"status": "revoked"}, headers=auth(owner, mfa=True)
    )
    assert resp.status_code == 200, resp.text


async def test_a_super_admin_steps_down_but_one_always_stays(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """A Super Admin may step down to a lower role without the sign-in code, while the
    business keeps at least one (owner, 2026-12-23), also when two step down at once."""
    owner = _sub()
    org = await new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await user_id_of(client, owner)
    base = f"/api/v1/orgs/{org_id}/members"
    other, other_membership = await add_member(test_db, org_id, owner_id, "owner")
    mine = next(
        m["id"]
        for m in (await client.get(base, headers=auth(owner))).json()
        if m["user_id"] == str(owner_id)
    )
    # Stepping down needs no sign-in code: it grants nothing.
    other_id = await user_id_of(client, other)

    def ctx_of(user: UUID) -> OrgContext:
        return OrgContext(
            org_id=org_id,
            actor_type="user",
            actor_id=user,
            user_id=user,
            role="owner",
            permissions=ROLE_PERMISSIONS["owner"],
        )

    async def step_down(user: UUID, membership: UUID) -> None:
        async with tenant_session(ctx_of(user), test_db.app_maker) as session:
            await iam.update_membership(
                session,
                ctx_of(user),
                membership,
                role="admin",
                status=None,
                brand_ids=None,
                brand_ids_set=False,
            )

    # Two step down at the same moment: the second waits for the first, then is refused.
    holding = asyncio.Event()
    release = asyncio.Event()

    async def first() -> None:
        async with tenant_session(ctx_of(owner_id), test_db.app_maker) as session:
            await iam.update_membership(
                session,
                ctx_of(owner_id),
                UUID(mine),
                role="admin",
                status=None,
                brand_ids=None,
                brand_ids_set=False,
            )
            holding.set()
            await release.wait()

    one = asyncio.create_task(first())
    await holding.wait()
    two = asyncio.create_task(step_down(other_id, other_membership))
    await asyncio.sleep(0.5)
    assert not two.done(), "the second step-down did not wait for the first"
    release.set()
    await one
    with pytest.raises(ProblemError) as err:
        await two
    assert err.value.code == "last_owner"
    owners = [
        m
        for m in (await client.get(base, headers=auth(other))).json()
        if m["role"] == "owner" and m["status"] == "active"
    ]
    assert [m["id"] for m in owners] == [str(other_membership)]

    # Through the API, the last one is refused too; a second Super Admin can step down
    # without the sign-in code.
    third, third_membership = await add_member(test_db, org_id, other_id, "owner")
    resp = await client.patch(
        f"{base}/{third_membership}", json={"role": "admin"}, headers=auth(third)
    )
    assert resp.status_code == 200, resp.text
    resp = await client.patch(
        f"{base}/{other_membership}", json={"role": "admin"}, headers=auth(other)
    )
    assert (resp.status_code, resp.json()["code"]) == (409, "last_owner")
