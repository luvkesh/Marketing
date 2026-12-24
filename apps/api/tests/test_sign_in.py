import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update

from mos.audit.models import AuditEvent
from mos.connectors import oauth, registry
from mos.connectors.sdk import (
    AccountChoice,
    AuthExpiredError,
    CapabilityProfile,
    PermanentError,
    TokenProver,
    TransientError,
)
from mos.connectors.simulated import SimulatedSocial
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount, IntegrationSignIn
from mos.vault import service as vault
from mos.vault.keys import build_opener
from mos.vault.models import IntegrationCredential
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import decisions, make_org

SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
SETTINGS = Settings(
    environment="ci",
    google_oauth_client_id="client-123.apps.googleusercontent.com",
    google_oauth_client_secret=SecretStr("client-secret-for-tests"),
    oauth_redirect_url="http://localhost:3000/integrations/callback",
)
ACCESS = "ya29.sign-in-test-access"
REFRESH = "1//sign-in-test-refresh"


class FakeAnalytics(SimulatedSocial):
    """A platform reached with a Google sign-in; lists what the test gives it."""

    profile = CapabilityProfile(
        platform="ga4",
        version="test",
        channel="website",
        simulated=False,
        sync_resources=(),
        metrics=(),
        actions=(),
        oauth_provider="google",
        oauth_scopes=(SCOPE,),
    )

    def __init__(self) -> None:
        self.choices: tuple[AccountChoice, ...] = (
            AccountChoice("properties/1", "Main site", "Account: Example"),
            AccountChoice("properties/2", "Blog", "Account: Example"),
        )
        self.seen: list[str] = []
        self.error: Exception | None = None

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        self.seen.append(access_token.get_secret_value())
        if self.error is not None:
            raise self.error
        return self.choices


@dataclass
class Google:
    """The token endpoint, as the tests want it to answer."""

    status: int = 200
    answer: dict[str, Any] = field(
        default_factory=lambda: {
            "access_token": ACCESS,
            "refresh_token": REFRESH,
            "expires_in": 3599,
            "scope": SCOPE,
            "token_type": "Bearer",
        }
    )
    calls: list[dict[str, str]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == oauth.GOOGLE.token_url
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append(form)
        return httpx.Response(self.status, json=self.answer)


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> FakeAnalytics:
    fake = FakeAnalytics()
    monkeypatch.setitem(registry.connectors(), "ga4", fake)
    return fake


@pytest.fixture
def google() -> Google:
    return Google()


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, google: Google
) -> AsyncIterator[AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(google.handler))
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        yield c


def _sign_ins(org: Org) -> str:
    return f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"


async def _start(client: AsyncClient, org: Org, sub: str | None = None) -> tuple[str, str]:
    r = await client.post(_sign_ins(org), json={"platform": "ga4"}, headers=auth(sub or org.owner))
    assert r.status_code == 201, r.text
    body = r.json()
    state = parse_qs(urlsplit(body["authorization_url"]).query)["state"][0]
    return body["sign_in"]["id"], state


async def _complete(
    client: AsyncClient, org: Org, sign_in: str, state: str, **extra: Any
) -> httpx.Response:
    body = {"state": state, "code": "4/auth-code", **extra}
    return await client.post(
        f"{_sign_ins(org)}/{sign_in}/complete", json=body, headers=auth(org.owner)
    )


async def _signed_in(client: AsyncClient, org: Org) -> str:
    sign_in, state = await _start(client, org)
    r = await _complete(client, org, sign_in, state)
    assert r.status_code == 200, r.text
    return sign_in


async def _connect(client: AsyncClient, org: Org, sign_in: str, ref: str) -> httpx.Response:
    return await client.post(
        f"{_sign_ins(org)}/{sign_in}/connect", json={"account_ref": ref}, headers=auth(org.owner)
    )


def _ctx(org: Org) -> OrgContext:
    return OrgContext(org.org_id, "user", org.owner_id, user_id=org.owner_id)


# --- the OAuth client --------------------------------------------------------------------------


def test_pkce_matches_the_rfc_example() -> None:
    # RFC 7636 appendix B.
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert oauth.code_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    fresh = oauth.new_code_verifier()
    assert 43 <= len(fresh) <= 128
    assert oauth.new_state() != oauth.new_state()


