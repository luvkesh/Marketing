import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import service
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration

D1, D2 = date(2026, 11, 1), date(2026, 11, 2)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def brand(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return owner, org["id"], f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


async def source(client: AsyncClient, base: str, sub: str, **fields: Any) -> dict[str, Any]:
    body = {"kind": "manual", "name": "Meta export", "channel": "meta", **fields}
    r = await client.post(f"{base}/measurement/sources", json=body, headers=auth(sub))
    assert r.status_code == 201, r.text
    return dict(r.json())


def obs(metric: str, value: Any, day: date = D1, **fields: Any) -> dict[str, Any]:
    return {
        "metric_key": metric,
        "period_start": str(day),
        "period_end": str(day),
        "grain": "day",
        "value": value,
        **fields,
    }


def inr(metric: str, paise: int | str, day: date = D1, **fields: Any) -> dict[str, Any]:
    return obs(metric, paise, day, currency="INR", **fields)


async def upload(
    client: AsyncClient,
    base: str,
    sub: str,
    source_id: str,
    observations: list[dict[str, Any]],
    key: str | None = None,
) -> Any:
    days = [date.fromisoformat(o["period_start"]) for o in observations]
    body = {
        "idempotency_key": key or f"run-{new_sub()}",
        "window_start": str(min(days)),
        "window_end": str(max(days)),
        "observations": observations,
    }
    return await client.post(
        f"{base}/measurement/sources/{source_id}/sync-runs", json=body, headers=auth(sub)
    )


async def calc(client: AsyncClient, base: str, sub: str, **body: Any) -> dict[str, Any]:
    payload = {"period_start": str(D1), "period_end": str(D2), **body}
    r = await client.post(f"{base}/measurement/calculations", json=payload, headers=auth(sub))
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_upload_calculate_and_explain(
    client: AsyncClient, s3_store: S3ObjectStore, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    r = await upload(
        client,
        base,
        owner,
        src["id"],
        [
            inr("spend", 150_000),
            obs("clicks", 100),
            inr("spend", 50_000, D2),
            obs("clicks", 300, D2),
        ],
    )
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["records"] == 4
    assert run["status"] == "succeeded"

    value = await calc(client, base, owner, kpi="cpc")
    # Ratio of sums: (1500 + 500 INR) / 400 clicks = 5.00 INR, not the mean of daily CPCs.
    assert (value["status"], value["value"], value["currency"]) == ("ok", "5.00", "INR")
    assert value["classification"] == "calculated"
    assert value["data_realm"] == "live"
    assert value["provisional"] is False
    assert value["inputs"] == {"spend": "200000", "clicks": "400"}

    r = await client.get(
        f"{base}/measurement/calculations/{value['calculation_id']}/explain", headers=auth(owner)
    )
    assert r.status_code == 200, r.text
    explained = r.json()
    assert explained["formula"] == "spend / clicks"
    assert explained["calculation"]["kpi_version"] == 1
    # Day by day, and every day in the same order, whatever the random ids are.
    assert [(o["period_start"], o["metric_key"]) for o in explained["observations"]] == [
        (str(D1), "clicks"),
        (str(D1), "spend"),
        (str(D2), "clicks"),
        (str(D2), "spend"),
    ]
    assert [s["id"] for s in explained["sources"]] == [src["id"]]
    (stored_run,) = explained["runs"]
    # The raw payload is kept unchanged; its hash ties every number back to it.
    org_id, brand_id = base.split("/")[4::2]
    key = f"org/{org_id}/brand/{brand_id}/raw/{src['id']}/{run['id']}.json"
    raw = await s3_store.read(key, 1_000_000)
    assert hashlib.sha256(raw).hexdigest() == stored_run["raw_sha256"]
    assert b'"idempotency_key"' in raw


async def test_same_idempotency_key_replays_the_first_run(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    first = await upload(client, base, owner, src["id"], [obs("clicks", 10)], key="nov-01-a")
    again = await upload(client, base, owner, src["id"], [obs("clicks", 99)], key="nov-01-a")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["id"] == first.json()["id"]
    runs = await client.get(
        f"{base}/measurement/sources/{src['id']}/sync-runs", headers=auth(owner)
    )
    assert len(runs.json()) == 1
    rows = await client.get(
        f"{base}/measurement/sources/{src['id']}/sync-runs/{first.json()['id']}/observations",
        headers=auth(owner),
    )
    assert [o["value"] for o in rows.json()] == ["10"]


async def test_missing_is_never_zero(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    r = await upload(
        client,
        base,
        owner,
        src["id"],
        [inr("spend", 1000), obs("clicks", None, value_status="withheld")],
    )
    assert r.status_code == 201, r.text
    value = await calc(client, base, owner, kpi="cpc", period_end=str(D1))
    assert (value["status"], value["value"]) == ("unavailable", None)
    assert value["reason"] == "missing input: clicks (1 of 1 rows)"
    assert value["classification"] == "unavailable"

    nothing = await calc(client, base, owner, kpi="sessions")
    assert nothing["reason"] == "no data for this scope and period"
    # A number worked out from the brand's own orders and not read daily says where it is
    # (t5-2); sales are read daily from the orders, so none here is no data.
    orders = await calc(client, base, owner, kpi="cac")
    assert orders["status"] == "unavailable"
    assert orders["reason"] == service.NOT_STORED_FROM_ORDERS
    for key in ("first_party_attributed_revenue", "first_party_revenue"):
        sales = await calc(client, base, owner, kpi=key)
        assert (sales["status"], sales["reason"]) == (
            "unavailable",
            "no data for this scope and period",
        )


@pytest.mark.parametrize(
    ("observation", "error"),
    [
        (obs("not_a_metric", 1), "unknown metric"),
        (obs("spend", 100), "spend needs a currency"),
        (inr("spend", "100.5"), "money is whole minor units"),
        (obs("clicks", 5, currency="INR"), "clicks is not money"),
        (obs("clicks", "2.5"), "clicks is a whole count"),
        (obs("clicks", None), "a value is given exactly when status is present"),
        (obs("clicks", 3, value_status="missing"), "a value is given exactly"),
        ({**obs("clicks", 1), "period_end": str(D1 - timedelta(days=1))}, "period_end"),
    ],
)
async def test_invalid_observations_ingest_nothing(
    client: AsyncClient, brand: tuple[str, str, str], observation: dict[str, Any], error: str
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    r = await upload(client, base, owner, src["id"], [obs("clicks", 1), observation])
    assert r.status_code == 422, r.text
    problem = r.json()
    assert problem["code"] == "observations_invalid"
    assert problem["detail"][0]["index"] == 1
    assert error in problem["detail"][0]["error"]
    runs = await client.get(
        f"{base}/measurement/sources/{src['id']}/sync-runs", headers=auth(owner)
    )
    assert runs.json() == []


async def test_corrections_supersede_without_rewriting_history(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    other = await source(client, base, owner, name="Second export")
    first = (await upload(client, base, owner, src["id"], [obs("sessions", 100)])).json()
    rows = await client.get(
        f"{base}/measurement/sources/{src['id']}/sync-runs/{first['id']}/observations",
        headers=auth(owner),
    )
    original = rows.json()[0]["id"]

    wrong_source = await upload(
        client, base, owner, other["id"], [obs("sessions", 1, supersedes_id=original)]
    )
    assert wrong_source.status_code == 422
    wrong_metric = await upload(
        client, base, owner, src["id"], [obs("clicks", 1, supersedes_id=original)]
    )
    assert "keeps the metric and period" in wrong_metric.json()["detail"][0]["error"]

    fixed = await upload(
        client, base, owner, src["id"], [obs("sessions", 120, supersedes_id=original)]
    )
    assert fixed.status_code == 201, fixed.text
    value = await calc(client, base, owner, kpi="sessions")
    assert value["value"] == "120"
    twice = await upload(
        client, base, owner, src["id"], [obs("sessions", 130, supersedes_id=original)]
    )
    assert "corrects no current observation" in twice.json()["detail"][0]["error"]
    # The original row is still there, unchanged.
    rows = await client.get(
        f"{base}/measurement/sources/{src['id']}/sync-runs/{first['id']}/observations",
        headers=auth(owner),
    )
    assert rows.json()[0]["value"] == "100"


async def test_demo_data_never_reaches_live_numbers(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    """P2 exit criterion 6: simulated (demo) data never appears in live aggregates."""
    owner, org_id, base = brand
    live = await source(client, base, owner, channel="organic")
    demo = await source(client, base, owner, kind="simulated", name="Simulator", channel="organic")
    assert (live["data_realm"], demo["data_realm"]) == ("live", "demo")
    # Asking for a simulated source in the live realm is refused at the schema.
    refused = await client.post(
        f"{base}/measurement/sources",
        json={"kind": "manual", "name": "x", "data_realm": "demo"},
        headers=auth(owner),
    )
    assert refused.status_code == 422

    await upload(client, base, owner, live["id"], [obs("sessions", 1000)])
    demo_run = (await upload(client, base, owner, demo["id"], [obs("sessions", 5)])).json()

    live_value = await calc(client, base, owner, kpi="sessions")
    demo_value = await calc(client, base, owner, kpi="sessions", realm="demo")
    assert (live_value["value"], live_value["data_realm"]) == ("1000", "live")
    assert (demo_value["value"], demo_value["data_realm"]) == ("5", "demo")
    # Filtering by the demo source does not leak it into the live realm either.
    leak = await calc(client, base, owner, kpi="sessions", data_source_id=demo["id"])
    assert leak["status"] == "unavailable"

    # The database refuses an observation whose realm differs from its source's.
    ctx = OrgContext(
        org_id=UUID(org_id),
        actor_type="user",
        actor_id=await user_id_of(client, owner),
    )
    with pytest.raises(IntegrityError, match="fk_metric_observation_source_realm"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text(
                    "INSERT INTO metric_observation (id, organization_id, brand_id, "
                    "data_source_id, sync_run_id, metric_key, period_start, period_end, grain, "
                    "value, value_status, dimensions, data_realm) "
                    "SELECT gen_random_uuid(), organization_id, brand_id, data_source_id, "
                    "sync_run_id, metric_key, period_start, period_end, grain, value, "
                    "value_status, dimensions, 'live' FROM metric_observation "
                    "WHERE sync_run_id = :run"
                ),
                {"run": demo_run["id"]},
            )


async def test_two_sources_for_one_metric_are_not_double_counted(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    manual = await source(client, base, owner)
    platform = await source(client, base, owner, name="Ads Manager CSV")
    await upload(client, base, owner, manual["id"], [inr("spend", 1000), obs("clicks", 10)])
    await upload(client, base, owner, platform["id"], [inr("spend", 1200)])

    value = await calc(client, base, owner, kpi="cpc")
    assert value["status"] == "unavailable"
    assert "spend is reported twice" in value["reason"]
    assert "choose one data source" in value["reason"]
    chosen = await calc(client, base, owner, kpi="cpc", data_source_id=manual["id"])
    assert (chosen["value"], chosen["currency"]) == ("1.00", "INR")


async def test_inputs_from_different_sources_combine(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    ads = await source(client, base, owner, name="Ads")
    analytics = await source(client, base, owner, name="Analytics")
    await upload(client, base, owner, ads["id"], [inr("spend", 10_000)])
    await upload(client, base, owner, analytics["id"], [inr("attributed_revenue", 45_000)])
    context = {"attribution_model": "last_click", "attribution_window": "7d_click"}
    value = await calc(client, base, owner, kpi="roas", context=context)
    assert (value["status"], value["value"]) == ("ok", "4.50")
    no_context = await calc(client, base, owner, kpi="roas")
    assert no_context["reason"].startswith("required context missing")


async def test_mixed_currencies_are_unavailable(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    await upload(client, base, owner, src["id"], [inr("spend", 1000), obs("clicks", 10)])
    await upload(
        client,
        base,
        owner,
        src["id"],
        [obs("spend", 1000, D2, currency="USD"), obs("clicks", 10, D2)],
    )
    value = await calc(client, base, owner, kpi="cpc")
    assert value["status"] == "unavailable"
    assert "mixed currencies (INR, USD)" in value["reason"]


async def test_recent_periods_are_provisional(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner, settlement_days=3)
    yesterday = date.today() - timedelta(days=1)
    await upload(client, base, owner, src["id"], [obs("sessions", 10, yesterday)])
    value = await calc(
        client, base, owner, kpi="sessions", period_start=str(yesterday), period_end=str(yesterday)
    )
    assert value["provisional"] is True
    assert any(n.startswith("provisional") for n in value["notes"])


async def test_provisional_without_a_day_uses_the_utc_day_not_the_host_s(
    client: AsyncClient, brand: tuple[str, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """t4 suspected: with no day from the caller, the settlement window was compared with
    ``date.today()``, the host's own date. It is the UTC day now, whatever the host's zone."""
    owner, _, base = brand
    src = await source(client, base, owner, settlement_days=3)
    await upload(client, base, owner, src["id"], [obs("sessions", 10, D1)])

    class _At(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "_At":
            # 1 Nov 2026 in UTC: D1's numbers can still be revised until 4 Nov.
            return cls(2026, 11, 1, 12, 0, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(service, "datetime", _At)
    value = await calc(
        client, base, owner, kpi="sessions", period_start=str(D1), period_end=str(D1)
    )
    assert value["provisional"] is True


async def test_unknown_kpi_and_bad_period(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    r = await client.post(
        f"{base}/measurement/calculations",
        json={"kpi": "vibes", "period_start": str(D1), "period_end": str(D1)},
        headers=auth(owner),
    )
    assert r.json()["code"] == "unknown_kpi"
    r = await client.post(
        f"{base}/measurement/calculations",
        json={"kpi": "sessions", "period_start": str(D2), "period_end": str(D1)},
        headers=auth(owner),
    )
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("role", "can_manage"),
    [
        ("admin", True),
        ("analyst", True),
        ("marketer", False),
        ("approver", False),
        ("viewer", False),
    ],
)
async def test_who_manages_measurement_data(
    client: AsyncClient,
    test_db: DbHandles,
    brand: tuple[str, str, str],
    role: str,
    can_manage: bool,
) -> None:
    owner, org_id, base = brand
    src = await source(client, base, owner)
    member, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), role)
    created = await client.post(
        f"{base}/measurement/sources",
        json={"kind": "manual", "name": "Mine"},
        headers=auth(member),
    )
    uploaded = await upload(client, base, member, src["id"], [obs("sessions", 1)])
    assert (created.status_code, uploaded.status_code) == ((201, 201) if can_manage else (403, 403))
    # Everyone with analytics access can read sources and calculate.
    listed = await client.get(f"{base}/measurement/sources", headers=auth(member))
    assert listed.status_code == 200
    assert (await calc(client, base, member, kpi="sessions"))["kpi"] == "sessions"


async def test_other_tenants_and_brands_cannot_reach_sources(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    owner, org_id, base = brand
    src = await source(client, base, owner)
    run = (await upload(client, base, owner, src["id"], [obs("sessions", 7)])).json()
    value = await calc(client, base, owner, kpi="sessions")

    stranger = new_sub()
    other_org = await new_org(client, stranger)
    other_base = (
        f"/api/v1/orgs/{other_org['id']}/brands/"
        f"{await first_brand(client, stranger, other_org['id'])}"
    )
    h = auth(stranger)
    # Another organization's path is refused outright...
    assert (await client.get(f"{base}/measurement/sources", headers=h)).status_code in (403, 404)
    # ...and ids from it resolve to nothing under the stranger's own brand.
    paths = [
        f"/measurement/sources/{src['id']}/sync-runs",
        f"/measurement/calculations/{value['calculation_id']}/explain",
    ]
    for path in paths:
        assert (await client.get(f"{other_base}{path}", headers=h)).status_code == 404
    stolen = await upload(client, other_base, stranger, src["id"], [obs("sessions", 1)])
    assert stolen.status_code == 404
    own = await calc(client, other_base, stranger, kpi="sessions")
    assert own["status"] == "unavailable"
    leaked = await client.get(
        f"{other_base}/measurement/sources/{src['id']}/sync-runs/{run['id']}/observations",
        headers=h,
    )
    assert leaked.status_code == 404

    # A member limited to another brand cannot see this brand's measurement data.
    second = await client.post(
        f"/api/v1/orgs/{org_id}/brands", json={"name": "Second"}, headers=auth(owner)
    )
    scoped, _ = await add_member(
        test_db,
        UUID(org_id),
        await user_id_of(client, owner),
        "analyst",
        [UUID(second.json()["id"])],
    )
    assert (
        await client.get(f"{base}/measurement/sources", headers=auth(scoped))
    ).status_code == 404


@pytest.mark.parametrize("table", ["metric_observation", "metric_calculation"])
async def test_observations_and_calculations_are_append_only(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str], table: str
) -> None:
    owner, org_id, base = brand
    src = await source(client, base, owner)
    await upload(client, base, owner, src["id"], [obs("sessions", 7)])
    await calc(client, base, owner, kpi="sessions")
    ctx = OrgContext(
        org_id=UUID(org_id), actor_type="user", actor_id=await user_id_of(client, owner)
    )
    for statement in (f"UPDATE {table} SET data_realm = 'test'", f"DELETE FROM {table}"):  # noqa: S608
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement))


# --- trends --------------------------------------------------------------------------------


async def trend(client: AsyncClient, base: str, sub: str, **params: Any) -> Any:
    query = {"period_start": str(D1), "period_end": "2026-11-10", **params}
    return await client.get(f"{base}/measurement/series", params=query, headers=auth(sub))


async def stored_calculations(client: AsyncClient, test_db: DbHandles, sub: str, org: str) -> int:
    ctx = OrgContext(org_id=UUID(org), actor_type="user", actor_id=await user_id_of(client, sub))
    async with tenant_session(ctx, test_db.app_maker) as session:
        return int(
            (await session.execute(text("SELECT count(*) FROM metric_calculation"))).one()[0]
        )


async def test_a_trend_has_one_point_per_calendar_bucket(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    owner, org_id, base = brand
    src = await source(client, base, owner)
    days = [D1 + timedelta(days=i) for i in range(10)]  # Sunday 1 to Tuesday 10 November
    gap = date(2026, 11, 5)
    rows = [
        o
        for i, day in enumerate(days)
        if day != gap
        for o in (obs("impressions", 1000, day), obs("clicks", 10 + i, day))
    ]
    assert (await upload(client, base, owner, src["id"], rows)).status_code == 201

    r = await trend(client, base, owner, kpi="ctr")
    assert r.status_code == 200, r.text
    daily = r.json()
    assert (daily["kpi"], daily["version"], daily["unit"]) == ("ctr", 1, "percent")
    assert (daily["granularity"], daily["realm"]) == ("day", "live")
    points = daily["points"]
    assert [p["period_start"] for p in points] == [str(d) for d in days]
    assert points[0]["value"]["value"] == "1.00"
    missing = points[4]["value"]
    # A day without data is unavailable with its reason, never zero.
    assert (missing["status"], missing["value"]) == ("unavailable", None)
    assert missing["reason"] == "no data for this scope and period"
    assert daily["source_ids"] == [src["id"]]
    assert daily["notes"] == []

    # Weeks run Monday to Sunday and are whole; each is a ratio of sums over its days.
    weekly = (await trend(client, base, owner, kpi="ctr", granularity="week")).json()
    assert (weekly["period_start"], weekly["period_end"]) == ("2026-10-26", "2026-11-15")
    assert [(p["period_start"], p["period_end"]) for p in weekly["points"]] == [
        ("2026-10-26", "2026-11-01"),
        ("2026-11-02", "2026-11-08"),
        ("2026-11-09", "2026-11-15"),
    ]
    second = weekly["points"][1]["value"]
    assert second["inputs"] == {"clicks": "84", "impressions": "6000"}
    assert (second["value"], second["classification"]) == ("1.40", "calculated")
    assert weekly["points"][2]["value"]["value"] == "1.85"
    # The data covers 1 of 7 days in the first week and 6 in the second (5 November is
    # missing), so a chart can show partial weeks as partial rather than as a drop.
    coverage = [(p["days"], p["days_with_data"]) for p in weekly["points"]]
    assert coverage == [(7, 1), (7, 6), (7, 2)]

    monthly = (await trend(client, base, owner, kpi="ctr", granularity="month")).json()
    (november,) = monthly["points"]
    assert (november["period_start"], november["period_end"]) == ("2026-11-01", "2026-11-30")
    assert november["value"]["inputs"] == {"clicks": "131", "impressions": "9000"}
    assert november["value"]["value"] == "1.46"

    # Reading a trend stores nothing; a point is stored only when someone calculates it.
    assert await stored_calculations(client, test_db, owner, org_id) == 0
    value = await calc(
        client, base, owner, kpi="ctr", period_start="2026-11-02", period_end="2026-11-08"
    )
    assert value["value"] == second["value"]
    assert await stored_calculations(client, test_db, owner, org_id) == 1


async def test_a_trend_never_splits_totals_or_mixes_realms(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    src = await source(client, base, owner)
    week_total = obs("sessions", 700, date(2026, 11, 2), period_end="2026-11-08", grain="week")
    await upload(client, base, owner, src["id"], [obs("sessions", 5, D1), week_total])
    demo = await source(client, base, owner, kind="simulated", name="Demo")
    await upload(client, base, owner, demo["id"], [obs("sessions", 999, D2)])

    daily = (await trend(client, base, owner, kpi="sessions")).json()
    # The weekly total is not spread over its days.
    assert daily["notes"] == [
        "1 observation covers more than one day and is left out; "
        "choose a coarser granularity to include them"
    ]
    assert daily["points"][0]["value"]["value"] == "5"
    # Demo numbers never reach the live trend.
    assert daily["points"][1]["value"]["status"] == "unavailable"
    weekly = (await trend(client, base, owner, kpi="sessions", granularity="week")).json()
    assert [p["value"]["value"] for p in weekly["points"]] == ["5", "700", None]
    assert [p["days_with_data"] for p in weekly["points"]] == [1, 7, 0]
    assert weekly["notes"] == []

    shown = (await trend(client, base, owner, kpi="sessions", realm="demo")).json()
    assert shown["points"][1]["value"]["value"] == "999"
    assert shown["points"][1]["value"]["data_realm"] == "demo"
    assert shown["source_ids"] == [demo["id"]]


async def test_trend_requests_are_checked(client: AsyncClient, brand: tuple[str, str, str]) -> None:
    owner, _, base = brand
    r = await trend(client, base, owner, kpi="sessions", period_end="2027-11-10")
    assert (r.status_code, r.json()["code"]) == (422, "too_many_points")
    r = await trend(client, base, owner, kpi="vibes")
    assert (r.status_code, r.json()["code"]) == (422, "unknown_kpi")
    r = await trend(client, base, owner, kpi="sessions", period_end="2026-10-01")
    assert r.status_code == 422
    r = await trend(client, base, owner, kpi="sessions", granularity="hour")
    assert r.status_code == 422
    r = await trend(client, base, owner, kpi="roas", context=["attribution_model"])
    assert r.status_code == 422
    # ROAS needs its attribution context, given as key:value items.
    src = await source(client, base, owner)
    await upload(
        client, base, owner, src["id"], [inr("attributed_revenue", 90_000), inr("spend", 30_000)]
    )
    r = await trend(client, base, owner, kpi="roas")
    assert r.json()["points"][0]["value"]["reason"] == (
        "required context missing: attribution_model, attribution_window"
    )
    r = await trend(
        client,
        base,
        owner,
        kpi="roas",
        context=["attribution_model:last_click", "attribution_window:7d_click"],
    )
    first = r.json()["points"][0]["value"]
    assert (first["value"], first["currency"]) == ("3.00", None)
    assert first["context"] == {"attribution_model": "last_click", "attribution_window": "7d_click"}


async def test_only_this_brands_readers_see_its_trend(
    client: AsyncClient, test_db: DbHandles, brand: tuple[str, str, str]
) -> None:
    owner, org_id, base = brand
    src = await source(client, base, owner)
    await upload(client, base, owner, src["id"], [obs("sessions", 7)])
    viewer, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "viewer")
    seen = (await trend(client, base, viewer, kpi="sessions")).json()
    assert seen["points"][0]["value"]["value"] == "7"

    stranger = new_sub()
    other_org = await new_org(client, stranger)
    assert (await trend(client, base, stranger, kpi="sessions")).status_code in (403, 404)
    other_base = (
        f"/api/v1/orgs/{other_org['id']}/brands/"
        f"{await first_brand(client, stranger, other_org['id'])}"
    )
    own = (
        await trend(client, other_base, stranger, kpi="sessions", data_source_id=src["id"])
    ).json()
    assert own["points"][0]["value"]["status"] == "unavailable"
    assert own["source_ids"] == []
