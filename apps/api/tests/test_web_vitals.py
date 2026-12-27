"""Core Web Vitals (backlog 6.3.1): field numbers from the Chrome UX Report and lab runs
from PageSpeed Insights, read on the simulated service, stored in measurement apart from
each other (P6 exit 3), and shown for a site's origin and tracked pages."""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.connectors.sdk import (
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
)
from mos.connectors.simulated.web_vitals import SimulatedWebVitals
from mos.connectors.web_vitals import (
    FIELD_METRICS,
    FIELD_RESOURCE,
    LAB_METRICS,
    AddressError,
    field_observations,
    lab_observations,
    page_url,
)
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement.models import MetricObservation
from mos.measurement.registry import registry
from tests.conftest import DbHandles
from tests.connector_conformance import demo_account
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_sites import wordpress_site

ORIGIN = "https://demo-wp.wordpress.simulated.invalid"
WINDOW = SyncWindow(date(2026, 12, 12), date(2026, 12, 13))


def test_field_and_lab_numbers_never_share_a_kpi() -> None:
    """P6 exit 3: field and lab, and phones and desktops, have their own metric keys, and
    each vitals KPI reads one of them, from one row, never combined across channels."""
    assert not set(FIELD_METRICS) & set(LAB_METRICS)
    vitals = [k for k in registry().latest() if k.key.startswith(("field_", "lab_"))]
    assert len(vitals) == len(FIELD_METRICS) + len(LAB_METRICS) == 12
    for kpi in vitals:
        assert list(kpi.inputs) == [kpi.key]
        assert kpi.aggregation == "not_additive"
        assert not kpi.cross_channel_sum_allowed
        assert kpi.direction == "lower_is_better"
    for kpi in registry().latest():
        inputs = set(kpi.inputs)
        assert not (inputs & set(FIELD_METRICS) and inputs & set(LAB_METRICS)), kpi.key
        assert not (
            {i for i in inputs if i.endswith("_phone")}
            and {i for i in inputs if i.endswith("_desktop")}
        ), kpi.key


def test_page_addresses() -> None:
    assert page_url(ORIGIN, "/flights") == f"{ORIGIN}/flights"
    assert page_url(ORIGIN, f"{ORIGIN}/") == f"{ORIGIN}/"
    assert page_url(ORIGIN, "https://DEMO-WP.wordpress.simulated.invalid/a") == f"{ORIGIN}/a"
    # People often leave out the leading slash, or the scheme of the site's own address.
    assert page_url(ORIGIN, "flights") == f"{ORIGIN}/flights"
    assert page_url(ORIGIN, "demo-wp.wordpress.simulated.invalid/a") == f"{ORIGIN}/a"
    for bad, says in [
        ("https://other.example/flights", "not on"),
        ("http://demo-wp.wordpress.simulated.invalid/a", "HTTPS"),
        ("/search?q=goa", "query"),
        ("/about#team", "fragment"),
        ("/" + "a" * 200, "at most"),
        ("not a url at all", "not a web address"),
        ("http://demo-wp.wordpress.simulated.invalid", "HTTPS"),
    ]:
        with pytest.raises(AddressError, match=says):
            page_url(ORIGIN, bad)


