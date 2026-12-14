"""Revoking a platform grant when the last account using it is disconnected.

Google and Meta withdraw everything a person granted the app, so a grant is revoked only
when no other stored sign-in, in any organization, belongs to the same person."""

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.connectors import oauth, registry
from mos.connectors.sdk import TransientError
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution
from mos.integrations import credentials
from mos.integrations.models import IntegrationAccount
from mos.integrations.sign_in import subject_hash
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import SignInReleaseReport, SignInReleaseRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import SignInReleaseWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from mos.vault import service as vault
from mos.vault.keys import build_opener, build_sealer
from mos.vault.models import IntegrationCredential
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import make_org
from tests.test_outbox_relay import drain
from tests.test_sign_in import ACCESS, REFRESH, SCOPE, SETTINGS, FakeAnalytics

pytestmark = pytest.mark.integration

KEYED = SETTINGS.model_copy(update={"sign_in_subject_key": SecretStr("subject-key-for-tests")})
CLIENT_ID = "client-123.apps.googleusercontent.com"


def id_token(sub: str, *, aud: object = CLIENT_ID, iss: str = "https://accounts.google.com") -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256'})}.{part({'iss': iss, 'aud': aud, 'sub': sub})}.signature"


@dataclass
class Google:
    """The token and revoke endpoints. ``person`` is whose Google Account signs in."""

    # Unique per test: the shared test database keeps other tests' sign-ins.
    person: str = field(default_factory=lambda: str(uuid7().int))
    revoke_status: int = 200
    revoked: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if str(request.url) == oauth.GOOGLE.revoke_url:
            self.revoked.append(form["token"])
            return httpx.Response(self.revoke_status)
        assert str(request.url) == oauth.GOOGLE.token_url
        return httpx.Response(
            200,
            json={
                "access_token": ACCESS,
                "refresh_token": REFRESH,
                "expires_in": 3599,
                "scope": f"{SCOPE} openid",
                "token_type": "Bearer",
                "id_token": id_token(self.person),
            },
        )


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> FakeAnalytics:
    fake = FakeAnalytics()
    monkeypatch.setitem(registry.connectors(), "ga4", fake)
    return fake


@pytest.fixture
def google() -> Google:
    return Google()


@pytest.fixture
def http(google: Google) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(google.handler))


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=KEYED, oauth_http=http):
        yield c


@pytest.fixture
def worker(http: httpx.AsyncClient) -> credentials.CredentialAccess:
    return credentials.CredentialAccess(
        build_opener(KEYED), build_sealer(KEYED), http, oauth.configured_apps(KEYED)
    )


def _ctx(org: Org) -> OrgContext:
    return OrgContext(org.org_id, "user", org.owner_id, user_id=org.owner_id)


def _system(org: Org) -> OrgContext:
    return OrgContext(org.org_id, "system", None)


async def _connected(client: AsyncClient, org: Org, ref: str = "properties/1") -> str:
    base = f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"
    r = await client.post(base, json={"platform": "ga4"}, headers=auth(org.owner))
    assert r.status_code == 201, r.text
    sign_in = r.json()["sign_in"]["id"]
    state = parse_qs(urlsplit(r.json()["authorization_url"]).query)["state"][0]
    r = await client.post(
        f"{base}/{sign_in}/complete", json={"state": state, "code": "4/c"}, headers=auth(org.owner)
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{base}/{sign_in}/connect", json={"account_ref": ref}, headers=auth(org.owner)
    )
    assert r.status_code == 201, r.text
    account_id: str = r.json()["id"]
    return account_id


async def _revoke(client: AsyncClient, org: Org, account_id: str) -> None:
    url = f"{org.base}/brands/{org.brand_id}/integrations/{account_id}/revoke"
    r = await client.post(url, json={}, headers=auth(org.owner))
    assert r.is_success, r.text


async def _released(test_db: DbHandles, org: Org) -> UUID:
    """The sign-in the API handed to the worker, after checking what it recorded."""
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        (event,) = await s.scalars(
            select(OutboxEvent).where(OutboxEvent.event_type == "integration.sign_in_released")
        )
        assert await s.get(IntegrationCredential, event.entity_id) is not None
        execution = await s.scalar(
            select(ActionExecution).order_by(ActionExecution.started_at.desc()).limit(1)
        )
        assert execution is not None
        assert "handed to the connector worker" in (execution.verification_detail or "")
    assert event.data["provider"] == "google"
    assert UUID(event.data["action_request_id"])
    return event.entity_id