def test_the_authorization_url_asks_for_offline_access_with_pkce() -> None:
    app = oauth.OAuthApp("cid", SecretStr("secret"), "https://app.example/integrations/callback")
    url = oauth.authorization_url(
        oauth.GOOGLE, app, (SCOPE, "openid"), state="s" * 20, code_verifier="v" * 50
    )
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == oauth.GOOGLE.authorize_url
    params = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert params == {
        "client_id": "cid",
        "redirect_uri": "https://app.example/integrations/callback",
        "response_type": "code",
        "scope": f"{SCOPE} openid",
        "state": "s" * 20,
        "code_challenge": oauth.code_challenge("v" * 50),
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
    }
    assert "%20" in parts.query
    assert "secret" not in url
    assert oauth.GOOGLE.docs
    assert oauth.GOOGLE.docs_reviewed_on is not None


async def test_token_answers_and_errors() -> None:
    now = datetime(2026, 12, 13, 12, tzinfo=UTC)
    app = oauth.OAuthApp("cid", SecretStr("secret"), "https://app.example/cb")
    google = Google(answer={"access_token": "a", "expires_in": "60", "token_type": "bearer"})
    http = httpx.AsyncClient(transport=httpx.MockTransport(google.handler))
    grant = await oauth.exchange_code(
        http, oauth.GOOGLE, app, code="c", code_verifier="v", requested=(SCOPE,), now=now
    )
    # No scope in the answer means the requested scope (RFC 6749 §5.1).
    assert (grant.scopes, grant.expires_at, grant.refresh_token) == (
        (SCOPE,),
        now + timedelta(seconds=60),
        None,
    )
    assert google.calls[0]["client_secret"] == "secret"  # noqa: S105 - test value

    # A refresh keeps the refresh token when the provider does not rotate it.
    kept = await oauth.refresh(
        http, oauth.GOOGLE, app, refresh_token=SecretStr("r1"), scopes=(SCOPE,), now=now
    )
    assert kept.refresh_token is not None
    assert kept.refresh_token.get_secret_value() == "r1"
    assert google.calls[1] == {
        "grant_type": "refresh_token",
        "refresh_token": "r1",
        "client_id": "cid",
        "client_secret": "secret",
    }

    for status, answer, error in [
        (400, {"error": "invalid_grant"}, AuthExpiredError),
        (401, {"error": "invalid_client"}, PermanentError),
        (503, {}, TransientError),
        (429, {}, TransientError),
        (200, {"token_type": "Bearer"}, PermanentError),
        (200, {"access_token": "a", "token_type": "mac"}, PermanentError),
    ]:
        failing = Google(status=status, answer=answer)
        http = httpx.AsyncClient(transport=httpx.MockTransport(failing.handler))
        with pytest.raises(error) as raised:
            await oauth.refresh(
                http, oauth.GOOGLE, app, refresh_token=SecretStr("r1"), scopes=(), now=now
            )
        assert "r1" not in str(raised.value)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(TransientError):
        await oauth.exchange_code(
            httpx.AsyncClient(transport=httpx.MockTransport(down)),
            oauth.GOOGLE,
            app,
            code="c",
            code_verifier="v",
            requested=(),
            now=now,
        )


async def test_revoking_at_the_provider() -> None:
    seen: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == oauth.GOOGLE.revoke_url
        seen.append(parse_qs(request.content.decode()))
        return httpx.Response(200 if len(seen) == 1 else 400)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = oauth.OAuthApp("cid", SecretStr("secret"), "https://app.example/integrations/callback")
    assert await oauth.revoke(http, oauth.GOOGLE, app, SecretStr("tok")) is True
    assert seen == [{"token": ["tok"]}]
    assert await oauth.revoke(http, oauth.GOOGLE, app, SecretStr("tok")) is False


def test_hosted_sign_in_needs_an_https_redirect() -> None:
    assert oauth.configured_apps(Settings(environment="ci")) == {}
    assert set(oauth.configured_apps(SETTINGS)) == {"google"}
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
    )
    with pytest.raises(ValueError, match="https"):
        oauth.configured_apps(hosted)
    https = hosted.model_copy(
        update={"oauth_redirect_url": "https://app.example/integrations/callback"}
    )
    assert oauth.configured_apps(https) == {}


# --- the sign-in flow --------------------------------------------------------------------------

pytestmark_db = pytest.mark.integration


