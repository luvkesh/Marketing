"""Google Search Console connector (backlog 2.6.5) against recorded Google answers.

The answers follow the official response shapes (sites.list, sites resource and
searchAnalytics.query, read 2026-12-13; links on the connector profile). No test reaches
Google.
"""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.connectors import oauth, registry
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
)
from mos.connectors.search_console import SearchConsole, parse
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.orchestration.activities import SyncActivities
from mos.orchestration.types import SyncRequest
from mos.vault.keys import build_opener, build_sealer
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, check_sync
from tests.helpers import auth, make_client
from tests.test_api_integrations import make_org
from tests.test_sign_in import ACCESS, REFRESH, SETTINGS

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
SITE = "https://www.example.com/"
DOMAIN = "sc-domain:example.com"
WINDOW = SyncWindow(date(2026, 11, 1), date(2026, 11, 3))

SITES = {
    "siteEntry": [
        {"siteUrl": SITE, "permissionLevel": "siteFullUser"},
        {"siteUrl": DOMAIN, "permissionLevel": "siteOwner"},
        {"siteUrl": "https://unverified.example/", "permissionLevel": "siteUnverifiedUser"},
        {"siteUrl": "https://example.com/" + "x" * 200, "permissionLevel": "siteOwner"},
    ]
}


def rows(*days: tuple[str, float, float, float]) -> dict[str, Any]:
    return {
        "rows": [
            {"keys": [d], "clicks": c, "impressions": i, "ctr": c / i if i else 0, "position": p}
            for d, c, i, p in days
        ],
        "responseAggregationType": "byProperty",
    }


@dataclass
class Google:
    answer: dict[str, Any] = field(
        default_factory=lambda: rows(
            ("2026-11-01", 12.0, 340.0, 8.25), ("2026-11-03", 0.0, 15.0, 21.4)
        )
    )
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if str(request.url) == oauth.GOOGLE.token_url:
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS,
                    "refresh_token": REFRESH,
                    "expires_in": 3599,
                    "scope": SCOPE,
                    "token_type": "Bearer",
                },
            )
        assert request.url.host == "www.googleapis.com"
        if request.method == "GET":
            assert request.url.path == "/webmasters/v3/sites"
            return httpx.Response(200, json=SITES)
        if self.status != 200:
            return httpx.Response(
                self.status,
                headers=self.headers,
                json={"error": {"code": self.status, "status": "PERMISSION_DENIED"}},
            )
        return httpx.Response(200, json=self.answer)

    def queries(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST" and "searchAnalytics" in r.url.path]


def account(ref: str = SITE, token: str | None = ACCESS) -> Account:
    return Account(
        organization_id=uuid4(),
        brand_id=uuid4(),
        account_ref=ref,
        realm="live",
        access_token=SecretStr(token) if token else None,
    )


def connector(google: Google) -> SearchConsole:
    return SearchConsole(httpx.AsyncClient(transport=httpx.MockTransport(google.handler)))


def values(drafts: list[Any], metric: str) -> list[tuple[date, Any, str]]:
    return [(d.period_start, d.value, d.value_status) for d in drafts if d.metric_key == metric]


def test_profile_conforms() -> None:
    gsc = registry.connectors()["search_console"]
    assert isinstance(gsc, SearchConsole)
    check_profile(gsc)
    assert (gsc.profile.oauth_provider, gsc.profile.oauth_scopes) == ("google", (SCOPE,))
    assert gsc.profile.actions == ()
    assert gsc.profile.settlement_days == 4


async def test_lists_the_sites_the_sign_in_can_read() -> None:
    google = Google()
    choices = await connector(google).accounts(SecretStr(ACCESS))
    # Unverified users cannot read Search Analytics; references longer than 200 are skipped.
    assert [(c.account_ref, c.display_name, c.detail) for c in choices] == [
        (SITE, SITE, "Permission: Full user"),
        (DOMAIN, "example.com (domain)", "Permission: Owner"),
    ]
    assert google.requests[0].headers["Authorization"] == f"Bearer {ACCESS}"


async def test_sync_asks_for_final_daily_data_and_keeps_the_answer() -> None:
    google = Google()
    gsc = connector(google)
    result = await gsc.sync(account(), "daily_search", WINDOW)
    check_sync(result, gsc, WINDOW)

    (query,) = google.queries()
    # The site URL is one path segment, fully encoded.
    assert query.url.raw_path.decode() == (
        "/webmasters/v3/sites/https%3A%2F%2Fwww.example.com%2F/searchAnalytics/query"
    )
    assert json.loads(query.content) == {
        "startDate": "2026-11-01",
        "endDate": "2026-11-03",
        "dimensions": ["date"],
        "type": "web",
        "dataState": "final",
        "rowLimit": 1000,
    }
    raw = json.loads(result.raw)
    assert raw["response"] == google.answer
    assert ACCESS not in result.raw.decode()
    drafts = list(result.observations)
    assert drafts == parse(result.raw, "organic_search")
    assert values(drafts, "clicks") == [
        (date(2026, 11, 1), 12, "present"),
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), 0, "present"),
    ]
    assert values(drafts, "impressions")[0] == (date(2026, 11, 1), 340, "present")
    # Average position 8.25 over 340 impressions, kept so positions combine by impressions.
    assert values(drafts, "position_impressions") == [
        (date(2026, 11, 1), Decimal("2805.000000"), "present"),
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), Decimal("321.000000"), "present"),
    ]
    assert {d.channel for d in drafts} == {"organic_search"}

    domain = connector(google)
    await domain.sync(account(DOMAIN), "daily_search", WINDOW)
    assert (
        google.queries()[-1]
        .url.raw_path.decode()
        .startswith("/webmasters/v3/sites/sc-domain%3Aexample.com/")
    )


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (rows(("2026-11-01", 1.5, 10.0, 3.0)), "not whole"),
        (rows(("2026-11-01", 1.0, -10.0, 3.0)), "not whole"),
        (rows(("2026-11-01", 1.0, 10.0, 0.0)), "invalid position"),
        (rows(("2026-12-01", 1.0, 10.0, 3.0)), "outside the window"),
        ({"rows": [{"keys": ["2026-11-01", "IN"], "clicks": 1, "impressions": 2}]}, "one day"),
        ({"rows": [{"keys": ["2026-11-01"], "clicks": "1", "impressions": 2}]}, "not a number"),
    ],
)
async def test_unreadable_answers_are_refused(answer: dict[str, Any], message: str) -> None:
    with pytest.raises(PermanentError, match=message):
        await connector(Google(answer=answer)).sync(account(), "daily_search", WINDOW)


