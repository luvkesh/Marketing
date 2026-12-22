"""Custom roles (backlog 9.1.2): a subset of the built-in permissions, never an owner-only
one, never more than the person saving it holds; versioned and audited; members holding one
get its current version through the ordinary permission check."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select, text

from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError
from mos.iam import roles
from mos.iam.models import CustomRole, Membership
from mos.iam.permissions import (
    OWN_ROLE_BASE,
    OWNER_ONLY_PERMISSIONS,
    PERMISSIONS,
    PRIVILEGED_ROLES,
    ROLE_PERMISSIONS,
    privileged,
)
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, new_org, new_sub, user_id_of

_KNOWN = sorted(PERMISSIONS)
_ANY = st.frozensets(st.sampled_from([*_KNOWN, "made.up", "org.everything"]), max_size=12)


def _ctx(held: frozenset[str]) -> OrgContext:
    org = UUID(int=1)
    return OrgContext(org_id=org, actor_type="user", actor_id=org, user_id=org, permissions=held)


# --- the rules, over permission sets -------------------------------------------------------


def test_owner_only_permissions_are_the_owners_alone() -> None:
    assert {
        "org.delete",
        "org.export",
        "budget.manage",
        "brand.site_read",
        "ingestion_keys.manage",
        "payments.manage",
    } == OWNER_ONLY_PERMISSIONS
    for role, perms in ROLE_PERMISSIONS.items():
        if role != "owner":
            assert perms.isdisjoint(OWNER_ONLY_PERMISSIONS)


def test_a_copy_of_a_privileged_built_in_role_is_privileged() -> None:
    for role, perms in ROLE_PERMISSIONS.items():
        assert privileged(perms - OWNER_ONLY_PERMISSIONS) == (role in PRIVILEGED_ROLES)


@settings(max_examples=500, deadline=None)
@given(held=st.frozensets(st.sampled_from(_KNOWN)), asked=_ANY)
def test_a_custom_role_never_grants_what_its_creator_lacks(
    held: frozenset[str], asked: frozenset[str]
) -> None:
    allowed = (
        bool(asked)
        and asked <= PERMISSIONS
        and asked.isdisjoint(OWNER_ONLY_PERMISSIONS)
        # Every own role holds the base reads too, so its creator must hold them.
        and asked | OWN_ROLE_BASE <= held
    )
    if allowed:
        roles.check_grantable(_ctx(held), asked)
    else:
        with pytest.raises(ProblemError):
            roles.check_grantable(_ctx(held), asked)


@settings(max_examples=200, deadline=None)
@given(asked=st.frozensets(st.sampled_from(_KNOWN), min_size=1))
def test_owner_only_permissions_are_refused_even_for_owners(asked: frozenset[str]) -> None:
    owner = _ctx(ROLE_PERMISSIONS["owner"])
    if asked & OWNER_ONLY_PERMISSIONS:
        with pytest.raises(ProblemError) as err:
            roles.check_grantable(owner, asked)
        assert err.value.code == "owner_only_permission"
    else:
        roles.check_grantable(owner, asked)


# --- over HTTP ---------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


async def _org(client: AsyncClient) -> tuple[str, UUID, UUID]:
    owner = new_sub()
    org = await new_org(client, owner)
    return owner, UUID(org["id"]), await user_id_of(client, owner)


async def _create(
    client: AsyncClient, org_id: UUID, sub: str, perms: list[str], *, name: str = "Editors"
) -> dict[str, object]:
    resp = await client.post(
        f"/api/v1/orgs/{org_id}/roles",
        json={"name": name, "permissions": perms},
        headers=auth(sub, mfa=True),
    )
    assert resp.status_code == 201, resp.text
    body: dict[str, object] = resp.json()
    return body


@pytest.mark.integration
async def test_the_database_refuses_every_owner_only_permission(test_db: DbHandles) -> None:
    async with test_db.owner_engine.connect() as conn:
        definition = await conn.scalar(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'ck_custom_role_no_owner_only'"
            )
        )
    assert definition is not None
    for permission in sorted(OWNER_ONLY_PERMISSIONS):
        assert f"'{permission}'" in definition, permission


@pytest.mark.integration
async def test_owner_only_and_unknown_permissions_are_refused(client: AsyncClient) -> None:
    owner, org_id, _ = await _org(client)
    base = f"/api/v1/orgs/{org_id}/roles"
    for perms, code in (
        (["org.read", "org.export"], "owner_only_permission"),
        (["budget.manage"], "owner_only_permission"),
        (["org.read", "made.up"], "unknown_permission"),
    ):
        resp = await client.post(
            base, json={"name": "X", "permissions": perms}, headers=auth(owner, mfa=True)
        )
        assert (resp.status_code, resp.json()["code"]) == (422, code)
    listed = (await client.get(base, headers=auth(owner))).json()
    assert listed["custom"] == []
    assert not set(listed["grantable_permissions"]) & OWNER_ONLY_PERMISSIONS


@pytest.mark.integration
async def test_a_member_cannot_grant_or_change_more_than_they_hold(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    # A team lead who manages members but holds little else.
    lead_perms = ["org.read", "members.read", "members.manage", "brand.read", "analytics.read"]
    lead_role = await _create(client, org_id, owner, lead_perms, name="Team lead")
    lead, _ = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(lead_role["id"]))
    )
    h = auth(lead, mfa=True)

    resp = await client.post(
        f"{base}/roles",
        json={"name": "Wider", "permissions": ["org.read", "audit.read"]},
        headers=h,
    )
    assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_permissions")
    resp = await client.post(
        f"{base}/roles", json={"name": "Narrow", "permissions": ["org.read"]}, headers=h
    )
    assert resp.status_code == 201
    narrow = resp.json()["id"]

    _, viewer = await add_member(test_db, org_id, owner_id, "viewer")
    _, marketer = await add_member(test_db, org_id, owner_id, "marketer")
    # Not a built-in role wider than theirs (an analyst reads the activity history too) ...
    for target, role in ((viewer, "admin"), (viewer, "analyst")):
        resp = await client.patch(f"{base}/members/{target}", json={"role": role}, headers=h)
        assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_permissions")
    # ... nor change someone who holds more than they do.
    resp = await client.patch(
        f"{base}/members/{marketer}", json={"custom_role_id": narrow}, headers=h
    )
    assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_permissions")
    # Nor invite someone in as more.
    resp = await client.post(
        f"{base}/invitations", json={"email": "new@example.test", "role": "analyst"}, headers=h
    )
    assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_permissions")
    # Nor widen their own role.
    resp = await client.patch(
        f"{base}/roles/{lead_role['id']}",
        json={"permissions": [*lead_perms, "audit.read"]},
        headers=h,
    )
    assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_permissions")
    # A narrower custom role, to someone who holds no more than they do, is fine.
    _, peer = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(lead_role["id"]))
    )
    resp = await client.patch(f"{base}/members/{peer}", json={"custom_role_id": narrow}, headers=h)
    assert resp.status_code == 200, resp.text


@pytest.mark.integration
async def test_privileged_roles_need_step_up(client: AsyncClient, test_db: DbHandles) -> None:
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    reviewer_perms = ["org.read", "content.approve"]
    body = {"name": "Reviewers", "permissions": reviewer_perms}
    resp = await client.post(f"{base}/roles", json=body, headers=auth(owner))
    assert (resp.status_code, resp.json()["code"]) == (401, "insufficient_user_authentication")
    assert (await client.get(f"{base}/roles", headers=auth(owner))).json()["custom"] == []

    plain = (
        await client.post(
            f"{base}/roles",
            json={"name": "Readers", "permissions": ["org.read", "analytics.read"]},
            headers=auth(owner),
        )
    ).json()
    assert plain["privileged"] is False
    # Widening by a privileged permission asks again; narrowing or renaming does not.
    resp = await client.patch(
        f"{base}/roles/{plain['id']}",
        json={"permissions": ["org.read", "analytics.read", "approvals.decide"]},
        headers=auth(owner),
    )
    assert resp.status_code == 401
    resp = await client.patch(
        f"{base}/roles/{plain['id']}", json={"name": "Read only"}, headers=auth(owner)
    )
    assert resp.status_code == 200

    reviewers = await _create(client, org_id, owner, reviewer_perms, name="Reviewers")
    assert reviewers["privileged"] is True
    _, viewer = await add_member(test_db, org_id, owner_id, "viewer")
    grant = {"custom_role_id": reviewers["id"]}
    resp = await client.patch(f"{base}/members/{viewer}", json=grant, headers=auth(owner))
    assert resp.status_code == 401
    resp = await client.patch(f"{base}/members/{viewer}", json=grant, headers=auth(owner, mfa=True))
    assert resp.status_code == 200
    assert (resp.json()["role"], resp.json()["custom_role_name"]) == ("custom", "Reviewers")


@pytest.mark.integration
async def test_versions_audit_and_effect_on_members(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    role = await _create(client, org_id, owner, ["org.read", "brand.read", "audit.read"])
    role_id = role["id"]
    assert role["version"] == 1
    _, membership = await add_member(test_db, org_id, owner_id, "viewer")
    member_sub = await _sub_of(test_db, membership)
    resp = await client.patch(
        f"{base}/members/{membership}", json={"custom_role_id": role_id}, headers=auth(owner)
    )
    assert resp.status_code == 200
    h = auth(member_sub)
    assert (await client.get(f"{base}/audit", headers=h)).status_code == 200
    # Every own role holds the base reads (t2-01), the team among them; not contacts.
    assert (await client.get(f"{base}/members", headers=h)).status_code == 200

    # Narrowing takes effect at the member's next request.
    resp = await client.patch(
        f"{base}/roles/{role_id}", json={"permissions": ["org.read", "brand.read"]}, headers=h
    )
    assert resp.status_code == 403  # members.manage is not theirs
    resp = await client.patch(
        f"{base}/roles/{role_id}",
        json={"permissions": ["org.read", "brand.read"]},
        headers=auth(owner),
    )
    assert resp.json()["version"] == 2
    assert (await client.get(f"{base}/audit", headers=h)).status_code == 403
    assert (await client.get(f"{base}/brands", headers=h)).status_code == 200
    # Saving the same again is no new version.
    same = await client.patch(
        f"{base}/roles/{role_id}",
        json={"permissions": ["brand.read", "org.read"]},
        headers=auth(owner),
    )
    assert same.json()["version"] == 2

    # Archiving waits until nobody holds it.
    resp = await client.post(f"{base}/roles/{role_id}/archive", headers=auth(owner))
    assert (resp.status_code, resp.json()["code"]) == (409, "role_in_use")
    await client.patch(f"{base}/members/{membership}", json={"role": "viewer"}, headers=auth(owner))
    resp = await client.post(f"{base}/roles/{role_id}/archive", headers=auth(owner))
    assert (resp.status_code, resp.json()["status"], resp.json()["version"]) == (200, "archived", 3)
    resp = await client.patch(
        f"{base}/members/{membership}", json={"custom_role_id": role_id}, headers=auth(owner)
    )
    assert resp.status_code == 404

    detail = (await client.get(f"{base}/roles/{role_id}", headers=auth(owner))).json()
    assert [(v["version"], v["change"]) for v in detail["versions"]] == [
        (1, "created"),
        (2, "updated"),
        (3, "archived"),
    ]
    assert detail["versions"][0]["permissions"] == sorted(OWN_ROLE_BASE | {"audit.read"})
    page = (await client.get(f"{base}/audit?limit=200", headers=auth(owner))).json()
    events = [e for e in page["items"] if e["action"].startswith("custom_role.")]
    assert [e["action"] for e in events] == [
        "custom_role.created",
        "custom_role.updated",
        "custom_role.archived",
    ]
    assert events[1]["data"]["removed"] == ["audit.read"]
    # The history names the role it retired.
    assert events[2]["data"]["name"] == detail["name"]
    granted = [
        e
        for e in page["items"]
        if e["action"] == "membership.updated" and e["data"]["after"]["custom_role_id"] == role_id
    ]
    assert len(granted) == 1


async def _sub_of(test_db: DbHandles, membership_id: UUID) -> str:
    async with test_db.owner_engine.connect() as conn:
        sub = await conn.scalar(
            text(
                "SELECT u.oidc_subject FROM membership m JOIN app_user u ON u.id = m.user_id "
                "WHERE m.id = :m"
            ),
            {"m": membership_id},
        )
    return str(sub)


@pytest.mark.integration
async def test_another_organizations_roles_stay_out_of_reach(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner_a, org_a, owner_a_id = await _org(client)
    owner_b, org_b, _ = await _org(client)
    theirs = await _create(client, org_b, owner_b, ["org.read"], name="B only")
    mine = await _create(client, org_a, owner_a, ["org.read"], name="A only")
    base = f"/api/v1/orgs/{org_a}"
    h = auth(owner_a, mfa=True)
    assert (await client.get(f"{base}/roles/{theirs['id']}", headers=h)).status_code == 404
    patched = await client.patch(f"{base}/roles/{theirs['id']}", json={"name": "x"}, headers=h)
    assert patched.status_code == 404
    archived = await client.post(f"{base}/roles/{theirs['id']}/archive", headers=h)
    assert archived.status_code == 404
    assert [r["name"] for r in (await client.get(f"{base}/roles", headers=h)).json()["custom"]] == [
        "A only"
    ]
    _, member = await add_member(test_db, org_a, owner_a_id, "viewer")
    resp = await client.patch(
        f"{base}/members/{member}", json={"custom_role_id": theirs["id"]}, headers=h
    )
    assert resp.status_code == 404

    # B's owner, in a session for A: B's membership does not open B's roles there (the
    # member read applies only while no organization is chosen).
    b_person = await user_id_of(client, owner_b)
    ctx = OrgContext(org_id=org_a, actor_type="user", actor_id=b_person, user_id=b_person)
    async with tenant_session(ctx, test_db.app_maker) as session:
        names = (await session.scalars(select(CustomRole.name).order_by(CustomRole.name))).all()
    assert names == [mine["name"]]
    # Before an organization is chosen, a person reads only their own organizations' roles.
    async with user_session(b_person, test_db.app_maker) as session:
        names = (await session.scalars(select(CustomRole.name).order_by(CustomRole.name))).all()
    assert names == ["B only"]


@pytest.mark.integration
async def test_me_lists_each_organizations_own_rights(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """GET /me gives each membership the member's effective permissions (and the own role's
    name), so pages follow the rights the Super Admin gave, never another organization's."""
    owner_a, org_a, owner_a_id = await _org(client)
    owner_b, org_b, owner_b_id = await _org(client)
    safety = await _create(
        client, org_a, owner_a, ["org.read", "brand.read", "governance.manage"], name="Safety"
    )
    # Org B has a wider own role that this person does not hold.
    await _create(client, org_b, owner_b, ["org.read", "members.manage"], name="B wide")
    sub, _ = await add_member(
        test_db, org_a, owner_a_id, "custom", custom_role_id=UUID(str(safety["id"]))
    )
    person = await user_id_of(client, sub)
    ctx = OrgContext(org_id=org_b, actor_type="user", actor_id=owner_b_id, user_id=owner_b_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        session.add(
            Membership(organization_id=org_b, user_id=person, role="viewer", status="active")
        )

    me = (await client.get("/api/v1/me", headers=auth(sub))).json()
    by_org = {m["organization_id"]: m for m in me["memberships"]}
    assert by_org[str(org_a)]["role"] == "custom"
    assert by_org[str(org_a)]["role_name"] == "Safety"
    assert by_org[str(org_a)]["permissions"] == sorted(OWN_ROLE_BASE | {"governance.manage"})
    assert by_org[str(org_b)]["role"] == "viewer"
    assert by_org[str(org_b)]["role_name"] is None
    assert by_org[str(org_b)]["permissions"] == sorted(ROLE_PERMISSIONS["viewer"])
    # The owners of A and B see only their own organization.
    mine = (await client.get("/api/v1/me", headers=auth(owner_a))).json()["memberships"]
    assert [m["organization_id"] for m in mine] == [str(org_a)]


@pytest.mark.integration
async def test_a_removed_member_is_not_restored_into_a_retired_role(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Their role had no holders left once they were removed, so it could be retired; back on
    the team with it they would have no rights at all. Another role brings them back."""
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    temp = await _create(client, org_id, owner, ["org.read", "analytics.read"], name="Temp")
    _, member = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(temp["id"]))
    )
    url = f"{base}/members/{member}"
    gone = await client.patch(url, json={"status": "revoked"}, headers=auth(owner))
    assert gone.status_code == 200
    retired = await client.post(f"{base}/roles/{temp['id']}/archive", headers=auth(owner))
    assert retired.status_code == 200, retired.text
    refused = await client.patch(url, json={"status": "active"}, headers=auth(owner))
    assert (refused.status_code, refused.json()["code"]) == (409, "role_archived")
    back = await client.patch(url, json={"status": "active", "role": "viewer"}, headers=auth(owner))
    assert (back.status_code, back.json()["role"], back.json()["status"]) == (
        200,
        "viewer",
        "active",
    )


# --- the base reads every own role holds (t2-01, t2-08) ------------------------------------


def test_the_base_reads_are_the_viewers() -> None:
    assert ROLE_PERMISSIONS["viewer"] == OWN_ROLE_BASE
    assert {"org.read", "brand.read"} <= OWN_ROLE_BASE
    assert OWN_ROLE_BASE.isdisjoint(OWNER_ONLY_PERMISSIONS)
    assert not privileged(OWN_ROLE_BASE)


@pytest.mark.integration
async def test_every_own_role_holds_the_base_reads(client: AsyncClient, test_db: DbHandles) -> None:
    """A role of only "Approve or turn down requests" still opens the brand's pages: the API
    adds the base reads when the role is made or changed, and to older roles when read."""
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    role = await _create(client, org_id, owner, ["approvals.decide"], name="Approve only")
    assert role["permissions"] == sorted(OWN_ROLE_BASE | {"approvals.decide"})
    listed = (await client.get(f"{base}/roles", headers=auth(owner))).json()
    assert listed["base_permissions"] == sorted(OWN_ROLE_BASE)
    # Leaving the base out of a change keeps it.
    changed = await client.patch(
        f"{base}/roles/{role['id']}",
        json={"permissions": ["approvals.decide", "audit.read"]},
        headers=auth(owner, mfa=True),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["permissions"] == sorted(
        OWN_ROLE_BASE | {"approvals.decide", "audit.read"}
    )
    page = (await client.get(f"{base}/audit?limit=50", headers=auth(owner))).json()
    updated = next(e for e in page["items"] if e["action"] == "custom_role.updated")
    assert (updated["data"]["added"], updated["data"]["removed"]) == (["audit.read"], [])

    # A role saved before the base existed: its holder gets the base reads all the same.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE custom_role SET permissions = ARRAY['approvals.decide'] WHERE id = :r"),
            {"r": role["id"]},
        )
    sub, _ = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(role["id"]))
    )
    h = auth(sub)
    for path in ("", "/brands", "/members", "/governance/pauses"):
        assert (await client.get(f"{base}{path}", headers=h)).status_code == 200, path
    mine = (await client.get("/api/v1/me", headers=h)).json()["memberships"][0]
    assert mine["permissions"] == sorted(OWN_ROLE_BASE | {"approvals.decide"})
    detail = (await client.get(f"{base}/roles/{role['id']}", headers=auth(owner))).json()
    assert detail["permissions"] == sorted(OWN_ROLE_BASE | {"approvals.decide"})
    # Still nothing past the base and the role: no contacts, no members.manage.
    assert (
        await client.post(
            f"{base}/invitations", json={"email": "x@example.test", "role": "viewer"}, headers=h
        )
    ).status_code == 403


@pytest.mark.integration
async def test_a_holder_of_a_role_without_the_base_cannot_make_one(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Nobody puts the base into a role without holding it: a context lacking a base read is
    refused (a custom-role holder always has the base now; this guards the rule itself)."""
    held = frozenset({"members.manage", "approvals.decide", "org.read"})
    with pytest.raises(ProblemError) as err:
        roles.check_grantable(_ctx(held), frozenset({"approvals.decide"}))
    assert err.value.code == "exceeds_own_permissions"
    roles.check_grantable(_ctx(held | OWN_ROLE_BASE), frozenset({"approvals.decide"}))


# --- restoring and the brand rule for roles (t2-04, t2-07) -------------------------------


@pytest.mark.integration
async def test_restoring_someone_whose_own_role_was_retired_is_refused(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    h = auth(owner, mfa=True)
    role = await _create(client, org_id, owner, ["creative.write"], name="Temp role")
    _, member = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(role["id"]))
    )
    removed = await client.patch(f"{base}/members/{member}", json={"status": "revoked"}, headers=h)
    assert removed.status_code == 200, removed.text
    archived = await client.post(f"{base}/roles/{role['id']}/archive", headers=h)
    assert archived.status_code == 200, archived.text

    restore = await client.patch(f"{base}/members/{member}", json={"status": "active"}, headers=h)
    assert (restore.status_code, restore.json()["code"]) == (409, "role_archived")
    listed = {m["id"]: m for m in (await client.get(f"{base}/members", headers=h)).json()}
    assert listed[str(member)]["status"] == "revoked"
    # Restoring with another role in the same change is fine.
    restore = await client.patch(
        f"{base}/members/{member}", json={"status": "active", "role": "viewer"}, headers=h
    )
    assert restore.status_code == 200, restore.text
    assert (restore.json()["status"], restore.json()["role"]) == ("active", "viewer")
    assert restore.json()["custom_role_id"] is None

    # A role still in use restores as it was.
    kept = await _create(client, org_id, owner, ["creative.write"], name="Kept role")
    _, other = await add_member(
        test_db, org_id, owner_id, "custom", custom_role_id=UUID(str(kept["id"]))
    )
    await client.patch(f"{base}/members/{other}", json={"status": "revoked"}, headers=h)
    restore = await client.patch(f"{base}/members/{other}", json={"status": "active"}, headers=h)
    assert restore.status_code == 200, restore.text
    assert restore.json()["custom_role_name"] == "Kept role"


async def _brand(client: AsyncClient, org_id: UUID, owner: str, name: str) -> UUID:
    resp = await client.post(
        f"/api/v1/orgs/{org_id}/brands",
        json={"name": name, "timezone": "Asia/Kolkata"},
        headers=auth(owner),
    )
    assert resp.status_code == 201, resp.text
    return UUID(resp.json()["id"])


@pytest.mark.integration
async def test_a_brand_limited_manager_changes_only_roles_held_on_their_brands(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner, org_id, owner_id = await _org(client)
    base = f"/api/v1/orgs/{org_id}"
    alpha = UUID((await client.get(f"{base}/brands", headers=auth(owner))).json()[0]["id"])
    gamma = await _brand(client, org_id, owner, "Gamma")
    reviewer = await _create(
        client, org_id, owner, ["approvals.decide", "content.approve"], name="Reviewer"
    )
    mine = await _create(client, org_id, owner, ["creative.write"], name="Writer")
    unused = await _create(client, org_id, owner, ["creative.write"], name="Unused")
    await add_member(
        test_db, org_id, owner_id, "custom", [gamma], custom_role_id=UUID(str(reviewer["id"]))
    )
    await add_member(
        test_db, org_id, owner_id, "custom", [alpha], custom_role_id=UUID(str(mine["id"]))
    )
    manager, _ = await add_member(test_db, org_id, owner_id, "admin", [alpha])
    h = auth(manager, mfa=True)

    for resp in (
        await client.patch(
            f"{base}/roles/{reviewer['id']}", json={"permissions": ["approvals.decide"]}, headers=h
        ),
        await client.patch(f"{base}/roles/{reviewer['id']}", json={"name": "Renamed"}, headers=h),
    ):
        assert (resp.status_code, resp.json()["code"]) == (403, "exceeds_own_brands")
    listed = {r["name"]: r for r in (await client.get(f"{base}/roles", headers=h)).json()["custom"]}
    assert listed["Reviewer"]["permissions"] == sorted(
        OWN_ROLE_BASE | {"approvals.decide", "content.approve"}
    )
    assert (listed["Reviewer"]["editable"], listed["Writer"]["editable"]) == (False, True)
    assert listed["Unused"]["editable"] is True
    # Everyone on every brand may change any role they hold all of.
    everyone = {
        r["name"]: r["editable"]
        for r in (await client.get(f"{base}/roles", headers=auth(owner))).json()["custom"]
    }
    assert everyone == {"Reviewer": True, "Writer": True, "Unused": True}

    ok = await client.patch(
        f"{base}/roles/{mine['id']}",
        json={"permissions": ["creative.write", "audit.read"]},
        headers=h,
    )
    assert ok.status_code == 200, ok.text
    # Retiring follows the same rule; a role nobody holds may be retired.
    assert (await client.post(f"{base}/roles/{unused['id']}/archive", headers=h)).status_code == 200


@pytest.mark.integration
async def test_role_holders_are_read_within_the_organization(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Isolation for ``roles.holders_brands``: only the organization's own memberships."""
    owner_a, org_a, owner_a_id = await _org(client)
    owner_b, org_b, owner_b_id = await _org(client)
    role_a = await _create(client, org_a, owner_a, ["creative.write"], name="A role")
    role_b = await _create(client, org_b, owner_b, ["creative.write"], name="B role")
    await add_member(test_db, org_a, owner_a_id, "custom", custom_role_id=UUID(str(role_a["id"])))
    await add_member(test_db, org_b, owner_b_id, "custom", custom_role_id=UUID(str(role_b["id"])))
    ctx = OrgContext(org_id=org_a, actor_type="user", actor_id=owner_a_id, user_id=owner_a_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        found = await roles.holders_brands(session, ctx)
    assert found == {UUID(str(role_a["id"])): [None]}
