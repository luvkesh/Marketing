"""Numbers for single pages (backlog 6.3.2): Search Console and Google Analytics read each
tracked page on its own, against recorded answers in the documented shapes
(searchAnalytics.query read 2026-12-14; runReport and FilterExpression read 2026-12-14),
and their simulated twins over the API. No test reaches Google.
"""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.connectors import registry
from mos.connectors.ga4 import GoogleAnalytics
from mos.connectors.ga4 import parse as parse_traffic
from mos.connectors.pages import AddressError, https_url
from mos.connectors.sdk import (
    Account,
    AuthExpiredError,
    ObservationDraft,
    PermanentError,
    RateLimitedError,
    SyncWindow,
)
from mos.connectors.search_console import SearchConsole, property_page
from mos.connectors.search_console import parse as parse_search
from mos.connectors.simulated.pages import SimulatedAnalytics, SimulatedSearchConsole
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement.models import MetricObservation
from mos.measurement.registry import registry as kpis
from tests.conftest import DbHandles
from tests.connector_conformance import check_profile, demo_account
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team

WINDOW = SyncWindow(date(2026, 11, 1), date(2026, 11, 3))
HOME = "https://www.example.com/"
FLIGHTS = "https://www.example.com/flights"
HOTELS = "https://www.example.com/Hotels"


def live(ref: str, *pages: str) -> Account:
    return replace(
        demo_account(ref), realm="live", tracked_urls=pages, access_token=SecretStr("ya29.x")
    )


def series(drafts: list[ObservationDraft], metric: str) -> list[tuple[str | None, date, Any, str]]:
    return [
        (d.entity_id, d.period_start, d.value, d.value_status)
        for d in drafts
        if d.metric_key == metric
    ]


def test_every_page_metric_is_a_kpi_input_and_never_crosses_channels() -> None:
    inputs = {name for k in kpis().latest() for name in k.inputs}
    for platform in ("search_console", "ga4", "simulated_search_console", "simulated_analytics"):
        profile = registry.connectors()[platform].profile
        assert profile.page_numbers is not None
        assert profile.page_numbers.resource in profile.sync_resources
        assert profile.page_numbers.max_tracked == 25
        check_profile(registry.connectors()[platform])
    page_metrics = {
        "page_clicks",
        "page_impressions",
        "page_position_impressions",
        "landing_sessions",
        "landing_key_events",
    }
    assert page_metrics <= inputs
    for kpi in kpis().latest():
        if set(kpi.inputs) & page_metrics:
            # A page's numbers are counted by page; they never add up to the site's.
            assert set(kpi.inputs) <= page_metrics, kpi.key
            assert kpi.cross_channel_sum_allowed is False, kpi.key


def test_page_addresses() -> None:
    assert https_url("HTTPS://WWW.Example.com/Flights") == "https://www.example.com/Flights"
    assert https_url("https://www.example.com") == HOME
    for bad, message in [
        ("/flights", "full address"),
        ("http://www.example.com/", "HTTPS"),
        ("https://www.example.com:8443/", "no port"),
        ("https://www.example.com/?q=1", "query"),
        ("https://www.example.com/#top", "fragment"),
        ("https://www.example.com/" + "x" * 200, "at most 200"),
    ]:
        with pytest.raises(AddressError, match=message):
            https_url(bad)
    # A domain property reads its domain and every subdomain.
    assert property_page("sc-domain:example.com", FLIGHTS) == FLIGHTS
    assert property_page("sc-domain:example.com", "https://example.com/") == "https://example.com/"
    with pytest.raises(AddressError, match=r"not on example\.com"):
        property_page("sc-domain:example.com", "https://notexample.com/")
    # A URL-prefix property reads pages under its prefix; a path is a page of its host.
    assert property_page(HOME, "/flights") == FLIGHTS
    assert (
        property_page("https://www.example.com/blog/", "/blog/") == "https://www.example.com/blog/"
    )
    with pytest.raises(AddressError, match="not under"):
        property_page("https://www.example.com/blog/", "/flights")
    with pytest.raises(AddressError, match="not under"):
        property_page(HOME, "https://example.com/flights")
    with pytest.raises(AddressError, match="HTTPS"):
        property_page("http://www.example.com/", "http://www.example.com/flights")


# --- Search Console ----------------------------------------------------------------------------