async def test_twin_reads_the_origin_and_tracked_pages() -> None:
    twin = SimulatedWebVitals()
    account = demo_account("demo-wp.wordpress.simulated.invalid")
    pages = (f"{ORIGIN}/flights", f"{ORIGIN}/nodata", f"{ORIGIN}/no-inp")
    tracked = replace(account, tracked_urls=pages)
    result = await twin.sync(tracked, FIELD_RESOURCE, WINDOW)
    again = await twin.sync(tracked, FIELD_RESOURCE, WINDOW)
    assert result.raw == again.raw
    # Observations are read from the stored answer alone.
    assert list(result.observations) == field_observations(result.raw)
    by = {(o.entity_id, o.metric_key): o for o in result.observations}
    assert len(by) == 4 * 6 == len(result.observations)
    origin_lcp = by[(ORIGIN, "field_lcp_p75_phone")]
    assert origin_lcp.entity_type == "origin"
    assert origin_lcp.period_start == origin_lcp.period_end == WINDOW.end
    assert origin_lcp.dimensions["first_date"] == "2026-11-16"
    assert origin_lcp.value is not None
    assert origin_lcp.value > by[(ORIGIN, "field_lcp_p75_desktop")].value  # type: ignore[operator]
    cls = by[(ORIGIN, "field_cls_p75_phone")].value
    assert isinstance(cls, Decimal)
    assert Decimal(0) <= cls < 1
    assert cls == cls.quantize(Decimal("0.01"))
    assert by[(f"{ORIGIN}/flights", "field_inp_p75_desktop")].entity_type == "page"
    # Too few visits: missing, never zero; a record without INP leaves only INP missing.
    for key in FIELD_METRICS:
        assert by[(f"{ORIGIN}/nodata", key)].value_status == "missing"
    no_inp = {k: by[(f"{ORIGIN}/no-inp", k)].value_status for k in FIELD_METRICS}
    assert no_inp["field_inp_p75_phone"] == no_inp["field_inp_p75_desktop"] == "missing"
    assert no_inp["field_lcp_p75_phone"] == "present"
    answers = json.loads(result.raw)["answers"]
    assert {a["status"] for a in answers} == {200, 404}


async def test_twin_lab_runs_ignore_field_data_in_the_answer() -> None:
    at = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)
    twin = SimulatedWebVitals(clock=lambda: at)
    account = demo_account("demo-wp.wordpress.simulated.invalid")
    result = await twin.lab_run(account, f"{ORIGIN}/flights", "phone")
    body = json.loads(result.raw)["body"]
    # PageSpeed Insights also carries CrUX field data; it never becomes a stored number.
    assert body["loadingExperience"]["metrics"]
    assert list(result.observations) == lab_observations(result.raw)
    values = {o.metric_key: o for o in result.observations}
    assert set(values) == {"lab_lcp_phone", "lab_cls_phone", "lab_tbt_phone"}
    for o in values.values():
        assert o.period_start == o.period_end == at.date()
        assert o.entity_type == "page"
        assert o.value is not None
        assert o.value < 999999
        assert o.dimensions["service"] == "pagespeed"
    lcp = body["lighthouseResult"]["audits"]["largest-contentful-paint"]["numericValue"]
    assert values["lab_lcp_phone"].value == Decimal(str(lcp)).quantize(Decimal(1))
    desktop = await twin.lab_run(account, f"{ORIGIN}/flights", "desktop")
    slower = {o.metric_key: o.value for o in desktop.observations}["lab_lcp_desktop"]
    assert slower is not None
    assert slower < values["lab_lcp_phone"].value
    with pytest.raises(PermanentError, match="not on"):
        await twin.lab_run(account, "https://other.example/", "phone")
    with pytest.raises(PermanentError, match="could not load"):
        await twin.lab_run(account, f"{ORIGIN}/lab-fails", "phone")


async def test_twin_failures() -> None:
    twin = SimulatedWebVitals()
    with pytest.raises(AuthExpiredError):
        await twin.sync(demo_account("site.example:auth_expired"), FIELD_RESOURCE, WINDOW)
    with pytest.raises(RateLimitedError):
        await twin.lab_run(demo_account("site.example:rate_limited"), "/", "phone")
    empty = await twin.sync(demo_account("site.example:no_data"), FIELD_RESOURCE, WINDOW)
    assert {o.value_status for o in empty.observations} == {"missing"}
    live = replace(demo_account(), realm="live")
    with pytest.raises(PermanentError, match="demo realm"):
        await twin.sync(live, FIELD_RESOURCE, WINDOW)
    with pytest.raises(PermanentError):
        await twin.sync(demo_account(), "post_metrics", WINDOW)


# --- over the API ------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def _values(reading: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["kpi"]: v for v in reading["values"]}


def _reading(address: dict[str, Any], kind: str, form_factor: str) -> dict[str, Any]:
    found: dict[str, Any] = next(r for r in address[kind] if r["form_factor"] == form_factor)
    return found


