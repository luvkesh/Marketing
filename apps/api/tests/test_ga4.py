"""Google Analytics 4 connector (backlog 2.6.5) against recorded Google answers.

The answers follow the official response shapes (accountSummaries.list, runReport and
RunReportResponse, read 2026-12-13; links on the connector profile). No test reaches Google.
"""

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update
from temporalio.exceptions import ApplicationError

from mos.connectors import oauth, registry
from mos.connectors.ga4 import GoogleAnalytics, parse
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
)
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess, access_token
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.orchestration.activities import SyncActivities
from mos.orchestration.types import SyncRequest
from mos.vault import service as vault
from mos.vault.keys import Sealed, VaultError, build_opener, build_sealer
from mos.vault.models import IntegrationCredential
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, check_sync
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_api_integrations import make_org
from tests.test_sign_in import ACCESS, REFRESH, SCOPE, SETTINGS

PROPERTY = "properties/123"
WINDOW = SyncWindow(date(2026, 11, 1), date(2026, 11, 3))
NEW_ACCESS = "ya29.refreshed-access"


def _report(
    metrics: list[str], rows: list[tuple[list[str], list[str]]], **metadata: Any
) -> dict[str, Any]:
    return {
        "dimensionHeaders": [{"name": "date"}],
        "metricHeaders": [{"name": m, "type": "TYPE_INTEGER"} for m in metrics],
        "rows": [
            {
                "dimensionValues": [{"value": d} for d in dims],
                "metricValues": [{"value": v} for v in values],
            }
            for dims, values in rows
        ],
        "rowCount": len(rows),
        "metadata": {"currencyCode": "INR", "timeZone": "Asia/Kolkata", **metadata},
        "kind": "analyticsData#runReport",
    }


def totals(*rows: tuple[str, str, str], **metadata: Any) -> dict[str, Any]:
    return _report(["sessions", "engagedSessions"], [([d], [s, e]) for d, s, e in rows], **metadata)


def channels(*rows: tuple[str, str, str], **metadata: Any) -> dict[str, Any]:
    return _report(["sessions"], [([d, c], [s]) for d, c, s in rows], **metadata)


SUMMARIES = [
    {
        "accountSummaries": [
            {
                "name": "accountSummaries/1",
                "account": "accounts/1",
                "displayName": "Example Ltd",
                "propertySummaries": [
                    {
                        "property": PROPERTY,
                        "displayName": "Main site",
                        "propertyType": "PROPERTY_TYPE_ORDINARY",
                        "parent": "accounts/1",
                    },
                    {"property": "accounts/1/oddity", "displayName": "Not a property"},
                ],
            }
        ],
        "nextPageToken": "page-2",
    },
    {
        "accountSummaries": [
            {
                "account": "accounts/2",
                "displayName": "Example Travel",
                "propertySummaries": [{"property": "properties/456", "displayName": "App"}],
            }
        ]
    },
]


@dataclass
class GoogleApis:
    """Google's token endpoint, Admin API and Data API, as each test wants them to answer."""

    totals: dict[str, Any] = field(
        default_factory=lambda: totals(
            ("20261101", "120", "80"), ("20261102", "0", "0"), ("20261103", "95", "60")
        )
    )
    channels: dict[str, Any] = field(
        default_factory=lambda: channels(
            ("20261101", "Organic Search", "70"),
            ("20261101", "Direct", "50"),
            ("20261102", "Direct", "0"),
            ("20261103", "Organic Search", "40"),
            ("20261103", "Paid Search", "55"),
        )
    )
    token_answer: tuple[int, dict[str, Any]] = (
        200,
        {"access_token": NEW_ACCESS, "expires_in": 3599, "scope": SCOPE, "token_type": "Bearer"},
    )
    data_status: int = 200
    data_headers: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = request.url
        if str(url) == oauth.GOOGLE.token_url:
            if "grant_type=authorization_code" in request.content.decode():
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
            status, body = self.token_answer
            return httpx.Response(status, json=body)
        if url.host == "analyticsadmin.googleapis.com":
            page = 1 if url.params.get("pageToken") == "page-2" else 0
            return httpx.Response(200, json=SUMMARIES[page])
        assert url.host == "analyticsdata.googleapis.com"
        assert url.path == f"/v1beta/{PROPERTY}:runReport"
        if self.data_status != 200:
            return httpx.Response(
                self.data_status,
                headers=self.data_headers,
                json={"error": {"code": self.data_status, "status": "PERMISSION_DENIED"}},
            )
        body = json.loads(request.content)
        dims = [d["name"] for d in body.get("dimensions", [])]
        if dims == ["date"]:
            return httpx.Response(200, json=self.totals)
        if dims == ["date", "sessionDefaultChannelGroup"]:
            return httpx.Response(200, json=self.channels)
        return httpx.Response(200, json=totals())

    def data_calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == "analyticsdata.googleapis.com"]

    def token_calls(self) -> list[dict[str, list[str]]]:
        return [
            parse_qs(r.content.decode())
            for r in self.requests
            if str(r.url) == oauth.GOOGLE.token_url
        ]