def sc_rows(*days: tuple[str, int, int, float]) -> dict[str, Any]:
    return {
        "rows": [
            {"keys": [d], "clicks": c, "impressions": i, "ctr": c / i, "position": p}
            for d, c, i, p in days
        ],
        "responseAggregationType": "byPage",
    }


class Search:
    def __init__(self, by_page: dict[str, dict[str, Any]], days: dict[str, Any]) -> None:
        self.by_page, self.days = by_page, days
        self.bodies: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        if "dimensionFilterGroups" not in body:
            return httpx.Response(200, json=self.days)
        (group,) = body["dimensionFilterGroups"]
        (only,) = group["filters"]
        return httpx.Response(200, json=self.by_page.get(only["expression"], {}))


def search(fake: Search) -> SearchConsole:
    return SearchConsole(httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)))


async def test_search_console_reads_each_page_on_its_own() -> None:
    # The property has final data for 1 and 2 November; 3 November is not final yet.
    days = sc_rows(("2026-11-01", 50, 4000, 9.5), ("2026-11-02", 40, 3500, 10.0))
    fake = Search({FLIGHTS: sc_rows(("2026-11-01", 4, 120, 3.25))}, days)
    result = await search(fake).sync(live(HOME, FLIGHTS, HOTELS), "page_search", WINDOW)

    assert len(fake.bodies) == 3
    assert "dimensionFilterGroups" not in fake.bodies[0]
    for body, page in zip(fake.bodies[1:], (FLIGHTS, HOTELS), strict=True):
        assert body["dimensions"] == ["date"]
        assert (body["dataState"], body["type"], body["aggregationType"]) == (
            "final",
            "web",
            "auto",
        )
        assert body["dimensionFilterGroups"] == [
            {
                "groupType": "and",
                "filters": [{"dimension": "page", "operator": "equals", "expression": page}],
            }
        ]
    drafts = list(result.observations)
    assert {(d.entity_type, d.channel) for d in drafts} == {("page", "organic_search")}
    # Listed: its numbers. Not listed on a final day: zero. Not final: missing.
    assert series(drafts, "page_clicks") == [
        (FLIGHTS, date(2026, 11, 1), 4, "present"),
        (FLIGHTS, date(2026, 11, 2), 0, "present"),
        (FLIGHTS, date(2026, 11, 3), None, "missing"),
        (HOTELS, date(2026, 11, 1), 0, "present"),
        (HOTELS, date(2026, 11, 2), 0, "present"),
        (HOTELS, date(2026, 11, 3), None, "missing"),
    ]
    assert series(drafts, "page_position_impressions")[0][2] == Decimal("390.000000")
    # Stored unchanged, and parsed again from the stored answer alone.
    assert parse_search(result.raw, "organic_search") == drafts


async def test_search_console_page_answers_that_are_refused() -> None:
    days = sc_rows(("2026-11-01", 50, 4000, 9.5))
    for answer, message in [
        (sc_rows(("2026-11-02", 1, 10, 2.0)), "the property does not have"),
        (sc_rows(("2026-11-01", 1, 10, 2.0), ("2026-11-01", 1, 10, 2.0)), "one day twice"),
        (sc_rows(("2026-11-09", 1, 10, 2.0)), "outside the window"),
    ]:
        fake = Search({FLIGHTS: answer}, days)
        with pytest.raises(PermanentError, match=message):
            await search(fake).sync(live(HOME, FLIGHTS), "page_search", WINDOW)
    # Without tracked pages only the property's days are asked for, and nothing is stored.
    fake = Search({}, days)
    result = await search(fake).sync(live(HOME), "page_search", WINDOW)
    assert (len(fake.bodies), result.observations) == (1, ())


# --- Google Analytics --------------------------------------------------------------------------


def report(dims: list[str], metrics: list[str], rows: list[list[str]], **meta: Any) -> Any:
    return {
        "dimensionHeaders": [{"name": d} for d in dims],
        "metricHeaders": [{"name": m, "type": "TYPE_INTEGER"} for m in metrics],
        "rows": [
            {
                "dimensionValues": [{"value": v} for v in row[: len(dims)]],
                "metricValues": [{"value": v} for v in row[len(dims) :]],
            }
            for row in rows
        ],
        "rowCount": len(rows),
        "metadata": {"currencyCode": "INR", "timeZone": "Asia/Kolkata", **meta},
    }


