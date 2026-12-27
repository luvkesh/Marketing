"""Results reads sales from the brand's own orders (owner 2026-12-27: "Yes"): the orders job
writes daily readings (``mos.measurement.orders``) that Results' calculations use, the same
figures Sales and Money work out. Net of refunds, per attribution model and channel, a raw
file per recording, nothing written twice, a withdrawn day is no reading (not zero), and
another organization's orders are never read."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import orders as order_readings
from mos.measurement import service as measurement
from mos.measurement.models import DataSource, MetricObservation, SyncRun
from mos.orchestration.activities import OrderReadingActivities
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_commerce_ingest import Shop, order, shop

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def day(back: int) -> date:
    return datetime.now(UTC).date() - timedelta(days=back)


def at(back: int, hour: int = 6) -> str:
    # 06:30 UTC is the same date in the brand's zone (India) and in UTC.
    return f"{day(back).isoformat()}T{hour:02d}:30:00Z"


async def calc(s: Shop, kpi: str, first: date, last: date, **extra: Any) -> dict[str, Any]:
    body = {"kpi": kpi, "period_start": str(first), "period_end": str(last), **extra}
    r = await s.client.post(f"{s.base}/measurement/calculations", json=body, headers=auth(s.owner))
    assert r.status_code == 201, r.text
    return dict(r.json())


def credited(model: str) -> dict[str, Any]:
    return {
        "context": {"attribution_model": model, "attribution_window": "30 days before each order"}
    }


async def round_of(test_db: DbHandles, store: S3ObjectStore, s: Shop) -> int:
    done = await OrderReadingActivities(test_db.app_maker, store).round(UUID(s.org))
    return done.written


async def test_results_reads_sales_and_credited_sales_from_the_orders(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    refund = {"external_id": "R-1", "amount_minor": 10_000, "refunded_at": at(2, 9)}
    body = {
        "orders": [
            order(
                "O-1",
                ordered_at=at(3),
                value_minor=60_000,
                refunds=[refund],
                touchpoints=[
                    {"occurred_at": at(5), "gclid": "g-1"},
                    {"occurred_at": at(3, 5), "fbclid": "f-1"},
                ],
            ),
            order(
                "O-2",
                ordered_at=at(2),
                value_minor=40_000,
                touchpoints=[{"occurred_at": at(2, 5), "fbclid": "f-2"}],
            ),
            # No visit we can trace: in sales, credited to no channel.
            order("O-3", ordered_at=at(2), value_minor=5_000),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 3

    # Before the job has run Results has no reading: no data, never zero.
    before = await calc(s, "first_party_revenue", day(3), day(2))
    assert (before["status"], before["value"]) == ("unavailable", None)

    assert await round_of(test_db, s3_store, s) > 0
    sales = await calc(s, "first_party_revenue", day(3), day(2))
    # (600 - 100 refunded) + 400 + 50, as Sales counts it.
    assert (sales["status"], sales["value"], sales["currency"]) == ("ok", "950.00", "INR")
    one = await calc(s, "first_party_revenue", day(3), day(3))
    assert one["value"] == "500.00"
    money = await s.get(f"/commercial?days=7&last_day={day(1)}")
    [line] = money["revenue"]
    assert line["value"]["value"] == sales["value"]

    last = await calc(s, "first_party_attributed_revenue", day(3), day(2), **credited("last_touch"))
    assert (last["status"], last["value"]) == ("ok", "900.00")
    meta = await calc(
        s,
        "first_party_attributed_revenue",
        day(3),
        day(2),
        channel="meta_ads",
        **credited("first_touch"),
    )
    assert meta["value"] == "400.00"
    google = await calc(
        s,
        "first_party_attributed_revenue",
        day(3),
        day(2),
        channel="google_ads",
        **credited("first_touch"),
    )
    assert google["value"] == "500.00"
    # Shared equally is worked out over the whole period on Sales and Money only.
    linear = await calc(s, "first_party_attributed_revenue", day(3), day(2), **credited("linear"))
    assert (linear["status"], linear["reason"]) == ("unavailable", measurement.SHARED_ON_MONEY)
    # Without a model it is not given at all.
    bare = await calc(s, "first_party_attributed_revenue", day(3), day(2))
    assert bare["reason"].startswith("required context missing")

    # Every reading has its source and a raw file of what it wrote.
    ctx = OrgContext(UUID(s.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        src = await session.scalar(select(DataSource).where(DataSource.kind == order_readings.KIND))
        assert src is not None
        assert (src.data_realm, src.settlement_days) == ("live", 30)
        [run] = (
            await session.scalars(select(SyncRun).where(SyncRun.data_source_id == src.id))
        ).all()
        assert run.raw_storage_key is not None
        raw = json.loads(await s3_store.read(run.raw_storage_key, 1_000_000))
        assert raw["method"] == "order_readings@1"
        assert raw["days"][day(3).isoformat()]["sales"] == [
            {"currency": "INR", "net_minor": 50_000, "orders": 1}
        ]

    # Run again with nothing new: nothing written, no new run.
    assert await round_of(test_db, s3_store, s) == 0

    # A later refund changes its order's day: the day's reading is superseded, not added to.
    refund2 = {"external_id": "R-2", "amount_minor": 40_000, "refunded_at": at(1)}
    r = await s.send(
        key,
        "orders",
        {
            "orders": [
                order(
                    "O-2",
                    ordered_at=at(2),
                    value_minor=40_000,
                    touchpoints=[{"occurred_at": at(2, 5), "fbclid": "f-2"}],
                    refunds=[refund2],
                )
            ]
        },
    )
    assert r.status_code in (200, 201), r.text
    assert await round_of(test_db, s3_store, s) > 0
    again = await calc(s, "first_party_revenue", day(3), day(2))
    assert again["value"] == "550.00"
    async with tenant_session(ctx, test_db.app_maker) as session:
        chain = (
            await session.scalars(
                select(MetricObservation).where(
                    MetricObservation.metric_key == "first_party_revenue",
                    MetricObservation.period_start == day(2),
                )
            )
        ).all()
        assert sorted(o.value for o in chain if o.value is not None) == [5_000, 45_000]
        assert sum(1 for o in chain if o.supersedes_id is not None) == 1


async def test_a_day_whose_orders_are_gone_is_no_reading_not_zero(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    s = await shop(client, test_db)
    ctx = OrgContext(UUID(s.org), "system", None)
    brand = UUID(s.brand)
    sold = {day(4): order_readings.Day([order_readings.Sale("INR", 70_000, 1)], [])}
    async with tenant_session(ctx, test_db.app_maker) as session:
        first = await order_readings.record(
            session, ctx, s3_store, brand, "live", day(10), day(0), sold
        )
        assert first.written == 1
    assert (await calc(s, "first_party_revenue", day(4), day(4)))["value"] == "700.00"
    async with tenant_session(ctx, test_db.app_maker) as session:
        gone = await order_readings.record(
            session, ctx, s3_store, brand, "live", day(10), day(0), {}
        )
        assert gone.written == 1
        again = await order_readings.record(
            session, ctx, s3_store, brand, "live", day(10), day(0), {}
        )
        assert again.written == 0
    after = await calc(s, "first_party_revenue", day(4), day(4))
    assert (after["status"], after["value"]) == ("unavailable", None)
    assert after["reason"] == "no data for this scope and period"


async def test_sample_orders_stay_in_the_demo_realm_and_another_org_is_never_read(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a = await shop(client, test_db)
    b = await shop(client, test_db)
    for s, value in ((a, 11_100), (b, 22_200)):
        key = await s.issue()
        r = await s.send(
            key, "orders", {"orders": [order(f"X-{value}", ordered_at=at(2), value_minor=value)]}
        )
        assert r.status_code in (200, 201), r.text
    ctx = OrgContext(UUID(a.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await order_readings.record(
            session,
            ctx,
            s3_store,
            UUID(a.brand),
            "demo",
            day(10),
            day(0),
            {day(2): order_readings.Day([order_readings.Sale("INR", 99_900, 3)], [])},
        )
    due = await OrderReadingActivities(test_db.app_maker, s3_store).due()
    assert {UUID(a.org), UUID(b.org)} <= set(due.org_ids)
    await round_of(test_db, s3_store, a)
    live = await calc(a, "first_party_revenue", day(2), day(2))
    assert live["value"] == "111.00"
    demo = await calc(a, "first_party_revenue", day(2), day(2), realm="demo")
    assert demo["value"] == "999.00"
    # Organization b's orders are not in a's readings, and b has none until its own round.
    async with tenant_session(ctx, test_db.app_maker) as session:
        values = (
            await session.scalars(
                select(MetricObservation.value).where(
                    MetricObservation.metric_key == "first_party_revenue"
                )
            )
        ).all()
        assert 22_200 not in values
    assert (await calc(b, "first_party_revenue", day(2), day(2)))["status"] == "unavailable"