async def _outcome(test_db: DbHandles, org: Org, credential_id: UUID) -> str:
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await s.get(IntegrationCredential, credential_id) is None
        (event,) = await s.scalars(
            select(AuditEvent).where(
                AuditEvent.action == "integration.sign_in_released",
                AuditEvent.entity_id == credential_id,
            )
        )
    assert ACCESS not in json.dumps(event.data)
    assert REFRESH not in json.dumps(event.data)
    outcome: str = event.data["outcome"]
    return outcome


# --- whose grant it is ---------------------------------------------------------------------


async def test_google_and_meta_say_whose_grant_it_is() -> None:
    app = oauth.OAuthApp(CLIENT_ID, SecretStr("secret"), "https://app.example/callback")
    url = oauth.authorization_url(oauth.GOOGLE, app, (SCOPE,), state="s" * 20, code_verifier="v")
    assert parse_qs(urlsplit(url).query)["scope"] == [f"{SCOPE} openid"]
    meta_app = oauth.OAuthApp("1234", SecretStr("meta-secret"), "https://app.example/callback")
    url = oauth.authorization_url(
        oauth.META, meta_app, ("read_insights",), state="s" * 20, code_verifier="v"
    )
    assert parse_qs(urlsplit(url).query)["scope"] == ["read_insights"]

    def subject(token: object) -> str | None:
        return oauth.id_token_subject({"id_token": token}, app)

    assert subject(id_token("42")) == "42"
    assert subject(id_token("42", aud=["other", CLIENT_ID])) == "42"
    assert subject(id_token("42", iss="accounts.google.com")) == "42"
    assert subject(id_token("42", aud="another-client")) is None
    assert subject(id_token("42", iss="https://evil.example")) is None
    assert subject(id_token("")) is None
    assert subject("not.a-token") is None
    assert subject("a.!!!.c") is None
    assert subject(None) is None

    seen: list[dict[str, str]] = []
    me_status = 200

    def graph(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        path = request.url.path.removeprefix(f"/{oauth.GRAPH_VERSION}")
        seen.append({"path": path, **params})
        if path == "/oauth/access_token":
            return httpx.Response(200, json={"access_token": "EAAlong", "expires_in": 5183944})
        if path == "/me/permissions":
            return httpx.Response(
                200, json={"data": [{"permission": "read_insights", "status": "granted"}]}
            )
        assert path == "/me"
        return httpx.Response(me_status, json={"id": "10223344556677"})

    meta = httpx.AsyncClient(transport=httpx.MockTransport(graph))
    now = datetime.now(UTC)

    async def exchange() -> oauth.Grant:
        return await oauth.exchange_code(
            meta,
            oauth.META,
            meta_app,
            code="c",
            code_verifier="v",
            requested=("read_insights",),
            now=now,
        )

    assert (await exchange()).subject == "10223344556677"
    me = seen[-1]
    assert (me["fields"], me["access_token"]) == ("id", "EAAlong")
    prove = oauth.token_prover(oauth.META, meta_app)
    assert prove is not None
    assert me["appsecret_proof"] == prove(SecretStr("EAAlong")).get_secret_value()
    me_status = 500
    # Not knowing whose grant it is never stops a sign-in; it is just never revoked at Meta.
    assert (await exchange()).subject is None

    # The same person gets the same hash per provider; no key, no hash.
    key = SecretStr("k")
    assert subject_hash(key, "google", "42") == subject_hash(key, "google", "42")
    assert subject_hash(key, "google", "42") != subject_hash(key, "meta", "42")
    assert subject_hash(key, "google", "42") != subject_hash(SecretStr("k2"), "google", "42")
    assert subject_hash(None, "google", "42") is None
    assert subject_hash(key, "google", None) is None


async def test_revoking_at_google_and_meta() -> None:
    answers: list[httpx.Response] = []
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return answers.pop(0)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = oauth.OAuthApp("1234", SecretStr("meta-secret"), "https://app.example/callback")
    token = SecretStr("EAAtoken")
    answers[:] = [httpx.Response(200, json={"success": True}), httpx.Response(200, json=True)]
    assert await oauth.revoke(http, oauth.META, app, token) is True
    assert await oauth.revoke(http, oauth.META, app, token) is True
    sent = requests[0]
    assert (sent.method, sent.url.path) == ("DELETE", f"/{oauth.GRAPH_VERSION}/me/permissions")
    assert sent.url.params["access_token"] == token.get_secret_value()
    assert sent.url.params["appsecret_proof"]
    # An invalid token is refused; the caller deletes its copy anyway.
    answers[:] = [
        httpx.Response(400, json={"error": {"type": "OAuthException", "code": 190}}),
        httpx.Response(200, json={"success": False}),
    ]
    assert await oauth.revoke(http, oauth.META, app, token) is False
    assert await oauth.revoke(http, oauth.META, app, token) is False
    for status in (429, 503):
        answers[:] = [httpx.Response(status)]
        with pytest.raises(TransientError):
            await oauth.revoke(http, oauth.GOOGLE, app, token)


# --- holders across organizations ------------------------------------------------------------


async def test_other_holders_are_counted_across_organizations_and_nothing_else_is_seen(
    client: AsyncClient, test_db: DbHandles
) -> None:
    first, second = await make_org(client), await make_org(client)
    tokens = vault.OAuthTokens(SecretStr("a"), SecretStr("r"), None, (SCOPE,))
    sealer = build_sealer(KEYED)
    person = subject_hash(KEYED.sign_in_subject_key, "google", "7")
    stored: dict[str, UUID] = {}
    for name, org, hashed in (
        ("first", first, person),
        ("second", second, person),
        ("unknown", first, None),
    ):
        async with tenant_session(_ctx(org), test_db.app_maker) as s:
            made = await vault.store(
                s,
                _ctx(org),
                sealer,
                tokens,
                brand_id=org.brand_id,
                provider="google",
                subject_hash=hashed,
            )
            stored[name] = made.id
    async with tenant_session(_ctx(first), test_db.app_maker) as s:
        assert await vault.other_holders(s, stored["first"]) == 1
        assert await vault.other_holders(s, stored["unknown"]) is None
        status = await vault.status(s, stored["first"])
        assert status is not None
        assert status.subject_known
        # The count is all that crosses organizations: the other row stays invisible.
        assert await s.get(IntegrationCredential, stored["second"]) is None
        assert (
            await s.scalar(
                text("SELECT mos_sign_in_holders('meta', :h, gen_random_uuid())"), {"h": person}
            )
            == 0
        )
    async with tenant_session(_ctx(second), test_db.app_maker) as s:
        assert await vault.destroy(s, _ctx(second), stored["second"], reason="test")
    async with tenant_session(_ctx(first), test_db.app_maker) as s:
        assert await vault.other_holders(s, stored["first"]) == 0
    # The function's owner reads through its own policy even where row security applies
    # to it (a non-superuser owner, as in AWS).
    fn = "mos_sign_in_holders(text, text, uuid)"
    async with test_db.owner_engine.connect() as conn:
        owners = await conn.scalar(
            text(
                "SELECT p.roles @> ARRAY[pg_get_userbyid(f.proowner)]::name[] "
                "FROM pg_policies p, pg_proc f "
                "WHERE p.policyname = 'sign_in_holders' AND f.proname = 'mos_sign_in_holders'"
            )
        )
        assert owners is True
        can = "SELECT has_function_privilege(:role, :fn, 'EXECUTE')"
        assert await conn.scalar(text(can), {"role": "mos_app", "fn": fn})
        assert not await conn.scalar(text(can), {"role": "mos_relay", "fn": fn})


# --- the release ---------------------------------------------------------------------------------


async def test_the_last_disconnect_revokes_the_grant_at_google(
    client: AsyncClient,
    test_db: DbHandles,
    platform: FakeAnalytics,
    google: Google,
    worker: credentials.CredentialAccess,
) -> None:
    org = await make_org(client)
    first = await _connected(client, org, "properties/1")
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, UUID(first))
        assert row is not None
        assert row.credential_id is not None
        stored = await s.get(IntegrationCredential, row.credential_id)
        assert stored is not None
        assert stored.subject_hash == subject_hash(
            KEYED.sign_in_subject_key, "google", google.person
        )
        assert google.person not in (stored.subject_hash or "")

    await _revoke(client, org, first)
    credential_id = await _released(test_db, org)
    # While the provider is down the worker retries; the sign-in stays until it is done.
    google.revoke_status = 503
    with pytest.raises(TransientError):
        async with tenant_session(_system(org), test_db.app_maker) as s:
            await credentials.release(s, _system(org), worker, credential_id)
    async with tenant_session(_ctx(org), test_db.app_maker) as s:
        assert await s.get(IntegrationCredential, credential_id) is not None

    google.revoke_status = 200
    async with tenant_session(_system(org), test_db.app_maker) as s:
        outcome = await credentials.release(s, _system(org), worker, credential_id)
    assert outcome == "revoked"
    # The refresh token was revoked, which withdraws the grant; then the copy was deleted.
    assert google.revoked == [REFRESH, REFRESH]
    assert await _outcome(test_db, org, credential_id) == "revoked"
    async with tenant_session(_system(org), test_db.app_maker) as s:
        assert await credentials.release(s, _system(org), worker, credential_id) == "gone"


