"""HTTP-level tests: authentication, cross-tenant access, role matrix, owner rules."""

import time
from collections.abc import AsyncIterator
from uuid import UUID

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text

from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.iam.auth import TokenVerifier, verifier_from_settings
from mos.iam.models import Membership
from mos.main import create_app
from tests.conftest import DbHandles, make_user

pytestmark = pytest.mark.integration

ISSUER, AUDIENCE = "https://idp.test", "mos-api"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(sub: str, email: str | None = None, **overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": sub,
        "iat": now,
        "exp": now + 600,
        "email": email if email is not None else f"{sub}@example.test",
    }
    key = overrides.pop("key", _KEY)
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256")  # type: ignore[arg-type]


def auth(sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(sub)}"}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _t: _KEY.public_key()
    )
    app = create_app(Settings(environment="ci"), {}, verifier=verifier, maker=test_db.app_maker)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _sub() -> str:
    return f"u{time.time_ns()}"


async def _new_org(client: AsyncClient, sub: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/orgs", json={"name": f"Org {sub}", "brand_name": "Main"}, headers=auth(sub)
    )
    assert resp.status_code == 201, resp.text
    org: dict[str, str] = resp.json()
    return org


# --- authentication ------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "not-a-jwt",
        token("x", key=_OTHER_KEY),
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
        verifier_from_settings(Settings(environment="production", auth_dev_secret=SecretStr("x")))


async def test_first_login_provisions_user_and_org_flow(client: AsyncClient) -> None:
    sub = _sub()
    me = (await client.get("/api/v1/me", headers=auth(sub))).json()
    assert me["memberships"] == []
    org = await _new_org(client, sub)
    me = (await client.get("/api/v1/me", headers=auth(sub))).json()
    assert me["memberships"] == [
        {"organization_id": org["id"], "organization_name": org["name"], "role": "owner"}
    ]
    brands = (await client.get(f"/api/v1/orgs/{org['id']}/brands", headers=auth(sub))).json()
    assert [b["name"] for b in brands] == ["Main"]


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
    org = await _new_org(client, owner)
    await client.get("/api/v1/me", headers=auth(outsider))
    resp = await client.request(
        method, f"/api/v1/orgs/{org['id']}{path}", headers=auth(outsider), json={"name": "x"}
    )
    assert resp.status_code == 404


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


async def _add_member(
    test_db: DbHandles, org_id: UUID, owner_id: UUID, role: str, brand_ids: list[UUID] | None = None
) -> tuple[str, UUID]:
    sub = _sub()
    user = await make_user(test_db, f"{sub}@example.test")
    user_ctx = OrgContext(org_id=org_id, actor_type="user", actor_id=owner_id, user_id=owner_id)
    async with tenant_session(user_ctx, test_db.app_maker) as session:
        m = Membership(
            organization_id=org_id, user_id=user.id, role=role, status="active", brand_ids=brand_ids
        )
        session.add(m)
        await session.flush()
        membership_id = m.id
    # make_user sets issuer test.invalid; align identity with our token issuer
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE app_user SET oidc_issuer = :i, oidc_subject = :s WHERE id = :u"),
            {"i": ISSUER, "s": sub, "u": user.id},
        )
    return sub, membership_id


async def _owner_id(client: AsyncClient, sub: str) -> UUID:
    return UUID((await client.get("/api/v1/me", headers=auth(sub))).json()["id"])


@pytest.mark.parametrize("role", list(ROLE_EXPECTATIONS))
async def test_role_matrix(client: AsyncClient, test_db: DbHandles, role: str) -> None:
    owner = _sub()
    org = await _new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await _owner_id(client, owner)
    sub, _ = await _add_member(test_db, org_id, owner_id, role)
    _, target = await _add_member(test_db, org_id, owner_id, "viewer")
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
    org = await _new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await _owner_id(client, owner)
    base = f"/api/v1/orgs/{org_id}/members"
    members = (await client.get(base, headers=auth(owner))).json()
    own_membership = members[0]["id"]

    resp = await client.patch(
        f"{base}/{own_membership}", json={"role": "admin"}, headers=auth(owner)
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "last_owner"

    admin_sub, _ = await _add_member(test_db, org_id, owner_id, "admin")
    resp = await client.patch(
        f"{base}/{own_membership}", json={"status": "revoked"}, headers=auth(admin_sub)
    )
    assert resp.status_code == 403
    _, viewer = await _add_member(test_db, org_id, owner_id, "viewer")
    resp = await client.patch(f"{base}/{viewer}", json={"role": "owner"}, headers=auth(admin_sub))
    assert resp.status_code == 403
    resp = await client.patch(f"{base}/{viewer}", json={"role": "owner"}, headers=auth(owner))
    assert resp.status_code == 200
    resp = await client.patch(
        f"{base}/{own_membership}", json={"role": "admin"}, headers=auth(owner)
    )
    assert resp.status_code == 200  # another owner now exists


async def test_brand_scoped_member(client: AsyncClient, test_db: DbHandles) -> None:
    owner = _sub()
    org = await _new_org(client, owner)
    org_id = UUID(org["id"])
    owner_id = await _owner_id(client, owner)
    base = f"/api/v1/orgs/{org_id}/brands"
    main = (await client.get(base, headers=auth(owner))).json()[0]
    other = (await client.post(base, json={"name": "Second"}, headers=auth(owner))).json()
    sub, _ = await _add_member(test_db, org_id, owner_id, "marketer", [UUID(main["id"])])

    listed = (await client.get(base, headers=auth(sub))).json()
    assert [b["id"] for b in listed] == [main["id"]]
    assert (await client.get(f"{base}/{main['id']}", headers=auth(sub))).status_code == 200
    assert (await client.get(f"{base}/{other['id']}", headers=auth(sub))).status_code == 404


async def test_audit_pagination_and_verify(client: AsyncClient) -> None:
    owner = _sub()
    org = await _new_org(client, owner)
    base = f"/api/v1/orgs/{org['id']}"
    for i in range(3):
        await client.patch(base, json={"legal_name": f"L{i}"}, headers=auth(owner))
    page = (await client.get(f"{base}/audit?limit=4", headers=auth(owner))).json()
    assert [e["seq"] for e in page["items"]] == [1, 2, 3, 4]
    assert page["next_after_seq"] == 4
    page2 = (await client.get(f"{base}/audit?after_seq=4", headers=auth(owner))).json()
    assert [e["action"] for e in page2["items"]] == ["organization.updated"] * 2
    assert page2["next_after_seq"] is None
    report = (await client.get(f"{base}/audit/verify", headers=auth(owner))).json()
    assert report == {"ok": True, "events_checked": 6, "first_broken_seq": None}


async def test_validation_errors_are_problem_json(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/orgs", json={"name": ""}, headers=auth(_sub()))
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_failed"