def account(ref: str = PROPERTY, token: str | None = ACCESS) -> Account:
    return Account(
        organization_id=uuid4(),
        brand_id=uuid4(),
        account_ref=ref,
        realm="live",
        access_token=SecretStr(token) if token else None,
    )


def connector(apis: GoogleApis) -> GoogleAnalytics:
    return GoogleAnalytics(httpx.AsyncClient(transport=httpx.MockTransport(apis.handler)))


def values(drafts: list[Any], metric: str) -> list[tuple[date, Any, str]]:
    return [(d.period_start, d.value, d.value_status) for d in drafts if d.metric_key == metric]


# --- the connector on its own ---------------------------------------------------------------


def test_profile_conforms_and_names_its_sources() -> None:
    ga4 = registry.connectors()["ga4"]
    assert isinstance(ga4, GoogleAnalytics)
    check_profile(ga4)
    assert ga4.profile.oauth_provider == "google"
    assert ga4.profile.oauth_scopes == (SCOPE,)
    assert ga4.profile.actions == ()
    assert all(
        d.startswith(("https://developers.google.com/analytics/", "https://support.google.com/"))
        for d in ga4.profile.docs
    )
    # Google may still change the last days, so they are read again on each sync.
    assert ga4.profile.settlement_days == 3


async def test_lists_every_property_the_sign_in_can_read() -> None:
    apis = GoogleApis()
    choices = await connector(apis).accounts(SecretStr(ACCESS))
    assert [(c.account_ref, c.display_name, c.detail) for c in choices] == [
        (PROPERTY, "Main site", "Account: Example Ltd"),
        ("properties/456", "App", "Account: Example Travel"),
    ]
    first, second = apis.requests
    assert first.headers["Authorization"] == f"Bearer {ACCESS}"
    assert (first.url.params["pageSize"], second.url.params["pageToken"]) == ("200", "page-2")


async def test_sync_keeps_both_answers_and_reads_numbers_from_them() -> None:
    apis = GoogleApis()
    ga4 = connector(apis)
    result = await ga4.sync(account(), "daily_traffic", WINDOW)
    check_sync(result, ga4, WINDOW)

    first, second = apis.data_calls()
    assert first.headers["Authorization"] == f"Bearer {ACCESS}"
    asked = json.loads(first.content)
    assert asked["dateRanges"] == [{"startDate": "2026-11-01", "endDate": "2026-11-03"}]
    assert [m["name"] for m in asked["metrics"]] == ["sessions", "engagedSessions"]
    assert asked["keepEmptyRows"] is True
    assert [d["name"] for d in json.loads(second.content)["dimensions"]] == [
        "date",
        "sessionDefaultChannelGroup",
    ]

    raw = json.loads(result.raw)
    assert raw["reports"] == {"totals": apis.totals, "channels": apis.channels}
    assert ACCESS not in result.raw.decode()
    assert list(result.observations) == parse(result.raw, "website")
    drafts = list(result.observations)
    assert values(drafts, "sessions") == [
        (date(2026, 11, 1), 120, "present"),
        (date(2026, 11, 2), 0, "present"),
        (date(2026, 11, 3), 95, "present"),
    ]
    assert values(drafts, "engaged_sessions")[0] == (date(2026, 11, 1), 80, "present")
    # A day with channel rows but none from search had no organic sessions: zero, not missing.
    assert values(drafts, "organic_sessions") == [
        (date(2026, 11, 1), 70, "present"),
        (date(2026, 11, 2), 0, "present"),
        (date(2026, 11, 3), 40, "present"),
    ]
    assert {d.channel for d in drafts} == {"website"}


async def test_missing_is_not_zero() -> None:
    apis = GoogleApis(
        totals=totals(("20261101", "120", "80")),
        channels=channels(("20261101", "Organic Search", "70")),
    )
    drafts = list((await connector(apis).sync(account(), "daily_traffic", WINDOW)).observations)
    # Google sent nothing for the 2nd and 3rd: no numbers for them.
    assert values(drafts, "sessions")[1:] == [
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), None, "missing"),
    ]
    assert values(drafts, "organic_sessions")[1:] == [
        (date(2026, 11, 2), None, "missing"),
        (date(2026, 11, 3), None, "missing"),
    ]


