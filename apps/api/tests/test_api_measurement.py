import hashlib
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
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
    assert len(explained["observations"]) == 4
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
