"""Meta sign-in and the Facebook Pages insights connector (backlog 2.5.3, 2.6.5).

Meta's answers follow the official shapes (manual login flow, long-lived tokens,
/me/permissions, /me/accounts, Page insights; read 2026-12-13, links on the provider and the
connector profile). No test reaches Meta.
"""

import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from temporalio.exceptions import ApplicationError

from mos.connectors import oauth, registry
from mos.connectors.facebook_pages import FacebookPages, parse
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
)
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.orchestration.activities import SyncActivities
from mos.orchestration.types import SyncRequest
from mos.vault import service as vault
from mos.vault.keys import build_opener, build_sealer
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, check_sync
from tests.helpers import auth, make_client
from tests.test_api_integrations import make_org

SETTINGS = Settings(
    environment="ci",
    meta_app_id="1234567890",
    meta_app_secret=SecretStr("meta-app-secret-for-tests"),
    oauth_redirect_url="http://localhost:3000/integrations/callback",
)
SHORT = "EAAshort-lived-user-token"
LONG = "EAAlong-lived-user-token"
PERSON = "10223344556677"
PAGE_TOKEN = "EAApage-token"  # noqa: S105 - a test value
PAGE = "101010"
SCOPES = ("pages_show_list", "pages_read_engagement", "read_insights", "pages_manage_posts")
WINDOW = SyncWindow(date(2026, 11, 1), date(2026, 11, 3))
GRAPH = "https://graph.facebook.com/v26.0"


def proof(token: str) -> str:
    """Meta's appsecret_proof: HMAC-SHA256 of the token keyed with the app secret."""
    secret = SETTINGS.meta_app_secret
    assert secret is not None
    return hmac.new(secret.get_secret_value().encode(), token.encode(), hashlib.sha256).hexdigest()


def take_proof(q: dict[str, str], signed: list[tuple[str, bool]], path: str) -> None:
    """Checks a call's proof against its own token and notes whether it was signed."""
    given = q.pop("appsecret_proof", None)
    if given is not None:
        assert given == proof(q["access_token"]), "a proof for another token"
    if "access_token" in q and path != "oauth/access_token":
        signed.append((path, given is not None))


def insights(*values: tuple[str, list[tuple[str, Any]]], period: str = "day") -> dict[str, Any]:
    return {
        "data": [
            {
                "name": name,
                "period": period,
                "values": [{"value": v, "end_time": t} for t, v in rows],
                "title": name,
                "description": "",
                "id": f"{PAGE}/insights/{name}/{period}",
            }
            for name, rows in values
        ],
        "paging": {
            "previous": f"{GRAPH}/{PAGE}/insights?access_token={PAGE_TOKEN}&since=1",
            "next": f"{GRAPH}/{PAGE}/insights?access_token={PAGE_TOKEN}&since=2",
        },
    }


DEFAULT_INSIGHTS = insights(
    (
        "page_media_view",
        [("2026-11-02T08:00:00+0000", 900), ("2026-11-04T08:00:00+0000", 0)],
    ),
    (
        "page_total_media_view_unique",
        [("2026-11-02T08:00:00+0000", 400), ("2026-11-04T08:00:00+0000", 0)],
    ),
    (
        "page_post_engagements",
        [("2026-11-02T08:00:00+0000", 37), ("2026-11-04T08:00:00+0000", 2)],
    ),
)