async def test_folded_or_sampled_reports_give_no_numbers() -> None:
    folded = GoogleApis(
        channels=channels(("20261101", "Organic Search", "70"), dataLossFromOtherRow=True)
    )
    drafts = list((await connector(folded).sync(account(), "daily_traffic", WINDOW)).observations)
    # Rows were folded into "(other)", so organic search may be in there.
    assert {v for _, v, _ in values(drafts, "organic_sessions")} == {None}
    assert values(drafts, "sessions")[0] == (date(2026, 11, 1), 120, "present")

    sampled = GoogleApis(
        totals=totals(
            ("20261101", "120", "80"),
            samplingMetadatas=[{"samplesReadCount": "10", "samplingSpaceSize": "100"}],
        )
    )
    drafts = list((await connector(sampled).sync(account(), "daily_traffic", WINDOW)).observations)
    assert {v for _, v, _ in values(drafts, "sessions")} == {None}
    assert values(drafts, "organic_sessions")[0] == (date(2026, 11, 1), 70, "present")


async def test_thresholded_reports_withhold_what_is_not_there() -> None:
    apis = GoogleApis(
        totals=totals(("20261101", "120", "80"), subjectToThresholding=True),
        channels=channels(
            ("20261101", "Organic Search", "70"),
            ("20261102", "Direct", "9"),
            subjectToThresholding=True,
        ),
    )
    drafts = list((await connector(apis).sync(account(), "daily_traffic", WINDOW)).observations)
    assert values(drafts, "sessions") == [
        (date(2026, 11, 1), 120, "present"),
        (date(2026, 11, 2), None, "withheld"),
        (date(2026, 11, 3), None, "withheld"),
    ]
    # The 2nd had no Organic Search row, but thresholds may have removed it: not zero.
    assert values(drafts, "organic_sessions") == [
        (date(2026, 11, 1), 70, "present"),
        (date(2026, 11, 2), None, "withheld"),
        (date(2026, 11, 3), None, "withheld"),
    ]


async def test_unreadable_reports_are_refused() -> None:
    cut = totals(("20261101", "120", "80"))
    cut["rowCount"] = 20_000
    with pytest.raises(PermanentError, match="cut the report short"):
        await connector(GoogleApis(totals=cut)).sync(account(), "daily_traffic", WINDOW)
    odd = GoogleApis(totals=totals(("20261101", "12.5", "80")))
    with pytest.raises(PermanentError, match="not whole"):
        await connector(odd).sync(account(), "daily_traffic", WINDOW)


async def test_calls_that_cannot_be_made() -> None:
    ga4 = connector(GoogleApis())
    with pytest.raises(AuthExpiredError):
        await ga4.sync(account(token=None), "daily_traffic", WINDOW)
    with pytest.raises(PermanentError, match="not a Google Analytics property"):
        await ga4.sync(account(ref="123"), "daily_traffic", WINDOW)
    with pytest.raises(PermanentError, match="at most 92 days"):
        await ga4.sync(account(), "daily_traffic", SyncWindow(date(2026, 1, 1), date(2026, 6, 30)))
    with pytest.raises(PermanentError, match="unknown resource"):
        await ga4.sync(account(), "posts", WINDOW)
    with pytest.raises(PermanentError, match="read-only"):
        await ga4.execute(account(), None)  # type: ignore[arg-type]
    assert GoogleApis().requests == []


@pytest.mark.parametrize(
    ("status", "headers", "error"),
    [
        (401, {}, AuthExpiredError),
        (403, {}, AuthExpiredError),
        (429, {"Retry-After": "30"}, RateLimitedError),
        (503, {}, TransientError),
        (400, {}, PermanentError),
    ],
)
async def test_google_errors(status: int, headers: dict[str, str], error: type[Exception]) -> None:
    apis = GoogleApis(data_status=status, data_headers=headers)
    with pytest.raises(error) as raised:
        await connector(apis).sync(account(), "daily_traffic", WINDOW)
    assert ACCESS not in str(raised.value)
    if isinstance(raised.value, RateLimitedError):
        assert raised.value.retry_after_seconds == 30.0


async def test_unreachable_google_is_transient() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    ga4 = GoogleAnalytics(httpx.AsyncClient(transport=httpx.MockTransport(down)))
    with pytest.raises(TransientError):
        await ga4.sync(account(), "daily_traffic", WINDOW)
    health = await ga4.verify_connection(account())
    assert not health.ok