async def test_a_grant_another_sign_in_uses_is_left_in_place(
    client: AsyncClient,
    test_db: DbHandles,
    platform: FakeAnalytics,
    google: Google,
    worker: credentials.CredentialAccess,
) -> None:
    # The same Google Account signed in for two organizations.
    ours, theirs = await make_org(client), await make_org(client)
    account = await _connected(client, ours)
    await _connected(client, theirs)
    await _revoke(client, ours, account)
    credential_id = await _released(test_db, ours)
    async with tenant_session(_system(ours), test_db.app_maker) as s:
        assert await credentials.release(s, _system(ours), worker, credential_id) == "shared"
    assert google.revoked == []
    assert await _outcome(test_db, ours, credential_id) == "shared"
    async with tenant_session(_ctx(theirs), test_db.app_maker) as s:
        (kept,) = await s.scalars(select(IntegrationCredential))
        assert kept.subject_hash is not None

    # Given up after the retries: deleted without trying the provider again.
    google.person = str(uuid7().int)
    other = await make_org(client)
    account = await _connected(client, other)
    await _revoke(client, other, account)
    credential_id = await _released(test_db, other)
    async with tenant_session(_system(other), test_db.app_maker) as s:
        assert (
            await credentials.release(s, _system(other), worker, credential_id, give_up=True)
            == "unreachable"
        )
    assert google.revoked == []
    assert await _outcome(test_db, other, credential_id) == "unreachable"