@dataclass
class Meta:
    """Meta's login, Graph and Page insights endpoints, as each test wants them."""

    declined: tuple[str, ...] = ()
    insights: dict[str, Any] = field(default_factory=lambda: DEFAULT_INSIGHTS)
    error: tuple[int, int] | None = None
    headers: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    signed: list[tuple[str, bool]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = request.url
        assert request.method == "GET"
        assert url.host == "graph.facebook.com"
        q = dict(url.params)
        path = url.path.removeprefix("/v26.0/")
        take_proof(q, self.signed, path)
        if path == "oauth/access_token":
            if q.get("grant_type") == "fb_exchange_token":
                assert q["fb_exchange_token"] == SHORT
                return httpx.Response(
                    200, json={"access_token": LONG, "token_type": "bearer", "expires_in": 5183944}
                )
            return httpx.Response(
                200, json={"access_token": SHORT, "token_type": "bearer", "expires_in": 5400}
            )
        if path == "me":
            # Whose grant it is (the app-scoped user id).
            assert (q["fields"], q["access_token"]) == ("id", LONG)
            return httpx.Response(200, json={"id": PERSON})
        if path == "me/permissions":
            assert q["access_token"] == LONG
            data = [
                {"permission": p, "status": "declined" if p in self.declined else "granted"}
                for p in (*SCOPES, "public_profile")
            ]
            return httpx.Response(200, json={"data": data})
        if self.error is not None:
            status, code = self.error
            return httpx.Response(
                status,
                headers=self.headers,
                json={"error": {"message": f"bad {LONG}", "type": "OAuthException", "code": code}},
            )
        if path == "me/accounts":
            assert q["access_token"] in (LONG, SHORT)
            if q.get("after") == "cursor-2":
                return httpx.Response(
                    200,
                    json={
                        "data": [{"id": "202020", "name": "Blog", "category": "Media"}],
                        "paging": {"cursors": {"before": "b", "after": "cursor-3"}},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": PAGE, "name": "Main Page", "category": "Travel Company"},
                        {"id": "not-a-page", "name": "Odd"},
                    ],
                    "paging": {
                        "cursors": {"before": "a", "after": "cursor-2"},
                        "next": f"{GRAPH}/me/accounts?after=cursor-2",
                    },
                },
            )
        if path == PAGE:
            assert q == {"fields": "access_token", "access_token": LONG}
            return httpx.Response(200, json={"access_token": PAGE_TOKEN, "id": PAGE})
        if path == f"{PAGE}/insights":
            assert q["access_token"] == PAGE_TOKEN
            return httpx.Response(200, json=self.insights)
        return httpx.Response(404, json={"error": {"code": 803}})

    def insight_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith("/insights")]


def account(token: str | None = LONG, ref: str = PAGE) -> Account:
    return Account(
        organization_id=uuid4(),
        brand_id=uuid4(),
        account_ref=ref,
        realm="live",
        access_token=SecretStr(token) if token else None,
    )


def pages(meta: Meta) -> FacebookPages:
    return FacebookPages(httpx.AsyncClient(transport=httpx.MockTransport(meta.handler)))


def values(drafts: list[Any], metric: str) -> list[tuple[date, Any, str]]:
    return [(d.period_start, d.value, d.value_status) for d in drafts if d.metric_key == metric]


# --- Meta sign-in --------------------------------------------------------------------------------


def test_the_meta_dialog_has_no_pkce_and_may_use_a_business_configuration() -> None:
    (app,) = oauth.configured_apps(SETTINGS).values()
    url = oauth.authorization_url(oauth.META, app, SCOPES, state="s" * 43, code_verifier="v" * 64)
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
        "https://www.facebook.com/v26.0/dialog/oauth"
    )
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert query == {
        "client_id": "1234567890",
        "redirect_uri": "http://localhost:3000/integrations/callback",
        "response_type": "code",
        "state": "s" * 43,
        "scope": " ".join(SCOPES),
    }

    business = Settings(**{**SETTINGS.model_dump(), "meta_login_config_id": "cfg-77"})
    configured = oauth.configured_apps(business)["meta"]
    business_query = parse_qs(
        urlsplit(
            oauth.authorization_url(
                oauth.META, configured, SCOPES, state="s" * 43, code_verifier="v"
            )
        ).query
    )
    assert business_query["config_id"] == ["cfg-77"]
    assert "scope" not in business_query


