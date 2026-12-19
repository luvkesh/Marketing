"""Google Search Console connector (backlogs 2.6.5 and 3.1.6) against recorded Google answers.

The answers follow the official response shapes (sites.list, sites resource and
searchAnalytics.query, read 2026-12-13, and the Search Analytics guides, read 2026-12-14;
links on the connector profile). No test reaches Google.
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
from mos.connectors.search_console import SearchConsole, parse, query_page_ref
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.measurement.models import DataSource, MetricObservation
from mos.orchestration.activities import SyncActivities
from mos.orchestration.types import SyncRequest
from mos.vault.keys import build_opener, build_sealer
from tests.conftest import DbHandles
from tests.connector_conformance import approved, check_profile, check_sync
from tests.helpers import auth, make_client
from tests.test_api_integrations import make_org
from tests.test_sign_in import ACCESS, REFRESH, SETTINGS

SCOPE = "https://www.googleapis.com/auth/webmasters"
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


def rows(*days: tuple[Any, float, float, float]) -> dict[str, Any]:
    return {
        "rows": [
            {"keys": [d], "clicks": c, "impressions": i, "ctr": c / i if i else 0, "position": p}
            for d, c, i, p in days
        ],
        "responseAggregationType": "byProperty",
    }


LONG_QUERY = "flights " + "x" * 200
# Top queries by clicks, one answer per day; 2026-11-02 has none listed.
BY_DAY = {
    "2026-11-01": rows(
        ("cheap flights delhi to goa", 9.0, 120.0, 3.5),
        ("example travel", 3.0, 40.0, 1.0),
        (LONG_QUERY, 1.0, 2.0, 4.0),
        ("  ", 1.0, 2.0, 4.0),
    ),
    "2026-11-03": rows(("cheap flights delhi to goa", 0.0, 15.0, 11.2)),
}

GOA = "https://www.example.com/goa"
DEALS = "https://www.example.com/deals"


def pairs(*rows_: tuple[str, str, float, float, float]) -> dict[str, Any]:
    return {
        "rows": [
            {"keys": [q, pg], "clicks": c, "impressions": i, "ctr": c / i, "position": p}
            for q, pg, c, i, p in rows_
        ],
        "responseAggregationType": "byPage",
    }


# Top query and page pairs by clicks, one answer per day; 2026-11-03 has none listed.
BY_PAIR = {
    "2026-11-01": pairs(
        ("goa packages", GOA, 4.0, 80.0, 3.0),
        ("goa packages", DEALS, 1.0, 60.0, 7.5),
        (LONG_QUERY, GOA, 1.0, 2.0, 4.0),
    ),
    "2026-11-02": pairs(("goa packages", GOA, 2.0, 50.0, 4.0)),
}


@dataclass
class Google:
    answer: dict[str, Any] = field(
        default_factory=lambda: rows(
            ("2026-11-01", 12.0, 340.0, 8.25), ("2026-11-03", 0.0, 15.0, 21.4)
        )
    )
    by_day: dict[str, dict[str, Any]] = field(default_factory=lambda: dict(BY_DAY))
    by_pair: dict[str, dict[str, Any]] = field(default_factory=lambda: dict(BY_PAIR))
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
        body = json.loads(request.content)
        if body.get("dimensions") == ["query", "page"]:
            assert body["startDate"] == body["endDate"]
            return httpx.Response(200, json=self.by_pair.get(body["startDate"], {"rows": []}))
        if body.get("dimensions") == ["query"]:
            assert body["startDate"] == body["endDate"]
            return httpx.Response(200, json=self.by_day.get(body["startDate"], {"rows": []}))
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


def by_query(drafts: list[Any], metric: str) -> list[tuple[date, str, Any]]:
    return [(d.period_start, d.entity_id, d.value) for d in drafts if d.metric_key == metric]


def test_profile_conforms() -> None:
    gsc = registry.connectors()["search_console"]
    assert isinstance(gsc, SearchConsole)
    check_profile(gsc)
    assert (gsc.profile.oauth_provider, gsc.profile.oauth_scopes) == ("google", (SCOPE,))
    assert gsc.profile.actions == ("website.sitemap_submit",)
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


async def test_queries_are_read_one_day_at_a_time() -> None:
    google = Google()
    gsc = connector(google)
    result = await gsc.sync(account(), "search_queries", WINDOW)
    check_sync(result, gsc, WINDOW)

    sent = [json.loads(q.content) for q in google.queries()]
    assert sent == [
        {
            "startDate": day,
            "endDate": day,
            "dimensions": ["query"],
            "type": "web",
            "dataState": "final",
            "rowLimit": 1000,
        }
        for day in ("2026-11-01", "2026-11-02", "2026-11-03")
    ]
    raw = json.loads(result.raw)
    assert [d["date"] for d in raw["days"]] == ["2026-11-01", "2026-11-02", "2026-11-03"]
    assert raw["days"][0]["response"] == BY_DAY["2026-11-01"]
    assert ACCESS not in result.raw.decode()

    drafts = list(result.observations)
    assert drafts == parse(result.raw, "organic_search")
    assert {(d.entity_type, d.channel, d.grain, d.value_status) for d in drafts} == {
        ("search_query", "organic_search", "day", "present")
    }
    # A query not listed on a day has no observation (missing, not zero); queries longer
    # than 200 characters and blank ones are left out.
    assert by_query(drafts, "query_clicks") == [
        (date(2026, 11, 1), "cheap flights delhi to goa", 9),
        (date(2026, 11, 1), "example travel", 3),
        (date(2026, 11, 3), "cheap flights delhi to goa", 0),
    ]
    assert [v for _, _, v in by_query(drafts, "query_impressions")] == [120, 40, 15]
    assert [v for _, _, v in by_query(drafts, "query_position_impressions")] == [
        Decimal("420.000000"),
        Decimal("40.000000"),
        Decimal("168.000000"),
    ]


async def test_query_and_page_pairs_are_read_one_day_at_a_time() -> None:
    google = Google()
    gsc = connector(google)
    result = await gsc.sync(account(), "search_query_pages", WINDOW)
    check_sync(result, gsc, WINDOW)

    sent = [json.loads(q.content) for q in google.queries()]
    assert sent == [
        {
            "startDate": day,
            "endDate": day,
            "dimensions": ["query", "page"],
            "type": "web",
            "dataState": "final",
            "rowLimit": 1000,
            "aggregationType": "auto",
        }
        for day in ("2026-11-01", "2026-11-02", "2026-11-03")
    ]
    drafts = list(result.observations)
    assert drafts == parse(result.raw, "organic_search")
    assert {(d.entity_type, d.value_status) for d in drafts} == {("search_query_page", "present")}
    # A pair not listed on a day has no observation (missing, not zero); long queries are left
    # out. The entity is the pair's hash; the texts are its dimensions.
    clicks = [
        (d.period_start, d.dimensions["query"], d.dimensions["page"], d.value)
        for d in drafts
        if d.metric_key == "query_page_clicks"
    ]
    assert clicks == [
        (date(2026, 11, 1), "goa packages", GOA, 4),
        (date(2026, 11, 1), "goa packages", DEALS, 1),
        (date(2026, 11, 2), "goa packages", GOA, 2),
    ]
    assert drafts[0].entity_id == query_page_ref("goa packages", GOA)
    assert len({d.entity_id for d in drafts}) == 2
    weighted = [d.value for d in drafts if d.metric_key == "query_page_position_impressions"]
    assert weighted == [Decimal("240.000000"), Decimal("450.000000"), Decimal("200.000000")]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"rows": [{"keys": ["a"], "clicks": 1, "impressions": 2}]}, "a query and page"),
        (pairs(("a", GOA, 1.0, 2.0, 1.0), ("a", GOA, 1.0, 2.0, 1.0)), "page twice"),
        (pairs(("a", GOA, 0.5, 2.0, 1.0)), "not whole"),
    ],
)
async def test_unreadable_query_page_answers_are_refused(
    answer: dict[str, Any], message: str
) -> None:
    google = Google(by_pair={"2026-11-02": answer})
    with pytest.raises(PermanentError, match=message):
        await connector(google).sync(account(), "search_query_pages", WINDOW)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"rows": [{"keys": ["a", "IN"], "clicks": 1, "impressions": 2}]}, "one query"),
        ({"rows": [{"keys": [7], "clicks": 1, "impressions": 2}]}, "one query"),
        (rows(("a", 1.0, 2.0, 1.0), ("a", 1.0, 2.0, 1.0)), "one query twice"),
        (rows(("a", 0.5, 2.0, 1.0)), "not whole"),
        (rows(("a", 1.0, 2.0, 0.5)), "invalid position"),
    ],
)
async def test_unreadable_query_answers_are_refused(answer: dict[str, Any], message: str) -> None:
    google = Google(by_day={"2026-11-02": answer})
    with pytest.raises(PermanentError, match=message):
        await connector(google).sync(account(), "search_queries", WINDOW)


def test_stored_query_answers_must_cover_the_window_once() -> None:
    def raw(*days: str) -> bytes:
        return json.dumps(
            {
                "resource": "search_queries",
                "window": {"start": "2026-11-01", "end": "2026-11-02"},
                "days": [{"date": d, "request": {}, "response": {}} for d in days],
            }
        ).encode()

    assert parse(raw("2026-11-01", "2026-11-02"), "organic_search") == []
    with pytest.raises(PermanentError, match="missing for some days"):
        parse(raw("2026-11-01"), "organic_search")
    with pytest.raises(PermanentError, match="twice"):
        parse(raw("2026-11-01", "2026-11-01", "2026-11-02"), "organic_search")
    with pytest.raises(PermanentError, match="outside the window"):
        parse(raw("2026-11-01", "2026-11-02", "2026-11-03"), "organic_search")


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

    # Per-query rows (3.1.6) go into the same source under their own metric keys, so they
    # never add to the daily totals.
    queries = await worker.sync(
        SyncRequest(
            org_id=org.org_id,
            brand_id=org.brand_id,
            account_id=account_id,
            resource="search_queries",
            window_start=WINDOW.start,
            window_end=WINDOW.end,
        )
    )
    assert (queries.created, queries.written) == (True, 9)
    assert len(google.queries()) == 1 + 3

    async def calculated(kpi: str) -> Any:
        r = await client.post(
            f"{org.base}/brands/{org.brand_id}/measurement/calculations",
            json={
                "kpi": kpi,
                "period_start": WINDOW.start.isoformat(),
                "period_end": WINDOW.end.isoformat(),
                "realm": "live",
            },
            headers=auth(org.owner),
        )
        assert r.status_code == 201, r.text
        return r.json()

    daily = await calculated("ctr")
    listed = await calculated("search_query_clicks")
    ctr = await calculated("search_query_ctr")
    position = await calculated("search_query_position")
    # The daily totals are untouched by the per-query rows: 2026-11-02 stays missing there.
    assert (daily["status"], daily["rows"]) == ("unavailable", 3)
    assert daily["reason"] == "missing input: clicks (1 of 3 rows)"
    assert (listed["value"], listed["classification"]) == ("12", "measured")
    # (9 + 3 + 0) / (120 + 40 + 15) and (420 + 40 + 168) / 175.
    assert ctr["inputs"] == {"query_clicks": "12", "query_impressions": "175"}
    assert (ctr["status"], ctr["value"]) == ("ok", "6.86")
    assert position["value"] == "3.6"

    async with tenant_session(ctx, test_db.app_maker) as s:
        goa = list(
            await s.scalars(
                select(MetricObservation)
                .where(
                    MetricObservation.metric_key == "query_impressions",
                    MetricObservation.entity_id == "cheap flights delhi to goa",
                )
                .order_by(MetricObservation.period_start)
            )
        )
    assert [(o.entity_type, o.period_start, o.value) for o in goa] == [
        ("search_query", date(2026, 11, 1), Decimal(120)),
        ("search_query", date(2026, 11, 3), Decimal(15)),
    ]


# --- sitemap resubmission (backlog 6.9.4; sitemaps.submit and sitemaps.get read 2026-12-17) --


async def test_a_sitemap_is_resubmitted_and_read_back() -> None:
    sent: list[httpx.Request] = []
    submitted_at = "2026-12-17T09:30:00.123Z"

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.method == "PUT":
            return httpx.Response(204)
        return httpx.Response(
            200,
            json={
                "path": "https://shop.example.com/sitemap.xml",
                "lastSubmitted": submitted_at,
                "isPending": True,
                "isSitemapsIndex": False,
                "warnings": "0",
                "errors": "0",
            },
        )

    connector = SearchConsole(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    account = Account(
        uuid4(), uuid4(), "sc-domain:example.com", "live", access_token=SecretStr("t-1")
    )
    action = approved(
        "website.sitemap_submit",
        key="sitemap-1",
        sitemap_url="https://shop.example.com/sitemap.xml",
        submitted_after="2026-12-17T09:29:00+00:00",
    )
    done = await connector.execute(account, action)
    assert (done.status, done.platform_ref) == ("succeeded", "https://shop.example.com/sitemap.xml")
    put = sent[0]
    assert put.method == "PUT"
    assert put.content == b""
    assert put.url.raw_path == (
        b"/webmasters/v3/sites/sc-domain%3Aexample.com/sitemaps/"
        b"https%3A%2F%2Fshop.example.com%2Fsitemap.xml"
    )
    assert put.headers["Authorization"] == "Bearer t-1"
    verified = await connector.verify_execution(account, action, done)
    assert verified.verified, verified.detail
    assert sent[1].method == "GET"
    assert sent[1].url.raw_path == put.url.raw_path
    # Submitted long before the send: not this submission.
    submitted_at = "2026-11-01T00:00:00Z"
    assert not (await connector.verify_execution(account, action, done)).verified
    # A sitemap off the property is refused before anything is sent.
    off = approved(
        "website.sitemap_submit", key="sitemap-2", sitemap_url="https://other.example/s.xml"
    )
    with pytest.raises(PermanentError, match="not on this property"):
        await connector.execute(account, off)
    assert len(sent) == 3


async def test_a_sign_in_without_write_access_is_signed_in_again() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED"}})

    connector = SearchConsole(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    account = Account(uuid4(), uuid4(), SITE, "live", access_token=SecretStr("t-1"))
    action = approved("website.sitemap_submit", key="sitemap-3", sitemap_url=f"{SITE}sitemap.xml")
    with pytest.raises(AuthExpiredError, match="PERMISSION_DENIED"):
        await connector.execute(account, action)