@pytestmark_db
async def test_a_person_signs_in_and_connects_accounts(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics, google: Google
) -> None:
    org = await make_org(client)
    connectors = (await client.get(f"{org.base}/connectors", headers=auth(org.owner))).json()
    ga4 = next(c for c in connectors if c["platform"] == "ga4")
    assert (ga4["sign_in"], ga4["connectable"]) == ("google", True)

    r = await client.post(_sign_ins(org), json={"platform": "ga4"}, headers=auth(org.owner))
    assert r.status_code == 201, r.text
    started = r.json()
    assert (started["sign_in"]["status"], started["sign_in"]["accounts"]) == ("started", [])
    query = parse_qs(urlsplit(started["authorization_url"]).query)
    assert query["client_id"] == ["client-123.apps.googleusercontent.com"]
    assert query["redirect_uri"] == ["http://localhost:3000/integrations/callback"]
    # openid: the token answer then says whose Google Account granted it.
    assert query["scope"] == [f"{SCOPE} openid"]
    sign_in, state = started["sign_in"]["id"], query["state"][0]
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationSignIn, UUID(sign_in))
        assert row is not None
        assert row.state_hash == oauth.state_hash(state)
        assert state not in row.state_hash

    r = await _complete(client, org, sign_in, state)
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "signed_in"
    assert [(a["account_ref"], a["connected_account_id"]) for a in done["accounts"]] == [
        ("properties/1", None),
        ("properties/2", None),
    ]
    # The code was exchanged with the verifier behind the challenge, and the platform was
    # asked for accounts with the issued token.
    (call,) = google.calls
    assert oauth.code_challenge(call["code_verifier"]) == query["code_challenge"][0]
    assert {k: call[k] for k in ("grant_type", "code", "client_id", "redirect_uri")} == {
        "grant_type": "authorization_code",
        "code": "4/auth-code",
        "client_id": "client-123.apps.googleusercontent.com",
        "redirect_uri": "http://localhost:3000/integrations/callback",
    }
    assert platform.seen == [ACCESS]

    first = await _connect(client, org, sign_in, "properties/1")
    second = await _connect(client, org, sign_in, "properties/2")
    assert (first.status_code, second.status_code) == (201, 201), first.text
    account = first.json()
    assert (account["platform"], account["data_realm"], account["status"]) == (
        "ga4",
        "live",
        "connected",
    )
    assert account["display_name"] == "Main site"
    again = await _connect(client, org, sign_in, "properties/1")
    assert (again.status_code, again.json()["id"]) == (200, account["id"])
    unknown = await _connect(client, org, sign_in, "properties/9")
    assert unknown.json()["code"] == "unknown_account"
    listed = (await client.get(f"{_sign_ins(org)}/{sign_in}", headers=auth(org.owner))).json()
    assert [a["connected_account_id"] for a in listed["accounts"]] == [
        account["id"],
        second.json()["id"],
    ]
    made = [d for d in await decisions(client, org) if d["action_type"] == "integration.connect"]
    assert [d["decision"] for d in made] == ["allow", "allow"]

    # Both accounts read with the one sealed sign-in; only the worker's key ring opens it.
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        accounts = list(
            await s.scalars(select(IntegrationAccount).order_by(IntegrationAccount.account_ref))
        )
        credential_id = accounts[0].credential_id
        assert credential_id is not None
        assert [a.credential_id for a in accounts] == [credential_id, credential_id]
        requests = list(
            await s.scalars(
                select(ActionRequest)
                .where(ActionRequest.action_type == "integration.connect")
                .order_by(ActionRequest.created_at)
            )
        )
        assert [r.payload["sign_in_id"] for r in requests] == [sign_in, sign_in]
        tokens = await vault.reveal(s, _ctx(org), build_opener(SETTINGS), credential_id)
        assert tokens.access_token.get_secret_value() == ACCESS
        assert tokens.refresh_token is not None
        assert tokens.scopes == (SCOPE,)
        events = list(
            await s.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("integration.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.action for e in events] == [
        "integration.sign_in_started",
        "integration.signed_in",
        "integration.connected",
        "integration.connected",
    ]
    for event in events:
        assert ACCESS not in json.dumps(event.data)
        assert REFRESH not in json.dumps(event.data)
        assert state not in json.dumps(event.data)

    # The sign-in is deleted from the vault with the last account using it.
    for a in accounts:
        url = f"{org.base}/brands/{org.brand_id}/integrations/{a.id}/revoke"
        assert (await client.post(url, json={}, headers=auth(org.owner))).is_success
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await s.scalar(select(IntegrationCredential)) is None
        row = await s.get(IntegrationSignIn, UUID(sign_in))
        assert row is not None
        # Without its tokens it cannot connect more: it ends, and says why.
        assert (row.status, row.credential_id, row.error) == (
            "expired",
            None,
            "accounts_disconnected",
        )
    # Still inside its 30 minutes, connecting again asks for a new sign-in, not a crash.
    for ref in ("properties/1", "properties/2"):
        again = await _connect(client, org, sign_in, ref)
        assert (again.status_code, again.json()["code"]) == (409, "sign_in_expired")
    listed = (await client.get(f"{_sign_ins(org)}/{sign_in}", headers=auth(org.owner))).json()
    assert (listed["status"], listed["error"]) == ("expired", "accounts_disconnected")
    assert [a["connected_account_id"] for a in listed["accounts"]] == [None, None]


@pytestmark_db
async def test_a_sign_in_left_without_its_tokens_asks_for_a_new_one(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics
) -> None:
    """A sign-in whose tokens were deleted before disconnecting ended it (older data)."""
    org = await make_org(client)
    sign_in = await _signed_in(client, org)
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationSignIn, UUID(sign_in))
        assert row is not None
        assert row.credential_id is not None
        credential_id = row.credential_id
        row.credential_id = None
        await s.flush()
        await vault.destroy(s, _ctx(org), credential_id, reason="test")
    r = await _connect(client, org, sign_in, "properties/1")
    assert (r.status_code, r.json()["code"]) == (409, "sign_in_expired")
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationSignIn, UUID(sign_in))
        assert row is not None
        assert (row.status, row.error) == ("expired", "accounts_disconnected")
        assert await s.scalar(select(IntegrationAccount)) is None