async def test_a_meta_code_becomes_a_long_lived_token_with_the_granted_permissions() -> None:
    meta = Meta(declined=("read_insights",))
    http = httpx.AsyncClient(transport=httpx.MockTransport(meta.handler))
    app = oauth.configured_apps(SETTINGS)["meta"]
    now = datetime(2026, 12, 13, tzinfo=UTC)
    grant = await oauth.exchange_code(
        http, oauth.META, app, code="AQ-code", code_verifier="unused", requested=SCOPES, now=now
    )
    assert grant.access_token.get_secret_value() == LONG
    assert grant.refresh_token is None
    assert grant.expires_at == now + timedelta(seconds=5183944)
    # Declined permissions are not counted as granted.
    assert grant.scopes == (
        "pages_manage_posts",
        "pages_read_engagement",
        "pages_show_list",
        "public_profile",
    )

    assert grant.subject == PERSON
    exchange, extend, permissions, me = meta.requests
    assert dict(exchange.url.params) == {
        "grant_type": "authorization_code",
        "code": "AQ-code",
        "redirect_uri": "http://localhost:3000/integrations/callback",
        "client_id": "1234567890",
        "client_secret": "meta-app-secret-for-tests",
    }
    assert dict(extend.url.params)["grant_type"] == "fb_exchange_token"
    assert permissions.url.path == "/v26.0/me/permissions"
    # Signed, so the app can require the app secret proof on every call.
    assert dict(permissions.url.params)["appsecret_proof"] == proof(LONG)
    assert dict(me.url.params)["appsecret_proof"] == proof(LONG)


def test_the_app_secret_proof_is_an_hmac_of_the_token() -> None:
    # The well-known HMAC-SHA256 example: key "key", the quick brown fox.
    app = oauth.OAuthApp("1", SecretStr("key"), "https://example.test/cb")
    prove = oauth.token_prover(oauth.META, app)
    assert prove is not None
    assert prove(SecretStr("The quick brown fox jumps over the lazy dog")).get_secret_value() == (
        "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
    )
    assert "key" not in repr(prove(SecretStr("token")))
    # Google asks for no proof.
    assert oauth.token_prover(oauth.GOOGLE, app) is None


async def test_meta_token_errors_name_only_the_type_and_code() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": {"message": "secret detail", "type": "OAuthException", "code": 100}}
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    app = oauth.configured_apps(SETTINGS)["meta"]
    with pytest.raises(PermanentError, match="OAuthException 100") as raised:
        await oauth.exchange_code(
            http,
            oauth.META,
            app,
            code="x",
            code_verifier="v",
            requested=SCOPES,
            now=datetime.now(UTC),
        )
    assert "secret detail" not in str(raised.value)


# --- the Pages connector -------------------------------------------------------------------------


def test_profile_conforms() -> None:
    fb = registry.connectors()["facebook_pages"]
    assert isinstance(fb, FacebookPages)
    check_profile(fb)
    assert (fb.profile.oauth_provider, fb.profile.oauth_scopes) == ("meta", SCOPES)
    assert (fb.profile.source_kind, fb.profile.channel) == ("meta_insights", "facebook")
    assert fb.profile.actions == (
        "content.publish",
        "content.edit_published",
        "content.delete",
        "community.reply",
        "community.message_reply",
    )
    # Comments need more than the sign-in requires: asked for, not required.
    assert fb.profile.oauth_optional_scopes == (
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_messaging",
        "pages_manage_metadata",
    )
    assert fb.profile.fast_resources == ("post_comments", "messages")


async def test_lists_every_page_following_cursors() -> None:
    meta = Meta()
    choices = await pages(meta).accounts(SecretStr(LONG))
    assert [(c.account_ref, c.display_name, c.detail) for c in choices] == [
        (PAGE, "Main Page", "Facebook Page · Travel Company"),
        ("202020", "Blog", "Facebook Page · Media"),
    ]
    first, second = meta.requests
    assert dict(first.url.params)["fields"] == "id,name,category"
    assert dict(second.url.params)["after"] == "cursor-2"


async def test_every_call_is_signed_for_its_own_token() -> None:
    meta = Meta()
    prove = oauth.token_prover(oauth.META, oauth.configured_apps(SETTINGS)["meta"])
    fb = pages(meta)
    await fb.accounts(SecretStr(LONG), prove)
    result = await fb.sync(replace(account(), prove=prove), "daily_page", WINDOW)
    # The Page token is read with the person's token, and insights with the Page token: each
    # call carries the proof for the token it uses (the fake checks which).
    assert meta.signed == [
        ("me/accounts", True),
        ("me/accounts", True),
        (PAGE, True),
        (f"{PAGE}/insights", True),
    ]
    assert proof(PAGE_TOKEN) not in result.raw.decode()