DAYS = report(["date"], ["sessions"], [["20261101", "900"], ["20261102", "0"]])
PAGES = ["date", "hostName", "landingPage"]


class Analytics:
    def __init__(self, days: Any, pages: Any) -> None:
        self.days, self.pages = days, pages
        self.bodies: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/properties/123:runReport"
        body = json.loads(request.content)
        self.bodies.append(body)
        return httpx.Response(200, json=self.pages if "dimensionFilter" in body else self.days)


def analytics(fake: Analytics) -> GoogleAnalytics:
    return GoogleAnalytics(httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)))


async def test_analytics_reads_sessions_that_began_on_each_page() -> None:
    pages = report(
        PAGES,
        ["sessions", "keyEvents"],
        [
            ["20261101", "www.example.com", "/flights", "40", "3.0"],
            ["20261101", "shop.example.com", "/flights", "7", "1"],
        ],
    )
    fake = Analytics(DAYS, pages)
    other = "https://shop.example.com/flights"
    result = await analytics(fake).sync(
        live("properties/123", FLIGHTS, other), "page_traffic", WINDOW
    )
    days_body, pages_body = fake.bodies
    assert days_body["keepEmptyRows"] is True
    assert [d["name"] for d in pages_body["dimensions"]] == PAGES
    assert [m["name"] for m in pages_body["metrics"]] == ["sessions", "keyEvents"]
    assert pages_body["dimensionFilter"] == {
        "andGroup": {
            "expressions": [
                {
                    "filter": {
                        "fieldName": "hostName",
                        "inListFilter": {
                            "values": ["shop.example.com", "www.example.com"],
                            "caseSensitive": False,
                        },
                    }
                },
                {
                    "filter": {
                        "fieldName": "landingPage",
                        "inListFilter": {"values": ["/flights"], "caseSensitive": True},
                    }
                },
            ]
        }
    }
    drafts = list(result.observations)
    assert {(d.entity_type, d.channel) for d in drafts} == {("page", "website")}
    # A processed day without a row for the page is a zero; an unprocessed one is missing.
    assert series(drafts, "landing_sessions") == [
        (FLIGHTS, date(2026, 11, 1), 40, "present"),
        (FLIGHTS, date(2026, 11, 2), 0, "present"),
        (FLIGHTS, date(2026, 11, 3), None, "missing"),
        (other, date(2026, 11, 1), 7, "present"),
        (other, date(2026, 11, 2), 0, "present"),
        (other, date(2026, 11, 3), None, "missing"),
    ]
    assert [v for _, _, v, _ in series(drafts, "landing_key_events")] == [3, 0, None, 1, 0, None]
    assert parse_traffic(result.raw, "website") == drafts


async def test_analytics_estimates_and_thresholds_are_not_measured() -> None:
    one = [["20261101", "www.example.com", "/flights", "40", "3"]]
    sampled = report(PAGES, ["sessions", "keyEvents"], one, samplingMetadatas=[{"x": "1"}])
    result = await analytics(Analytics(DAYS, sampled)).sync(
        live("properties/123", FLIGHTS), "page_traffic", WINDOW
    )
    assert {(v, s) for _, _, v, s in series(list(result.observations), "landing_sessions")} == {
        (None, "missing")
    }
    held = report(PAGES, ["sessions", "keyEvents"], one, subjectToThresholding=True)
    result = await analytics(Analytics(DAYS, held)).sync(
        live("properties/123", FLIGHTS), "page_traffic", WINDOW
    )
    assert [(v, s) for _, _, v, s in series(list(result.observations), "landing_sessions")] == [
        (40, "present"),
        (None, "withheld"),
        (None, "missing"),
    ]
    folded = report(PAGES, ["sessions", "keyEvents"], one, dataLossFromOtherRow=True)
    result = await analytics(Analytics(DAYS, folded)).sync(
        live("properties/123", FLIGHTS), "page_traffic", WINDOW
    )
    assert [s for _, _, _, s in series(list(result.observations), "landing_sessions")] == [
        "present",
        "missing",
        "missing",
    ]
    fraction = report(
        PAGES, ["sessions", "keyEvents"], [["20261101", "www.example.com", "/flights", "4", "1.5"]]
    )
    with pytest.raises(PermanentError, match="not whole"):
        await analytics(Analytics(DAYS, fraction)).sync(
            live("properties/123", FLIGHTS), "page_traffic", WINDOW
        )
    twice = report(PAGES, ["sessions", "keyEvents"], one + one)
    with pytest.raises(PermanentError, match="twice"):
        await analytics(Analytics(DAYS, twice)).sync(
            live("properties/123", FLIGHTS), "page_traffic", WINDOW
        )
    # Without tracked pages nothing is asked for.
    fake = Analytics(DAYS, sampled)
    result = await analytics(fake).sync(live("properties/123"), "page_traffic", WINDOW)
    assert (fake.bodies, result.observations) == ([], ())