@pytestmark_db
async def test_a_sign_in_is_single_use_and_personal(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics, google: Google
) -> None:
    org = await make_org(client)
    sign_in, state = await _start(client, org)
    wrong = await _complete(client, org, sign_in, "x" * 43)
    assert (wrong.status_code, wrong.json()["code"]) == (400, "state_mismatch")
    retried = await _complete(client, org, sign_in, state)
    assert (retried.status_code, retried.json()["code"]) == (409, "sign_in_used")
    assert google.calls == []

    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    sign_in, state = await _start(client, org)
    url = f"{_sign_ins(org)}/{sign_in}"
    assert (await client.get(url, headers=auth(admin))).status_code == 404
    stolen = await client.post(
        f"{url}/complete", json={"state": state, "code": "c"}, headers=auth(admin)
    )
    assert stolen.status_code == 404

    declined = await _complete(client, org, sign_in, state, code=None, error="access_denied")
    assert (declined.status_code, declined.json()["code"]) == (409, "sign_in_declined")
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationSignIn, UUID(sign_in))
        assert row is not None
        assert (row.status, row.error, row.code_verifier) == ("failed", "access_denied", None)
    assert google.calls == []
    done = await _connect(client, org, sign_in, "properties/1")
    assert done.json()["code"] == "sign_in_not_ready"


@pytestmark_db
async def test_refused_sign_ins_store_nothing(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics, google: Google
) -> None:
    org = await make_org(client)

    async def attempt() -> httpx.Response:
        sign_in, state = await _start(client, org)
        return await _complete(client, org, sign_in, state)

    google.answer = {**google.answer, "scope": "openid"}
    r = await attempt()
    assert (r.status_code, r.json()["code"]) == (422, "scope_missing")
    assert r.json()["detail"]["missing"] == [SCOPE]

    google.answer = {**google.answer, "scope": SCOPE}
    platform.choices = ()
    r = await attempt()
    assert (r.status_code, r.json()["code"]) == (422, "no_accounts")

    platform.error = TransientError("Analytics is down")
    r = await attempt()
    assert (r.status_code, r.json()["code"]) == (503, "platform_unavailable")

    google.status, google.answer = 400, {"error": "invalid_grant"}
    r = await attempt()
    assert (r.status_code, r.json()["code"]) == (422, "sign_in_failed")

    google.status, google.answer = 500, {}
    r = await attempt()
    assert (r.status_code, r.json()["code"]) == (503, "platform_unavailable")

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await s.scalar(select(IntegrationCredential)) is None
        rows = list(await s.scalars(select(IntegrationSignIn)))
        failed = list(
            await s.scalars(
                select(AuditEvent).where(AuditEvent.action == "integration.sign_in_failed")
            )
        )
    assert {r.status for r in rows} == {"failed"}
    assert len(failed) == 5