async def test_without_a_subject_key_sign_ins_are_only_deleted(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient, platform: FakeAnalytics
) -> None:
    async for plain in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        org = await make_org(plain)
        account = await _connected(plain, org)
        await _revoke(plain, org, account)
        async with tenant_session(_ctx(org), test_db.app_maker) as s:
            assert await s.scalar(select(IntegrationCredential)) is None
            released = await s.scalar(
                select(OutboxEvent).where(OutboxEvent.event_type == "integration.sign_in_released")
            )
            assert released is None


# --- the workflow --------------------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def queues() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.fixture
async def workers(
    temporal_client: Client,
    queues: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    worker: credentials.CredentialAccess,
) -> AsyncIterator[None]:
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None)
    # Only the connectors pool can open sign-ins.
    opening = Dependencies(test_db.app_maker, s3_store, None, credentials=worker)
    async with (
        build_worker(temporal_client, queues, "orchestration", deps),
        build_worker(temporal_client, queues, "connectors", opening),
    ):
        yield


@pytest.mark.temporal
@pytest.mark.usefixtures("workers")
async def test_the_relay_starts_the_release_and_it_gives_up_on_a_failing_provider(
    client: AsyncClient,
    test_db: DbHandles,
    platform: FakeAnalytics,
    google: Google,
    temporal_client: Client,
    queues: Settings,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    org = await make_org(client)
    await _revoke(client, org, await _connected(client, org))
    credential_id = await _released(test_db, org)
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(queues, "orchestration"), maxlen=100)
    try:
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = SignInReleaseRequest(org_id=org.org_id, credential_id=credential_id)
        handle = temporal_client.get_workflow_handle_for(
            SignInReleaseWorkflow.run, request.workflow_id
        )
        report: SignInReleaseReport = await asyncio.wait_for(handle.result(), timeout=60)
    finally:
        await redis.delete(stream_key(org.org_id))
        await redis.aclose()
    assert report.outcome == "revoked"
    assert google.revoked == [REFRESH]
    assert await _outcome(test_db, org, credential_id) == "revoked"

    # A provider that stays down: after the attempts, the sign-in is deleted anyway.
    google.person, google.revoke_status = str(uuid7().int), 503
    other = await make_org(client)
    await _revoke(client, other, await _connected(client, other))
    credential_id = await _released(test_db, other)
    request = SignInReleaseRequest(
        org_id=other.org_id, credential_id=credential_id, retry_seconds=1, attempts=2
    )
    report = await asyncio.wait_for(
        temporal_client.execute_workflow(
            SignInReleaseWorkflow.run,
            request,
            id=request.workflow_id,
            task_queue=task_queue(queues, "orchestration"),
        ),
        timeout=60,
    )
    assert report.outcome == "unreachable"
    assert google.revoked == [REFRESH, REFRESH, REFRESH]
    assert await _outcome(test_db, other, credential_id) == "unreachable"