# --- the twins ---------------------------------------------------------------------------------

NOW = datetime(2026, 11, 5, 9, tzinfo=UTC)


def demo(ref: str, *pages: str) -> Account:
    return replace(demo_account(ref), tracked_urls=pages)


async def test_search_console_twin() -> None:
    twin = SimulatedSearchConsole(clock=lambda: NOW)
    assert twin.page_address("shop.example", "https://www.shop.example/a") == (
        "https://www.shop.example/a"
    )
    with pytest.raises(AddressError):
        twin.page_address("shop.example", "https://other.example/")
    window = SyncWindow(date(2026, 10, 1), date(2026, 11, 4))
    pages = ("https://shop.example/flights", "https://shop.example/nodata")
    result = await twin.sync(demo("shop.example", *pages), "page_search", window)
    clicks = series(list(result.observations), "page_clicks")
    flights = [(day, v, s) for page, day, v, s in clicks if page == pages[0]]
    # Days less than two days before today are not final yet: missing.
    assert [s for day, _, s in flights if day >= date(2026, 11, 4)] == ["missing"]
    final = [v for day, v, _ in flights if day < date(2026, 11, 4)]
    assert all(isinstance(v, int) for v in final)
    assert 0 in final
    assert any(v for v in final)
    assert {v for page, day, v, _ in clicks if page == pages[1] and day < date(2026, 11, 4)} == {0}
    # The same window gives the same answer.
    again = await twin.sync(demo("shop.example", *pages), "page_search", window)
    assert again.raw == result.raw
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.sync(replace(demo("shop.example"), realm="live"), "page_search", window)
    with pytest.raises(AuthExpiredError):
        await twin.sync(demo("shop.example:auth_expired"), "page_search", window)
    with pytest.raises(RateLimitedError):
        await twin.sync(demo("shop.example:rate_limited"), "page_search", window)
    with pytest.raises(PermanentError, match="unknown resource"):
        await twin.sync(demo("shop.example"), "page_traffic", window)


async def test_analytics_twin() -> None:
    twin = SimulatedAnalytics(clock=lambda: NOW)
    window = SyncWindow(date(2026, 10, 20), date(2026, 11, 5))
    page = "https://shop.example/flights"
    result = await twin.sync(demo("demo-property", page), "page_traffic", window)
    sessions = series(list(result.observations), "landing_sessions")
    # Today is not processed yet.
    assert sessions[-1][2:] == (None, "missing")
    assert all(s == "present" for _, _, _, s in sessions[:-1])
    events = series(list(result.observations), "landing_key_events")
    assert all(e[2] <= s[2] for s, e in zip(sessions[:-1], events[:-1], strict=True))
    held = await twin.sync(demo("demo-property:thresholded", page), "page_traffic", window)
    statuses = {s for _, _, _, s in series(list(held.observations), "landing_sessions")}
    assert statuses <= {"present", "withheld", "missing"}
    assert "withheld" in statuses
    sampled = await twin.sync(demo("demo-property:sampled", page), "page_traffic", window)
    assert {s for *_, s in series(list(sampled.observations), "landing_sessions")} == {"missing"}


async def test_analytics_twin_ends_days_in_the_property_zone() -> None:
    """A practice property counts days in the business's zone: at 19:00 UTC it is already the
    next day in India, so the UTC date is a finished (processed) day there."""
    late = datetime(2026, 12, 27, 19, tzinfo=UTC)
    twin = SimulatedAnalytics(clock=lambda: late)
    window = SyncWindow(date(2026, 12, 27), date(2026, 12, 28))
    page = "https://shop.example/flights"
    india = replace(demo("demo-property", page), time_zone="Asia/Kolkata")
    sessions = series(
        list((await twin.sync(india, "page_traffic", window)).observations), "landing_sessions"
    )
    assert [s for *_, s in sessions] == ["present", "missing"]
    utc = replace(demo("demo-property", page), time_zone="UTC")
    sessions = series(
        list((await twin.sync(utc, "page_traffic", window)).observations), "landing_sessions"
    )
    assert [s for *_, s in sessions] == ["missing", "missing"]