async def test_checking_access() -> None:
    assert (await connector(GoogleApis()).verify_connection(account())).ok
    refused = await connector(GoogleApis(data_status=403)).verify_connection(account())
    assert not refused.ok
    assert "PERMISSION_DENIED" in refused.detail


def test_the_token_never_shows() -> None:
    a = account()
    assert ACCESS not in repr(a)
    assert ACCESS not in str(a)


# --- through the worker, with a sealed sign-in ------------------------------------------------

pytestmark_db = pytest.mark.integration


@pytest.fixture
def apis(monkeypatch: pytest.MonkeyPatch) -> GoogleApis:
    fake = GoogleApis()
    monkeypatch.setitem(registry.connectors(), "ga4", connector(fake))
    return fake


@pytest.fixture
def http(apis: GoogleApis) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(apis.handler))


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, http: httpx.AsyncClient
) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store, settings=SETTINGS, oauth_http=http):
        yield c


@dataclass
class Connected:
    org: Org
    account_id: UUID
    credential_id: UUID

    @property
    def ctx(self) -> OrgContext:
        return OrgContext(self.org.org_id, "system", None)


async def _connected(client: AsyncClient, test_db: DbHandles) -> Connected:
    org = await make_org(client)
    base = f"{org.base}/brands/{org.brand_id}/integrations/sign-ins"
    r = await client.post(base, json={"platform": "ga4"}, headers=auth(org.owner))
    started = r.json()
    state = parse_qs(urlsplit(started["authorization_url"]).query)["state"][0]
    sign_in = started["sign_in"]["id"]
    done = await client.post(
        f"{base}/{sign_in}/complete",
        json={"state": state, "code": "4/auth-code"},
        headers=auth(org.owner),
    )
    assert done.status_code == 200, done.text
    connected = await client.post(
        f"{base}/{sign_in}/connect", json={"account_ref": PROPERTY}, headers=auth(org.owner)
    )
    assert connected.status_code == 201, connected.text
    body = connected.json()
    ctx = OrgContext(org.org_id, "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, UUID(body["id"]))
        assert row is not None
        assert row.credential_id is not None
        return Connected(org, row.id, row.credential_id)


def worker(test_db: DbHandles, store: S3ObjectStore, http: httpx.AsyncClient) -> SyncActivities:
    access = CredentialAccess(
        build_opener(SETTINGS), build_sealer(SETTINGS), http, oauth.configured_apps(SETTINGS)
    )
    return SyncActivities(maker=test_db.app_maker, store=store, limiter=None, credentials=access)


def request(c: Connected) -> SyncRequest:
    return SyncRequest(
        org_id=c.org.org_id,
        brand_id=c.org.brand_id,
        account_id=c.account_id,
        resource="daily_traffic",
        window_start=WINDOW.start,
        window_end=WINDOW.end,
    )


async def _expire_token(test_db: DbHandles, c: Connected) -> None:
    """Seal the stored sign-in again with an access token that is about to end."""
    async with tenant_session(c.ctx, test_db.app_maker) as s:
        tokens = await vault.reveal(s, c.ctx, build_opener(SETTINGS), c.credential_id)
        soon = datetime.now(UTC) + timedelta(minutes=1)
        await vault.replace(
            s,
            c.ctx,
            build_sealer(SETTINGS),
            c.credential_id,
            vault.OAuthTokens(tokens.access_token, tokens.refresh_token, soon, tokens.scopes),
        )


@pytestmark_db
async def test_the_worker_reads_a_property_with_the_stored_sign_in(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    apis: GoogleApis,
    http: httpx.AsyncClient,
) -> None:
    c = await _connected(client, test_db)
    report = await worker(test_db, s3_store, http).sync(request(c))
    assert (report.created, report.written) == (True, 9)
    assert [r.headers["Authorization"] for r in apis.data_calls()] == [f"Bearer {ACCESS}"] * 2
    # Fresh token: nothing was refreshed.
    assert [call["grant_type"] for call in apis.token_calls()] == [["authorization_code"]]

    async with tenant_session(c.ctx, test_db.app_maker) as s:
        rows = list(
            await s.scalars(
                select(MetricObservation).order_by(
                    MetricObservation.metric_key, MetricObservation.period_start
                )
            )
        )
    organic = [
        (o.period_start, None if o.value is None else int(o.value), o.value_status)
        for o in rows
        if o.metric_key == "organic_sessions"
    ]
    assert organic == [
        (date(2026, 11, 1), 70, "present"),
        (date(2026, 11, 2), 0, "present"),
        (date(2026, 11, 3), 40, "present"),
    ]
    assert {o.data_realm for o in rows} == {"live"}
    async with tenant_session(c.ctx, test_db.app_maker) as s:
        account_row = await s.get(IntegrationAccount, c.account_id)
        assert account_row is not None
        source = await s.get(DataSource, account_row.data_source_id)
        assert source is not None
        assert (source.kind, source.settlement_days, source.freshness_sla_hours) == ("ga4", 3, 48)
        planned = await integrations.scheduled_sync(
            s, c.org.brand_id, c.account_id, date(2026, 12, 13)
        )
    assert planned.window == SyncWindow(date(2026, 12, 9), date(2026, 12, 12))

    # The API never opens a sign-in, so it cannot sync a signed-in platform itself.
    url = f"{c.org.base}/brands/{c.org.brand_id}/integrations/{c.account_id}/sync"
    r = await client.post(
        url,
        json={
            "resource": "daily_traffic",
            "window_start": "2026-11-01",
            "window_end": "2026-11-03",
        },
        headers=auth(c.org.owner),
    )
    assert (r.status_code, r.json()["code"]) == (409, "sync_in_worker")


@pytestmark_db
async def test_an_expiring_token_is_refreshed_and_sealed_again(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    apis: GoogleApis,
    http: httpx.AsyncClient,
) -> None:
    c = await _connected(client, test_db)
    await _expire_token(test_db, c)
    await worker(test_db, s3_store, http).sync(request(c))

    refresh = apis.token_calls()[-1]
    assert (refresh["grant_type"], refresh["refresh_token"]) == (["refresh_token"], [REFRESH])
    assert [r.headers["Authorization"] for r in apis.data_calls()] == [f"Bearer {NEW_ACCESS}"] * 2
    async with tenant_session(c.ctx, test_db.app_maker) as s:
        stored = await vault.reveal(s, c.ctx, build_opener(SETTINGS), c.credential_id)
        row = await s.get(IntegrationCredential, c.credential_id)
    assert row is not None
    assert row.version == 3  # stored, expired by the test, refreshed
    assert stored.access_token.get_secret_value() == NEW_ACCESS
    # Google sent no new refresh token, so the one from sign-in is kept.
    assert stored.refresh_token is not None
    assert stored.refresh_token.get_secret_value() == REFRESH


@pytestmark_db
async def test_a_revoked_sign_in_marks_the_account_for_reconnection(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    apis: GoogleApis,
    http: httpx.AsyncClient,
) -> None:
    c = await _connected(client, test_db)
    await _expire_token(test_db, c)
    apis.token_answer = (400, {"error": "invalid_grant", "error_description": "revoked"})
    with pytest.raises(ApplicationError) as raised:
        await worker(test_db, s3_store, http).sync(request(c))
    assert (raised.value.type, raised.value.non_retryable) == ("integration_expired", True)
    assert apis.data_calls() == []
    async with tenant_session(c.ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, c.account_id)
    assert row is not None
    assert row.status == "expired"

    # Google turning the property away has the same effect.
    c2 = await _connected(client, test_db)
    apis.data_status = 403
    with pytest.raises(ApplicationError):
        await worker(test_db, s3_store, http).sync(request(c2))
    async with tenant_session(c2.ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, c2.account_id)
    assert row is not None
    assert row.status == "expired"


class _Opener:
    def __init__(self, kind: Literal["missing", "refused", "unavailable"]) -> None:
        self.kind = kind

    async def open(self, sealed: Sealed, context: Mapping[str, str], aad: bytes) -> bytes:
        raise VaultError(self.kind, "test")


@pytestmark_db
@pytest.mark.parametrize(
    ("kind", "error"), [("unavailable", TransientError), ("refused", AuthExpiredError)]
)
async def test_key_service_failures(
    client: AsyncClient,
    test_db: DbHandles,
    http: httpx.AsyncClient,
    kind: Literal["missing", "refused", "unavailable"],
    error: type[Exception],
) -> None:
    c = await _connected(client, test_db)
    access = CredentialAccess(_Opener(kind), build_sealer(SETTINGS), http, {})
    async with tenant_session(c.ctx, test_db.app_maker) as s:
        row = await s.get(IntegrationAccount, c.account_id)
        assert row is not None
        with pytest.raises(error):
            await access_token(s, c.ctx, access, row, "google", datetime.now(UTC))
        await s.execute(
            update(IntegrationAccount)
            .where(IntegrationAccount.id == c.account_id)
            .values(credential_id=None)
        )
        await s.refresh(row)
        with pytest.raises(AuthExpiredError, match="no sign-in"):
            await access_token(s, c.ctx, access, row, "google", datetime.now(UTC))