async def test_sync_reads_with_the_pages_own_token_and_keeps_no_token() -> None:
    meta = Meta()
    fb = pages(meta)
    result = await fb.sync(account(), "daily_page", WINDOW)
    check_sync(result, fb, WINDOW)

    (call,) = meta.insight_calls()
    assert dict(call.url.params) == {
        "metric": "page_media_view,page_total_media_view_unique,page_post_engagements",
        "period": "day",
        "since": "2026-11-01",
        "until": "2026-11-04",
        "access_token": PAGE_TOKEN,
    }
    text = result.raw.decode()
    assert PAGE_TOKEN not in text
    assert LONG not in text
    raw = json.loads(text)
    assert "paging" not in raw["response"]
    assert raw["response"]["data"] == DEFAULT_INSIGHTS["data"]

    drafts = list(result.observations)
    assert drafts == parse(result.raw, "facebook")
    # A value whose end_time is 2 November is for 1 November.
    assert values(drafts, "impressions") == [
        (date(2026, 11, 1), 900, "present"),
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), 0, "present"),
    ]
    assert values(drafts, "reach")[0] == (date(2026, 11, 1), 400, "present")
    assert values(drafts, "engagements")[2] == (date(2026, 11, 3), 2, "present")
    assert {d.channel for d in drafts} == {"facebook"}


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (insights(("page_media_view", [("2026-11-02T08:00:00+0000", 1.5)])), "whole count"),
        (insights(("page_media_view", [("2026-11-02T08:00:00+0000", -1)])), "whole count"),
        (insights(("page_media_view", [("yesterday", 1)])), "end_time"),
        (insights(("page_media_view", [("2026-11-02T08:00:00+0000", 1)]), period="week"), "daily"),
    ],
)
async def test_unreadable_answers_are_refused(answer: dict[str, Any], message: str) -> None:
    with pytest.raises(PermanentError, match=message):
        await pages(Meta(insights=answer)).sync(account(), "daily_page", WINDOW)


async def test_calls_that_cannot_be_made() -> None:
    fb = pages(Meta())
    with pytest.raises(AuthExpiredError):
        await fb.sync(account(token=None), "daily_page", WINDOW)
    with pytest.raises(PermanentError, match="not a Facebook Page id"):
        await fb.sync(account(ref="me"), "daily_page", WINDOW)
    with pytest.raises(PermanentError, match="at most 89 days"):
        await fb.sync(account(), "daily_page", SyncWindow(date(2026, 1, 1), date(2026, 3, 31)))


@pytest.mark.parametrize(
    ("status", "code", "headers", "error", "wait"),
    [
        (400, 190, {}, AuthExpiredError, None),
        (403, 10, {}, AuthExpiredError, None),
        (403, 200, {}, AuthExpiredError, None),
        (
            400,
            80001,
            {
                "X-Business-Use-Case-Usage": json.dumps(
                    {"9": [{"type": "pages", "estimated_time_to_regain_access": 7}]}
                )
            },
            RateLimitedError,
            420.0,
        ),
        (400, 4, {}, RateLimitedError, 900.0),
        (500, 2, {}, TransientError, None),
        (400, 1, {}, TransientError, None),
        (400, 100, {}, PermanentError, None),
    ],
)
async def test_meta_errors(
    status: int,
    code: int,
    headers: dict[str, str],
    error: type[Exception],
    wait: float | None,
) -> None:
    with pytest.raises(error) as raised:
        await pages(Meta(error=(status, code), headers=headers)).sync(
            account(), "daily_page", WINDOW
        )
    # Meta's message (which here even repeats a token) is never passed on.
    assert LONG not in str(raised.value)
    assert "bad" not in str(raised.value)
    if isinstance(raised.value, RateLimitedError):
        assert raised.value.retry_after_seconds == wait


async def test_checking_access() -> None:
    assert (await pages(Meta()).verify_connection(account())).ok
    refused = await pages(Meta(error=(400, 190))).verify_connection(account())
    assert not refused.ok

    def no_role(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": PAGE})

    fb = FacebookPages(httpx.AsyncClient(transport=httpx.MockTransport(no_role)))
    with pytest.raises(AuthExpiredError, match="no longer has a role"):
        await fb.sync(account(), "daily_page", WINDOW)


# --- signing in and syncing through the worker -------------------------------------------------


@pytest.fixture
def meta(monkeypatch: pytest.MonkeyPatch) -> Meta:
    fake = Meta()
    monkeypatch.setitem(registry.connectors(), "facebook_pages", pages(fake))
    return fake


@pytest.fixture
def http(meta: Meta) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(meta.handler))


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        yield c