@pytestmark_db
async def test_expired_sign_ins_end_and_unused_tokens_are_deleted(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics
) -> None:
    org = await make_org(client)
    past = datetime.now(UTC) - timedelta(minutes=1)

    async def backdate(sign_in: str) -> None:
        async with tenant_session(_ctx(org), test_db.app_maker) as s:
            await s.execute(
                update(IntegrationSignIn)
                .where(IntegrationSignIn.id == UUID(sign_in))
                .values(expires_at=past)
            )

    slow, state = await _start(client, org)
    await backdate(slow)
    late = await _complete(client, org, slow, state)
    assert (late.status_code, late.json()["code"]) == (410, "sign_in_expired")

    unused = await _signed_in(client, org)
    await backdate(unused)
    r = await _connect(client, org, unused, "properties/1")
    assert (r.status_code, r.json()["code"]) == (409, "sign_in_expired")

    used = await _signed_in(client, org)
    assert (await _connect(client, org, used, "properties/1")).status_code == 201
    await backdate(used)
    await _start(client, org)  # expires the brand's sign-ins past their time

    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        rows = {r.id: r for r in await s.scalars(select(IntegrationSignIn))}
        credentials = list(await s.scalars(select(IntegrationCredential)))
        account = await s.scalar(select(IntegrationAccount))
    assert rows[UUID(unused)].status == "expired"
    assert rows[UUID(unused)].credential_id is None
    assert rows[UUID(used)].status == "expired"
    # Kept for the account connected with it.
    assert [c.id for c in credentials] == [rows[UUID(used)].credential_id]
    assert account is not None
    assert account.credential_id == credentials[0].id


@pytestmark_db
async def test_signing_in_again_replaces_an_accounts_sign_in(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics
) -> None:
    org = await make_org(client)
    first = await _signed_in(client, org)
    account = (await _connect(client, org, first, "properties/1")).json()
    second = await _signed_in(client, org)
    again = await _connect(client, org, second, "properties/1")
    assert (again.status_code, again.json()["id"]) == (201, account["id"])
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        credentials = list(await s.scalars(select(IntegrationCredential)))
        row = await s.get(IntegrationSignIn, UUID(second))
        stored = await s.scalar(select(IntegrationAccount))
    assert row is not None
    assert stored is not None
    assert [c.id for c in credentials] == [row.credential_id] == [stored.credential_id]


@pytestmark_db
async def test_who_can_sign_in_and_to_what(
    client: AsyncClient, test_db: DbHandles, platform: FakeAnalytics
) -> None:
    org, other = await make_org(client), await make_org(client)
    simulated = await client.post(
        _sign_ins(org), json={"platform": "simulated_social"}, headers=auth(org.owner)
    )
    assert simulated.json()["code"] == "no_sign_in"
    direct = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": "ga4", "account_ref": "properties.1", "display_name": "x"},
        headers=auth(org.owner),
    )
    assert direct.json()["code"] == "oauth_required"
    for role, status in [("admin", 201), ("marketer", 403), ("analyst", 403)]:
        member, _ = await add_member(test_db, org.org_id, org.owner_id, role)
        r = await client.post(_sign_ins(org), json={"platform": "ga4"}, headers=auth(member))
        assert r.status_code == status, (role, r.text)
    outsider = await client.post(
        _sign_ins(org), json={"platform": "ga4"}, headers=auth(other.owner)
    )
    assert outsider.status_code == 404
    sign_in = await _signed_in(client, org)
    foreign = await client.get(f"{_sign_ins(other)}/{sign_in}", headers=auth(other.owner))
    assert foreign.status_code == 404


@pytestmark_db
async def test_sign_in_is_off_until_a_client_is_configured(
    test_db: DbHandles, s3_store: S3ObjectStore, platform: FakeAnalytics
) -> None:
    async for client in make_client(test_db, store=s3_store):
        org = await make_org(client)
        connectors = (await client.get(f"{org.base}/connectors", headers=auth(org.owner))).json()
        ga4 = next(c for c in connectors if c["platform"] == "ga4")
        assert (ga4["sign_in"], ga4["connectable"]) == ("google", False)
        r = await client.post(_sign_ins(org), json={"platform": "ga4"}, headers=auth(org.owner))
        assert (r.status_code, r.json()["code"]) == (422, "sign_in_not_configured")