# --- over the API ------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def connect(t: Team, platform: str, ref: str) -> dict[str, Any]:
    return await t.made(
        "owner",
        "POST",
        "/integrations",
        {"platform": platform, "account_ref": ref, "display_name": ref},
    )


@pytest.mark.integration
async def test_tracked_pages_are_read_by_the_sync(t: Team, test_db: DbHandles) -> None:
    listed = await t.client.get(f"/api/v1/orgs/{t.org}/connectors", headers=auth(t.subs["owner"]))
    flags = {c["platform"]: c["page_numbers"] for c in listed.json()}
    assert flags["search_console"] is flags["simulated_analytics"] is True
    assert flags["simulated_social"] is False

    search_account = await connect(t, "simulated_search_console", "shop.example")
    assert search_account["tracked_urls"] == []
    path = f"/integrations/{search_account['id']}/pages"
    pages = {"urls": ["https://shop.example/flights", "https://www.shop.example/flights"]}
    # Data managers set them; a marketer may not; pages outside the property are refused.
    assert (await t.call("marketer", "PUT", path, pages)).status_code == 403
    bad = await t.call("owner", "PUT", path, {"urls": ["https://other.example/"]})
    assert problem(bad) == (422, "invalid_page")
    many = {"urls": [f"https://shop.example/p{i}" for i in range(26)]}
    assert problem(await t.call("owner", "PUT", path, many)) == (422, "too_many_pages")
    tracked = await t.made("owner", "PUT", path, pages)
    assert tracked["tracked_urls"] == pages["urls"]

    traffic = await connect(t, "simulated_analytics", "demo-property")
    paths = await t.call(
        "owner", "PUT", f"/integrations/{traffic['id']}/pages", {"urls": ["/flights"]}
    )
    assert problem(paths) == (422, "invalid_page")
    await t.made(
        "owner",
        "PUT",
        f"/integrations/{traffic['id']}/pages",
        {"urls": ["https://shop.example/flights"]},
    )

    end = datetime.now(UTC).date() - timedelta(days=3)
    window = {"window_start": (end - timedelta(days=6)).isoformat(), "window_end": end.isoformat()}
    for account, resource in ((search_account, "page_search"), (traffic, "page_traffic")):
        synced = await t.made(
            "owner",
            "POST",
            f"/integrations/{account['id']}/sync",
            {"resource": resource} | window,
        )
        assert synced["written"] > 0

    ctx = OrgContext(org_id=UUID(t.org), actor_type="system", actor_id=None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = (
            await session.execute(
                select(MetricObservation.metric_key, MetricObservation.entity_id)
                .where(MetricObservation.entity_type == "page")
                .order_by(MetricObservation.metric_key, MetricObservation.entity_id)
                .distinct()
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("landing_key_events", "https://shop.example/flights"),
        ("landing_sessions", "https://shop.example/flights"),
        ("page_clicks", "https://shop.example/flights"),
        ("page_clicks", "https://www.shop.example/flights"),
        ("page_impressions", "https://shop.example/flights"),
        ("page_impressions", "https://www.shop.example/flights"),
        ("page_position_impressions", "https://shop.example/flights"),
        ("page_position_impressions", "https://www.shop.example/flights"),
    ]


@pytest.mark.integration
async def test_tracked_pages_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    account = await connect(t, "simulated_search_console", "shop.example")
    other = await team(client, test_db)
    r = await other.call(
        "owner",
        "PUT",
        f"/integrations/{account['id']}/pages",
        {"urls": ["https://shop.example/flights"]},
    )
    assert r.status_code == 404
    social = await connect(other, "simulated_social", "demo-1")
    refused = await other.call(
        "owner",
        "PUT",
        f"/integrations/{social['id']}/pages",
        {"urls": ["https://shop.example/flights"]},
    )
    assert problem(refused) == (422, "no_page_reads")