async def _sign_in(client: AsyncClient, base: str, owner: str) -> tuple[str, httpx.Response]:
    started = await client.post(base, json={"platform": "facebook_pages"}, headers=auth(owner))
    assert started.status_code == 201, started.text
    state = parse_qs(urlsplit(started.json()["authorization_url"]).query)["state"][0]
    sign_in = started.json()["sign_in"]["id"]
    done = await client.post(
        f"{base}/{sign_in}/complete",
        json={"state": state, "code": "AQ-code"},
        headers=auth(owner),
    )
    return sign_in, done


@pytest.mark.integration
async def test_a_page_is_connected_with_a_meta_sign_in_and_synced_by_the_worker(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    meta: Meta,
    http: httpx.AsyncClient,
) -> None:
    org = await make_org(client)
    base = f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"

    # A person who unticks a permission is asked to sign in again; nothing is stored.
    meta.declined = ("read_insights",)
    _, refused = await _sign_in(client, base, org.owner)
    assert (refused.status_code, refused.json()["code"]) == (422, "scope_missing")
    assert refused.json()["detail"]["missing"] == ["read_insights"]

    meta.declined = ()
    sign_in, done = await _sign_in(client, base, org.owner)
    assert done.status_code == 200, done.text
    assert [a["account_ref"] for a in done.json()["accounts"]] == [PAGE, "202020"]
    connected = await client.post(
        f"{base}/{sign_in}/connect", json={"account_ref": PAGE}, headers=auth(org.owner)
    )
    assert connected.status_code == 201, connected.text
    assert (connected.json()["platform"], connected.json()["channel"]) == (
        "facebook_pages",
        "facebook",
    )
    account_id = UUID(connected.json()["id"])

    access = CredentialAccess(
        build_opener(SETTINGS), build_sealer(SETTINGS), http, oauth.configured_apps(SETTINGS)
    )
    worker = SyncActivities(
        maker=test_db.app_maker, store=s3_store, limiter=None, credentials=access
    )
    request = SyncRequest(
        org_id=org.org_id,
        brand_id=org.brand_id,
        account_id=account_id,
        resource="daily_page",
        window_start=WINDOW.start,
        window_end=WINDOW.end,
    )
    report = await worker.sync(request)
    assert (report.created, report.written) == (True, 9)
    # Every Graph call made with a token, at sign-in and in the worker, was signed.
    assert {path for path, _ in meta.signed} == {
        "me",
        "me/permissions",
        "me/accounts",
        PAGE,
        f"{PAGE}/insights",
    }
    assert all(ok for _, ok in meta.signed)

    ctx = OrgContext(org.org_id, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, account_id)
        assert row is not None
        assert row.credential_id is not None
        source = await s.get(DataSource, row.data_source_id)
        assert source is not None
        assert (source.kind, source.channel, source.data_realm) == (
            "meta_insights",
            "facebook",
            "live",
        )
        reach = list(
            await s.scalars(
                select(MetricObservation)
                .where(MetricObservation.metric_key == "reach")
                .order_by(MetricObservation.period_start)
            )
        )
        assert [(None if o.value is None else int(o.value)) for o in reach] == [400, None, 0]
        # Meta gives no refresh token: near its end the sign-in cannot be renewed here.
        tokens = await vault.reveal(s, ctx, build_opener(SETTINGS), row.credential_id)
        assert tokens.refresh_token is None
        await vault.replace(
            s,
            ctx,
            build_sealer(SETTINGS),
            row.credential_id,
            vault.OAuthTokens(
                tokens.access_token, None, datetime.now(UTC) + timedelta(minutes=1), tokens.scopes
            ),
        )

    with pytest.raises(ApplicationError) as raised:
        await worker.sync(request)
    assert raised.value.type == "integration_expired"
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, account_id)
        assert row is not None
        assert row.status == "expired"
