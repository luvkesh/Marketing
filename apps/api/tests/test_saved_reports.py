"""Saved reports (backlog 9.3.1): definitions, runs through measurement, CSV export."""

import csv
import io
from collections.abc import AsyncIterator
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.core.storage import S3ObjectStore
from mos.reports.models import SavedReport
from mos.reports.service import CSV_COLUMNS, _text, resolve_range
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_measurement import D1, D2, inr, obs, source, upload

CLASSIFICATIONS = {"measured", "calculated", "estimated", "forecast", "proxy", "unavailable"}
D3 = date(2026, 11, 3)


def test_rolling_range_ends_yesterday() -> None:
    report = SavedReport(range_kind="rolling", rolling_days=28)
    assert resolve_range(report, date(2026, 12, 17)) == (date(2026, 11, 19), date(2026, 12, 16))
    fixed = SavedReport(range_kind="fixed", period_start=D1, period_end=D2)
    assert resolve_range(fixed, date(2030, 1, 1)) == (D1, D2)


def test_csv_text_cells_never_run_as_formulas() -> None:
    assert _text("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert _text("-meta") == "'-meta"
    assert _text("Cost per click") == "Cost per click"
    assert _text(None) == ""


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    created = await new_org(client, owner)
    brand_id = await first_brand(client, owner, created["id"])
    return owner, created["id"], brand_id


def body(brand_id: str | None, **fields: Any) -> dict[str, Any]:
    return {
        "name": "Weekly efficiency",
        "brand_id": brand_id,
        "kpis": [{"key": "cpc", "version": 1}, {"key": "impressions", "version": 1}],
        "granularity": "day",
        "range_kind": "fixed",
        "period_start": str(D1),
        "period_end": str(D3),
        **fields,
    }


async def create(client: AsyncClient, sub: str, org_id: str, payload: dict[str, Any]) -> Any:
    return await client.post(f"/api/v1/orgs/{org_id}/reports", json=payload, headers=auth(sub))


async def seed(client: AsyncClient, sub: str, org_id: str, brand_id: str) -> None:
    """Live: meta on D1 and D2 (D2 without clicks), google on D1. Demo: big meta numbers."""
    base = f"/api/v1/orgs/{org_id}/brands/{brand_id}"
    meta = await source(client, base, sub)
    google = await source(client, base, sub, name="Google export", channel="google")
    demo = await source(client, base, sub, kind="simulated", name="Simulator")
    rows = [
        inr("spend", 150_000),
        obs("clicks", 100),
        obs("impressions", 1_000),
        inr("spend", 50_000, D2),
        obs("clicks", None, D2, value_status="missing"),
        obs("impressions", 400, D2),
    ]
    assert (await upload(client, base, sub, meta["id"], rows)).status_code == 201
    google_rows = [inr("spend", 30_000), obs("clicks", 60), obs("impressions", 600)]
    assert (await upload(client, base, sub, google["id"], google_rows)).status_code == 201
    demo_rows = [inr("spend", 9_900_000), obs("clicks", 99), obs("impressions", 99_999)]
    assert (await upload(client, base, sub, demo["id"], demo_rows)).status_code == 201


def every_value(run: dict[str, Any]) -> list[dict[str, Any]]:
    return [p["value"] for r in run["results"] for p in r["points"]]


def assert_classified(values: list[dict[str, Any]]) -> None:
    """A report never shows a number without its classification."""
    assert values
    for v in values:
        assert v["classification"] in CLASSIFICATIONS
        if v["value"] is not None:
            assert v["status"] == "ok"
            assert v["classification"] != "unavailable"
        else:
            assert (v["status"], v["classification"]) == ("unavailable", "unavailable")
            assert v["reason"]


@pytest.mark.integration
async def test_crud_validation_and_audit(
    client: AsyncClient, test_db: DbHandles, org: tuple[str, str, str]
) -> None:
    owner, org_id, brand_id = org
    url = f"/api/v1/orgs/{org_id}/reports"
    r = await create(client, owner, org_id, body(brand_id))
    assert r.status_code == 201, r.text
    report = r.json()
    assert report["kpis"] == [{"key": "cpc", "version": 1}, {"key": "impressions", "version": 1}]
    assert (report["channels"], report["data_realm"]) == ([], "live")

    for payload, code in (
        (body(brand_id, kpis=[{"key": "cpc", "version": 99}]), "unknown_kpi"),
        (body(brand_id, kpis=[{"key": "nope", "version": 1}]), "unknown_kpi"),
        (body(brand_id, kpis=[{"key": "cpc", "version": 1}] * 2), "duplicate_kpi"),
        (body(brand_id, kpis=[{"key": "roas", "version": 1}]), "context_required"),
        (
            body(brand_id, period_start="2026-01-01", period_end="2026-12-31"),
            "too_many_points",
        ),
    ):
        r = await create(client, owner, org_id, payload)
        assert (r.status_code, r.json()["code"]) == (422, code), r.text
    rolling = body(None, range_kind="rolling", rolling_days=28, period_start=None, period_end=None)
    assert (await create(client, owner, org_id, rolling)).status_code == 201
    mixed = body(brand_id, rolling_days=7)
    assert (await create(client, owner, org_id, mixed)).status_code == 422

    changed = body(brand_id, name="Renamed", channels=["meta"], granularity="total")
    r = await client.put(f"{url}/{report['id']}", json=changed, headers=auth(owner))
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["channels"]) == ("Renamed", ["meta"])
    listed = (await client.get(url, headers=auth(owner))).json()
    assert [x["name"] for x in listed] == ["Renamed", "Weekly efficiency"]

    r = await client.delete(f"{url}/{report['id']}", headers=auth(owner))
    assert r.status_code == 204
    assert (await client.get(f"{url}/{report['id']}", headers=auth(owner))).status_code == 404

    async with test_db.owner_engine.connect() as conn:
        actions = (
            await conn.execute(
                text(
                    "SELECT action FROM audit_event WHERE organization_id = :o "
                    "AND entity_type = 'saved_report' ORDER BY seq"
                ),
                {"o": org_id},
            )
        ).scalars()
        assert list(actions) == [
            "report.created",
            "report.created",
            "report.updated",
            "report.deleted",
        ]


