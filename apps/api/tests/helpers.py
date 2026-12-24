"""Shared HTTP test helpers: signed tokens and an app wired to the test database."""

import time
from collections.abc import AsyncIterator, Mapping
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.connectors.stock import Library
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.malware import Scanner
from mos.core.storage import ObjectStore
from mos.governance import service as governance
from mos.governance.autonomy import Proposed
from mos.iam.auth import TokenVerifier, Verifier
from mos.iam.code_senders import Channel, CodeSender
from mos.iam.models import Membership
from mos.iam.two_step import SecondFactors
from mos.knowledge.embeddings import Embedder
from mos.main import create_app
from tests.conftest import DbHandles, make_user
from tests.doubles import EICAR, ScriptedScanner, SwitchableEmbedder

__all__ = ["EICAR", "ScriptedScanner", "SwitchableEmbedder"]

ISSUER, AUDIENCE, ADMIN_AUDIENCE = "https://idp.test", "mos-api", "mos-admin"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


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
    key = overrides.pop("key", KEY)
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256")  # type: ignore[arg-type]


def auth(sub: str, *, mfa: bool = False) -> dict[str, str]:
    """``mfa``: the person signed in just now with a second factor (MFA step-up)."""
    signed = token(sub, auth_time=int(time.time()), amr=["pwd", "mfa"]) if mfa else token(sub)
    return {"Authorization": f"Bearer {signed}"}


def admin_auth(sub: str, *, mfa: bool = True) -> dict[str, str]:
    """A token for the platform admin API (its own audience)."""
    signed = (
        token(sub, aud=ADMIN_AUDIENCE, auth_time=int(time.time()), amr=["pwd", "mfa"])
        if mfa
        else token(sub, aud=ADMIN_AUDIENCE)
    )
    return {"Authorization": f"Bearer {signed}"}


def new_sub() -> str:
    return f"u{time.time_ns()}"


async def make_client(
    test_db: DbHandles,
    *,
    store: ObjectStore | None = None,
    scanner: Scanner | None = None,
    embedder: Embedder | None = None,
    settings: Settings | None = None,
    oauth_http: httpx.AsyncClient | None = None,
    platform_maker: async_sessionmaker[AsyncSession] | None = None,
    second_factors: SecondFactors | None = None,
    verifier: Verifier | None = None,
    code_senders: Mapping[Channel, CodeSender] | None = None,
    stock_http: httpx.AsyncClient | None = None,
    stock_libraries: Mapping[str, Library] | None = None,
) -> AsyncIterator[AsyncClient]:
    verifier = verifier or TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _t: KEY.public_key()
    )
    admin_verifier = TokenVerifier(
        issuer=ISSUER, audience=ADMIN_AUDIENCE, key_resolver=lambda _t: KEY.public_key()
    )
    app = create_app(
        settings or Settings(environment="ci"),
        {},
        verifier=verifier,
        admin_verifier=admin_verifier,
        maker=test_db.app_maker,
        platform_maker=platform_maker,
        store=store,
        scanner=scanner,
        embedder=embedder,
        oauth_http=oauth_http,
        second_factors=second_factors,
        code_senders=code_senders,
        stock_http=stock_http,
        # No test reaches a real stock library unless it brings its own.
        stock_libraries=stock_libraries if stock_libraries is not None else {},
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def new_org(client: AsyncClient, sub: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/orgs", json={"name": f"Org {sub}", "brand_name": "Main"}, headers=auth(sub)
    )
    assert resp.status_code == 201, resp.text
    org: dict[str, str] = resp.json()
    return org


async def user_id_of(client: AsyncClient, sub: str) -> UUID:
    return UUID((await client.get("/api/v1/me", headers=auth(sub))).json()["id"])


async def first_brand(client: AsyncClient, sub: str, org_id: str) -> str:
    brands = (await client.get(f"/api/v1/orgs/{org_id}/brands", headers=auth(sub))).json()
    return str(brands[0]["id"])


async def add_member(
    test_db: DbHandles,
    org_id: UUID,
    owner_id: UUID,
    role: str,
    brand_ids: list[UUID] | None = None,
    *,
    custom_role_id: UUID | None = None,
) -> tuple[str, UUID]:
    sub = new_sub()
    user = await make_user(test_db, f"{sub}@example.test")
    ctx = OrgContext(org_id=org_id, actor_type="user", actor_id=owner_id, user_id=owner_id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        m = Membership(
            organization_id=org_id,
            user_id=user.id,
            role=role,
            status="active",
            brand_ids=brand_ids,
            custom_role_id=custom_role_id,
        )
        session.add(m)
        await session.flush()
        membership_id = m.id
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE app_user SET oidc_issuer = :i, oidc_subject = :s WHERE id = :u"),
            {"i": ISSUER, "s": sub, "u": user.id},
        )
    return sub, membership_id


async def upload_document(
    client: AsyncClient,
    base: str,
    owner: str,
    data: bytes,
    content_type: str = "text/plain",
    *,
    declared_size: int | None = None,
    filename: str = "doc.txt",
    source: str | None = "own",
) -> dict[str, object]:
    body: dict[str, object] = {
        "title": "Doc",
        "filename": filename,
        "content_type": content_type,
        "size_bytes": declared_size or len(data),
    }
    if source is not None:
        body["source"] = source
    r = await client.post(
        f"{base}/knowledge/documents",
        json=body,
        headers=auth(owner),
    )
    assert r.status_code == 201, r.text
    ticket = r.json()["upload"]
    async with httpx.AsyncClient() as s3:
        put = await s3.post(
            ticket["url"], data=ticket["fields"], files={"file": ("doc", data, content_type)}
        )
    assert put.status_code in {200, 201, 204}, put.text
    doc_id = r.json()["document"]["id"]
    done = await client.post(f"{base}/knowledge/documents/{doc_id}/complete", headers=auth(owner))
    assert done.status_code == 202, done.text
    doc: dict[str, object] = (
        await client.get(f"{base}/knowledge/documents/{doc_id}", headers=auth(owner))
    ).json()
    return doc


async def set_level(
    session: AsyncSession,
    ctx: OrgContext,
    level: int,
    *,
    brand_id: UUID | None = None,
    department: str | None = None,
    channel: str | None = None,
    action_type: str | None = None,
) -> None:
    """Sets an autonomy level as a person does: preview it, acknowledge it, set it."""
    proposed = Proposed(level, brand_id, department, channel, action_type)
    found = await governance.preview_autonomy(session, ctx, proposed)
    await governance.set_autonomy(
        session,
        ctx,
        level=level,
        brand_id=brand_id,
        department=department,
        channel=channel,
        action_type=action_type,
        acknowledged=found.digest,
    )