@pytest.mark.integration
async def test_a_sites_vitals_field_and_lab_apart(t: Team, test_db: DbHandles) -> None:
    site = await wordpress_site(t)
    path = f"/sites/{site['id']}/vitals"
    before = await t.made("viewer", "GET", path, None)
    assert before["account"] is None
    assert before["reason"] == "No Core Web Vitals account reads this site."
    assert before["origin"] == ORIGIN

    # Connecting goes through the gateway as any integration does; only managers may.
    refused = await t.call("marketer", "POST", path, {"platform": "simulated_web_vitals"})
    assert refused.status_code == 403
    wrong = await t.call("owner", "POST", path, {"platform": "simulated_email"})
    assert problem(wrong) == (422, "not_web_vitals")
    # A live site (an address, no simulated CMS) never gets the simulated account's numbers.
    real = await t.made(
        "owner", "POST", "/sites", {"name": "Real", "base_url": f"https://r{uuid4().hex[:8]}.in"}
    )
    assert real["data_realm"] == "live"
    mixed = await t.call(
        "owner", "POST", f"/sites/{real['id']}/vitals", {"platform": "simulated_web_vitals"}
    )
    assert problem(mixed) == (422, "realm_mismatch")
    made = await t.call("owner", "POST", path, {"platform": "simulated_web_vitals"})
    assert made.status_code == 201, made.text
    vitals = made.json()
    account = vitals["account"]
    assert account["platform"] == "simulated_web_vitals"
    assert account["data_realm"] == "demo"
    assert account["tracked_urls"] == []
    assert account["max_tracked"] == 25
    assert vitals["reason"] == "Not read yet: field numbers are read once a day."
    origin = vitals["addresses"][0]
    assert origin["kind"] == "origin"
    assert origin["url"] == ORIGIN
    assert {v["reason"] for r in origin["field"] for v in r["values"]} == {
        "Not read yet: field numbers are read once a day."
    }
    again = await t.call("owner", "POST", path, {"platform": "simulated_web_vitals"})
    assert again.status_code == 200

    # Pages tracked beside the origin: data managers only, on the site, no queries.
    pages = {"urls": ["/flights", f"{ORIGIN}/nodata", "/flights"]}
    assert (await t.call("marketer", "PUT", f"{path}/pages", pages)).status_code == 403
    bad = await t.call("owner", "PUT", f"{path}/pages", {"urls": ["https://other.example/"]})
    assert problem(bad) == (422, "invalid_page")
    many = await t.call("owner", "PUT", f"{path}/pages", {"urls": [f"/p{i}" for i in range(26)]})
    assert problem(many) == (422, "too_many_pages")
    tracked = await t.made("owner", "PUT", f"{path}/pages", pages)
    assert tracked["account"]["tracked_urls"] == [f"{ORIGIN}/flights", f"{ORIGIN}/nodata"]
    assert [a["url"] for a in tracked["addresses"]] == [
        ORIGIN,
        f"{ORIGIN}/flights",
        f"{ORIGIN}/nodata",
    ]

    # The daily read (here asked for by hand, as the scheduled sync does).
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    synced = await t.made(
        "owner",
        "POST",
        f"/integrations/{account['id']}/sync",
        {
            "resource": "field_vitals",
            "window_start": yesterday.isoformat(),
            "window_end": yesterday.isoformat(),
        },
    )
    assert synced["written"] == 3 * 6
    read = await t.made("viewer", "GET", path, None)
    assert read["reason"] is None
    by_url = {a["url"]: a for a in read["addresses"]}
    phone = _reading(by_url[ORIGIN], "field", "phone")
    assert phone["as_of"] == yesterday.isoformat()
    assert phone["first_date"] == (yesterday - timedelta(days=27)).isoformat()
    assert phone["sync_run_id"] == synced["sync_run_id"]
    lcp = _values(phone)["field_lcp_p75_phone"]
    assert lcp["status"] == "ok"
    assert lcp["classification"] == "measured"
    assert lcp["unit"] == "milliseconds"
    assert lcp["data_realm"] == "demo"
    assert lcp["provisional"] is False
    assert lcp["period"] == [yesterday.isoformat(), yesterday.isoformat()]
    assert _values(phone)["field_cls_p75_phone"]["unit"] == "score"
    nodata = _values(_reading(by_url[f"{ORIGIN}/nodata"], "field", "desktop"))
    assert {v["status"] for v in nodata.values()} == {"unavailable"}
    assert nodata["field_lcp_p75_desktop"]["reason"] == (
        f"Chrome has too few visits to report this (as of {yesterday})."
    )
    assert {v["reason"] for v in _values(_reading(by_url[ORIGIN], "lab", "phone")).values()} == {
        "No lab run yet."
    }

    # A lab run: data managers only, on the site's pages; field numbers stay as they were.
    run = {"url": "/flights", "form_factor": "phone"}
    assert (await t.call("marketer", "POST", f"{path}/lab-runs", run)).status_code == 403
    off = await t.call("owner", "POST", f"{path}/lab-runs", {**run, "url": "https://x.example/"})
    assert problem(off) == (422, "invalid_page")
    fails = await t.call("owner", "POST", f"{path}/lab-runs", {**run, "url": "/lab-fails"})
    assert problem(fails) == (422, "platform_refused")
    ran = await t.call("owner", "POST", f"{path}/lab-runs", run)
    assert ran.status_code == 201, ran.text
    after = {a["url"]: a for a in ran.json()["addresses"]}
    lab = _reading(after[f"{ORIGIN}/flights"], "lab", "phone")
    assert lab["analysed_at"] is not None
    assert lab["first_date"] is None
    lab_values = _values(lab)
    assert set(lab_values) == {"lab_lcp_phone", "lab_cls_phone", "lab_tbt_phone"}
    assert {v["status"] for v in lab_values.values()} == {"ok"}
    assert all(v["provisional"] is False for v in lab_values.values())
    assert (
        _values(_reading(after[f"{ORIGIN}/flights"], "lab", "desktop"))["lab_lcp_desktop"]["reason"]
        == "No lab run yet."
    )
    field_before = _reading(by_url[f"{ORIGIN}/flights"], "field", "phone")
    field_after = _reading(after[f"{ORIGIN}/flights"], "field", "phone")
    assert field_after == field_before
    assert field_after["sync_run_id"] != lab["sync_run_id"]

    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = list(
            await session.scalars(
                select(MetricObservation)
                .where(MetricObservation.entity_id == f"{ORIGIN}/flights")
                .order_by(MetricObservation.metric_key)
            )
        )
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("integration.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert {o.metric_key for o in rows} == {
        *(k for k in FIELD_METRICS),
        "lab_lcp_phone",
        "lab_cls_phone",
        "lab_tbt_phone",
    }
    assert {o.data_realm for o in rows} == {"demo"}
    assert "integration.pages_tracked" in actions


@pytest.mark.integration
async def test_vitals_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    site = await wordpress_site(t)
    await t.made(
        "owner", "POST", f"/sites/{site['id']}/vitals", {"platform": "simulated_web_vitals"}
    )
    other = await team(client, test_db)
    for method, suffix, body in [
        ("GET", "", None),
        ("PUT", "/pages", {"urls": ["/flights"]}),
        ("POST", "/lab-runs", {"url": "/", "form_factor": "phone"}),
        ("POST", "", {"platform": "simulated_web_vitals"}),
    ]:
        r = await other.call("owner", method, f"/sites/{site['id']}/vitals{suffix}", body)
        assert r.status_code == 404, (method, suffix, r.text)
    # Without an account, there is nothing to track or run.
    own = await wordpress_site(other, "other-wp")
    none = await other.call(
        "owner",
        "POST",
        f"/sites/{own['id']}/vitals/lab-runs",
        {
            "url": "/",
            "form_factor": "phone",
        },
    )
    assert problem(none) == (409, "no_web_vitals_account")