async def test_calls_that_cannot_be_made() -> None:
    gsc = connector(Google())
    with pytest.raises(AuthExpiredError):
        await gsc.sync(account(token=None), "daily_search", WINDOW)
    with pytest.raises(PermanentError, match="at most 92 days"):
        await gsc.sync(account(), "daily_search", SyncWindow(date(2026, 1, 1), date(2026, 6, 30)))
    with pytest.raises(PermanentError, match="unknown resource"):
        await gsc.sync(account(), "daily_traffic", WINDOW)


@pytest.mark.parametrize(
    ("status", "headers", "error", "retry"),
    [
        (401, {}, AuthExpiredError, None),
        (403, {}, AuthExpiredError, None),
        (429, {"Retry-After": "30"}, RateLimitedError, 30.0),
        # Without Retry-After, the load quota's documented 15-minute wait.
        (429, {}, RateLimitedError, 900.0),
        (500, {}, TransientError, None),
        (400, {}, PermanentError, None),
    ],
)
async def test_google_errors(
    status: int, headers: dict[str, str], error: type[Exception], retry: float | None
) -> None:
    with pytest.raises(error) as raised:
        await connector(Google(status=status, headers=headers)).sync(
            account(), "daily_search", WINDOW
        )
    assert ACCESS not in str(raised.value)
    if isinstance(raised.value, RateLimitedError):
        assert raised.value.retry_after_seconds == retry


async def test_checking_access() -> None:
    assert (await connector(Google()).verify_connection(account())).ok
    refused = await connector(Google(status=403)).verify_connection(account())
    assert not refused.ok
    assert "PERMISSION_DENIED" in refused.detail


# --- through the worker, with a sealed sign-in ------------------------------------------------


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Google:
    fake = Google()
    monkeypatch.setitem(registry.connectors(), "search_console", connector(fake))
    return fake


@pytest.fixture
def http(google: Google) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(google.handler))


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        yield c


@pytest.mark.integration
async def test_a_site_is_connected_from_a_sign_in_and_synced_by_the_worker(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    google: Google,
    http: httpx.AsyncClient,
) -> None:
    org = await make_org(client)
    base = f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"
    started = await client.post(base, json={"platform": "search_console"}, headers=auth(org.owner))
    assert started.status_code == 201, started.text
    query = parse_qs(urlsplit(started.json()["authorization_url"]).query)
    # openid: the token answer then says whose Google Account granted it.
    assert query["scope"] == [f"{SCOPE} openid"]
    sign_in = started.json()["sign_in"]["id"]
    done = await client.post(
        f"{base}/{sign_in}/complete",
        json={"state": query["state"][0], "code": "4/auth-code"},
        headers=auth(org.owner),
    )
    assert done.status_code == 200, done.text
    assert [a["account_ref"] for a in done.json()["accounts"]] == [SITE, DOMAIN]
    connected = await client.post(
        f"{base}/{sign_in}/connect", json={"account_ref": DOMAIN}, headers=auth(org.owner)
    )
    assert connected.status_code == 201, connected.text
    account_id = UUID(connected.json()["id"])

    access = CredentialAccess(
        build_opener(SETTINGS), build_sealer(SETTINGS), http, oauth.configured_apps(SETTINGS)
    )
    worker = SyncActivities(
        maker=test_db.app_maker, store=s3_store, limiter=None, credentials=access
    )
    report = await worker.sync(
        SyncRequest(
            org_id=org.org_id,
            brand_id=org.brand_id,
            account_id=account_id,
            resource="daily_search",
            window_start=WINDOW.start,
            window_end=WINDOW.end,
        )
    )
    assert (report.created, report.written) == (True, 9)
    (sent,) = google.queries()
    assert sent.headers["Authorization"] == f"Bearer {ACCESS}"

    ctx = OrgContext(org.org_id, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, account_id)
        assert row is not None
        source = await s.get(DataSource, row.data_source_id)
        assert source is not None
        assert (source.kind, source.channel, source.settlement_days) == (
            "search_console",
            "organic_search",
            4,
        )
        observed = list(
            await s.scalars(
                select(MetricObservation)
                .where(MetricObservation.metric_key == "position_impressions")
                .order_by(MetricObservation.period_start)
            )
        )
    assert [(o.value, o.value_status) for o in observed] == [
        (Decimal("2805.000000"), "present"),
        (None, "missing"),
        (Decimal("321.000000"), "present"),
    ]
    assert {o.data_realm for o in observed} == {"live"}