@pytest.mark.integration
async def test_run_every_number_has_its_classification_and_missing_is_unavailable(
    client: AsyncClient, org: tuple[str, str, str]
) -> None:
    owner, org_id, brand_id = org
    await seed(client, owner, org_id, brand_id)
    report = (
        await create(client, owner, org_id, body(brand_id, channels=["meta", "google"]))
    ).json()
    r = await client.post(
        f"/api/v1/orgs/{org_id}/reports/{report['id']}/run", json={}, headers=auth(owner)
    )
    assert r.status_code == 200, r.text
    run = r.json()
    assert (run["period_start"], run["period_end"], run["data_realm"]) == (
        str(D1),
        str(D3),
        "live",
    )
    assert_classified(every_value(run))
    by = {(x["kpi"], x["channel"]): x for x in run["results"]}
    assert set(by) == {
        ("cpc", "meta"),
        ("cpc", "google"),
        ("impressions", "meta"),
        ("impressions", "google"),
    }
    meta_cpc = [p["value"] for p in by[("cpc", "meta")]["points"]]
    assert (meta_cpc[0]["value"], meta_cpc[0]["currency"]) == ("15.00", "INR")
    assert meta_cpc[0]["classification"] == "calculated"
    # Clicks were missing on D2 and nothing came on D3: unavailable, never zero.
    assert [v["status"] for v in meta_cpc] == ["ok", "unavailable", "unavailable"]
    assert [p["value"]["value"] for p in by[("impressions", "meta")]["points"]] == [
        "1000",
        "400",
        None,
    ]
    assert by[("impressions", "meta")]["points"][0]["value"]["classification"] == "measured"
    assert len(by[("cpc", "meta")]["source_ids"]) == 1

    # One value over the range, all channels together.
    total = body(brand_id, granularity="total", kpis=[{"key": "impressions", "version": 1}])
    report = (await create(client, owner, org_id, total)).json()
    run = (
        await client.post(
            f"/api/v1/orgs/{org_id}/reports/{report['id']}/run", json={}, headers=auth(owner)
        )
    ).json()
    ((result,),) = [run["results"]]
    assert result["channel"] is None
    (point,) = result["points"]
    assert (point["value"]["value"], point["days"], point["days_with_data"]) == ("2000", 3, 2)


@pytest.mark.integration
async def test_demo_never_mixes_into_live(client: AsyncClient, org: tuple[str, str, str]) -> None:
    owner, org_id, brand_id = org
    await seed(client, owner, org_id, brand_id)
    kpis = [{"key": "impressions", "version": 1}]
    values = {}
    for realm in ("live", "demo"):
        payload = body(brand_id, kpis=kpis, granularity="total", data_realm=realm)
        report = (await create(client, owner, org_id, payload)).json()
        run = (
            await client.post(
                f"/api/v1/orgs/{org_id}/reports/{report['id']}/run", json={}, headers=auth(owner)
            )
        ).json()
        (value,) = every_value(run)
        assert value["data_realm"] == realm
        values[realm] = value["value"]
        csv_text = (
            await client.get(
                f"/api/v1/orgs/{org_id}/reports/{report['id']}/export.csv", headers=auth(owner)
            )
        ).text
        assert {row["data_realm"] for row in csv.DictReader(io.StringIO(csv_text))} == {realm}
    # Live is meta and google only (1000 + 400 + 600); the demo 99,999 is not in it.
    assert values == {"live": "2000", "demo": "99999"}


@pytest.mark.integration
async def test_csv_shape(client: AsyncClient, org: tuple[str, str, str]) -> None:
    owner, org_id, brand_id = org
    await seed(client, owner, org_id, brand_id)
    report = (await create(client, owner, org_id, body(brand_id, channels=["meta"]))).json()
    r = await client.get(
        f"/api/v1/orgs/{org_id}/reports/{report['id']}/export.csv", headers=auth(owner)
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert (
        'filename="weekly-efficiency-2026-11-01-2026-11-03.csv"'
        in (r.headers["content-disposition"])
    )
    reader = csv.reader(io.StringIO(r.text))
    header = next(reader)
    assert tuple(header) == CSV_COLUMNS
    rows = [dict(zip(header, row, strict=True)) for row in reader]
    # Two KPIs, one channel, three days.
    assert len(rows) == 6
    for row in rows:
        assert row["classification"] in CLASSIFICATIONS
        if row["value"]:
            assert row["status"] == "ok"
            assert row["classification"] != "unavailable"
        else:
            assert row["status"] == "unavailable"
            assert row["reason"]
    first = rows[0]
    assert (first["kpi"], first["channel"], first["value"], first["currency"]) == (
        "cpc",
        "meta",
        "15.00",
        "INR",
    )
    assert (first["days"], first["days_with_data"], first["provisional"]) == ("1", "1", "false")
    assert UUID(first["source_ids"])


@pytest.mark.integration
async def test_brand_less_report_runs_for_a_named_brand(
    client: AsyncClient, org: tuple[str, str, str]
) -> None:
    owner, org_id, brand_id = org
    await seed(client, owner, org_id, brand_id)
    report = (await create(client, owner, org_id, body(None, granularity="total"))).json()
    url = f"/api/v1/orgs/{org_id}/reports/{report['id']}"
    r = await client.post(f"{url}/run", json={}, headers=auth(owner))
    assert (r.status_code, r.json()["code"]) == (422, "brand_required")
    r = await client.post(f"{url}/run", json={"brand_id": brand_id}, headers=auth(owner))
    assert r.status_code == 200, r.text
    assert r.json()["brand_id"] == brand_id
    r = await client.get(f"{url}/export.csv", params={"brand_id": brand_id}, headers=auth(owner))
    assert r.status_code == 200
    unknown = "00000000-0000-7000-8000-000000000000"
    r = await client.post(f"{url}/run", json={"brand_id": unknown}, headers=auth(owner))
    assert r.status_code == 404


@pytest.mark.integration
async def test_permissions_and_isolation(
    client: AsyncClient, test_db: DbHandles, org: tuple[str, str, str]
) -> None:
    owner, org_id, brand_id = org
    owner_id = await user_id_of(client, owner)
    report = (await create(client, owner, org_id, body(brand_id))).json()
    url = f"/api/v1/orgs/{org_id}/reports"

    viewer, _ = await add_member(test_db, UUID(org_id), owner_id, "viewer")
    analyst, _ = await add_member(test_db, UUID(org_id), owner_id, "analyst")
    marketer, _ = await add_member(test_db, UUID(org_id), owner_id, "marketer")
    assert (await client.get(f"{url}/{report['id']}", headers=auth(viewer))).status_code == 200
    run = await client.post(f"{url}/{report['id']}/run", json={}, headers=auth(viewer))
    assert run.status_code == 200
    assert (await create(client, viewer, org_id, body(brand_id))).status_code == 403
    r = await client.delete(f"{url}/{report['id']}", headers=auth(viewer))
    assert r.status_code == 403
    for writer in (analyst, marketer):
        assert (await create(client, writer, org_id, body(brand_id))).status_code == 201

    # A member limited to another brand does not see this brand's report.
    other_brand = await client.post(
        f"/api/v1/orgs/{org_id}/brands", json={"name": "Second"}, headers=auth(owner)
    )
    assert other_brand.status_code == 201, other_brand.text
    limited, _ = await add_member(
        test_db, UUID(org_id), owner_id, "analyst", [UUID(other_brand.json()["id"])]
    )
    assert (await client.get(f"{url}/{report['id']}", headers=auth(limited))).status_code == 404
    assert (await client.get(url, headers=auth(limited))).json() == []
    assert (await create(client, limited, org_id, body(brand_id))).status_code == 404

    # Another organization's owner: not through its own organization, not through ours.
    stranger = new_sub()
    theirs = await new_org(client, stranger)
    their_brand = await first_brand(client, stranger, theirs["id"])
    their_url = f"/api/v1/orgs/{theirs['id']}/reports"
    for method, path in (
        ("GET", f"{their_url}/{report['id']}"),
        ("DELETE", f"{their_url}/{report['id']}"),
        ("GET", f"{their_url}/{report['id']}/export.csv"),
    ):
        r = await client.request(method, path, headers=auth(stranger))
        assert r.status_code == 404, (method, path)
    r = await client.post(f"{their_url}/{report['id']}/run", json={}, headers=auth(stranger))
    assert r.status_code == 404
    r = await client.put(
        f"{their_url}/{report['id']}", json=body(their_brand), headers=auth(stranger)
    )
    assert r.status_code == 404
    assert (await client.get(their_url, headers=auth(stranger))).json() == []
    assert (await client.get(url, headers=auth(stranger))).status_code in (403, 404)
    # Our brand id in their organization is not a brand there.
    assert (await create(client, stranger, theirs["id"], body(brand_id))).status_code == 404
    # Their brand-less report cannot be run for our brand.
    mine = (await create(client, stranger, theirs["id"], body(None))).json()
    r = await client.post(
        f"{their_url}/{mine['id']}/run", json={"brand_id": brand_id}, headers=auth(stranger)
    )
    assert r.status_code == 404
