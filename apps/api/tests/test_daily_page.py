"""The morning page (``daily@1``, "The Daily Grow"): yesterday in the brand's time zone
against the day before, every number a MetricValue (missing is unavailable, never zero),
read-only, at most three things to do (never "look into a fall" from one day), and only for
the brand's own members."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit.models import AuditEvent
from mos.core.storage import S3ObjectStore
from mos.governance import approvals
from mos.marketing_review import daily, service
from mos.measurement.models import MetricCalculation
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, new_org, new_sub
from tests.test_calendar import Team, team
from tests.test_commerce_ingest import Shop, order
from tests.test_recovery import checkout

pytestmark = pytest.mark.integration


def test_yesterday_is_one_whole_day_and_the_day_before_is_the_one_before_it() -> None:
    day = daily.yesterday(date(2027, 1, 1))
    assert (day.start, day.end, day.days) == (date(2026, 12, 31), date(2026, 12, 31), 1)
    assert day.before == service.Week(date(2026, 12, 30), date(2026, 12, 30))
    # A week still steps back a whole week.
    week = service.Week(date(2026, 12, 7), date(2026, 12, 13))
    assert week.before == service.Week(date(2026, 11, 30), date(2026, 12, 6))


def test_bounds_cover_the_whole_day_in_the_brand_zone() -> None:
    zone = ZoneInfo("Asia/Kolkata")
    start, end = service._bounds(daily.yesterday(date(2027, 1, 2)), zone)
    assert (start.isoformat(), end.isoformat()) == (
        "2027-01-01T00:00:00+05:30",
        "2027-01-02T00:00:00+05:30",
    )


def test_a_post_s_thumbnail_is_its_first_picture() -> None:
    picture, video = str(UUID(int=7)), str(UUID(int=8))
    media = [
        {"asset_version_id": video, "mime": "video/mp4"},
        {"asset_version_id": picture, "mime": "image/jpeg"},
    ]
    assert approvals.picture_of({"media": media}) == UUID(int=7)
    assert approvals.picture_of({"media": media[:1]}) is None
    assert approvals.picture_of({"text": "words only"}) is None
    assert approvals.picture_of({"media": [{"asset_version_id": "x", "mime": "image/png"}]}) is None


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def at(day: date, hour: int, zone: ZoneInfo) -> str:
    return datetime.combine(day, time(hour), zone).isoformat()


async def test_the_page_sets_yesterday_against_the_day_before_and_stores_nothing(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    brand = (await t.call("viewer", "GET", "")).json()
    zone = ZoneInfo(brand["timezone"])
    day = daily.yesterday(datetime.now(UTC).astimezone(zone).date())
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    orders = [
        order("Y1", ordered_at=at(day.start, 10, zone), value_minor=150_000),
        order("Y2", ordered_at=at(day.start, 23, zone), value_minor=50_000),
        order("B1", ordered_at=at(day.before.start, 9, zone), value_minor=100_000),
    ]
    assert (await shop.send(key, "orders", {"orders": orders})).status_code == 200
    started = [checkout("CO-1", "a@example.test", at(day.start, 12, zone))]
    assert (await shop.send(key, "checkouts", {"checkouts": started})).status_code == 200

    async with AsyncSession(test_db.owner_engine) as session:
        calcs = await session.scalar(select(func.count()).select_from(MetricCalculation))
        audits = await session.scalar(select(func.count()).select_from(AuditEvent))

    r = await t.call("viewer", "GET", "/daily-page")
    assert r.status_code == 200, r.text
    page = r.json()
    assert (page["day"], page["day_before"], page["method"]) == (
        day.start.isoformat(),
        day.before.start.isoformat(),
        "daily@1",
    )
    numbers = {n["key"]: n for n in page["numbers"]}
    kpis = [n for n in page["numbers"] if n["kind"] == "kpi"]
    assert kpis
    # No observations: unavailable with a reason, never zero.
    assert all(k["yesterday"]["status"] == "unavailable" for k in kpis)
    assert all(k["change"]["reason"] == "a day has no value" for k in kpis)
    sales = numbers["orders:INR"]
    assert (sales["yesterday"]["value"], sales["day_before"]["value"]) == ("2", "1")
    assert sales["value_yesterday"]["value"] == "2000.00"
    assert sales["change"]["value"] == "100.0"
    # The number of orders has its own change (2 against 1).
    assert (sales["count_change"]["value"], sales["count_change"]["kpi"]) == (
        "100.0",
        "orders_change",
    )
    spent = numbers["spend:INR"]
    assert spent["yesterday"]["reason"] == "no spend was reported for this day"
    # Orders came with no visit we can trace: said so, not spread or zero.
    by = page["sales_by_channel"]
    assert (by["status"], by["orders"], by["model"]) == ("unavailable", 2, "last_touch")
    assert by["reason"]
    assert page["posts"] == []
    waiting = {w["key"]: w for w in page["waiting"]}
    assert waiting["open_checkouts"]["now"]["value"] == "1"
    assert [a["key"] for a in page["actions"]] == ["start_recovery"]

    # Read-only: nothing stored, nothing audited.
    async with AsyncSession(test_db.owner_engine) as session:
        assert await session.scalar(select(func.count()).select_from(MetricCalculation)) == calcs
        assert await session.scalar(select(func.count()).select_from(AuditEvent)) == audits

    # Demo numbers never mix in.
    demo = (await t.call("viewer", "GET", "/daily-page?realm=demo")).json()
    assert {n["key"]: n for n in demo["numbers"]}["orders:INR"]["yesterday"]["status"] == (
        "unavailable"
    )


async def test_only_the_brand_s_members_read_its_page(client: AsyncClient, t: Team) -> None:
    stranger = new_sub()
    await new_org(client, stranger)
    r = await client.get(f"{t.base}/daily-page", headers=auth(stranger))
    assert r.status_code in (403, 404), r.text


async def test_yesterday_s_sales_say_where_they_came_from(client: AsyncClient, t: Team) -> None:
    brand = (await t.call("viewer", "GET", "")).json()
    zone = ZoneInfo(brand["timezone"])
    day = daily.yesterday(datetime.now(UTC).astimezone(zone).date())
    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    seen = at(day.start, 8, zone)
    orders = [
        order(
            "I1",
            ordered_at=at(day.start, 11, zone),
            value_minor=120_000,
            touchpoints=[{"occurred_at": seen, "utm_source": "instagram"}],
        ),
        order("U1", ordered_at=at(day.start, 15, zone), value_minor=30_000),
    ]
    assert (await shop.send(key, "orders", {"orders": orders})).status_code == 200
    by = (await t.call("viewer", "GET", "/daily-page")).json()["sales_by_channel"]
    assert (by["status"], by["orders"], by["orders_with_touchpoints"]) == ("ok", 2, 1)
    channel = by["by_channel"][0]
    assert (channel["channel"], channel["orders"]) == ("instagram", 1)
    assert (channel["sales"]["value"], channel["sales"]["classification"]) == (
        "1200.00",
        "calculated",
    )
    assert [u["sales"]["value"] for u in by["unattributed"]] == ["300.00"]
    assert by["limitations"]


async def test_a_post_with_its_own_link_is_credited_with_the_sales_it_brought_in(
    client: AsyncClient, test_db: DbHandles, t: Team
) -> None:
    brand = (await t.call("viewer", "GET", "")).json()
    zone = ZoneInfo(brand["timezone"])
    day = daily.yesterday(datetime.now(UTC).astimezone(zone).date())
    planned = await t.plan()
    assert planned.status_code == 201, planned.text
    entry = planned.json()
    site = "https://hillstays.example/offers"
    body = {"name": "Monsoon post", "placement": "instagram", "url": site}
    other = await team(client, test_db)
    foreign = (await other.plan()).json()
    refused = await t.call(
        "marketer", "POST", "/tracked-links", {**body, "calendar_entry_id": foreign["id"]}
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "unknown_calendar_entry")
    made = await t.made(
        "marketer", "POST", "/tracked-links", {**body, "calendar_entry_id": entry["id"]}
    )
    assert made["calendar_entry_id"] == entry["id"]
    plain = await t.made("marketer", "POST", "/tracked-links", {**body, "name": "Bio"})

    shop = Shop(client, t.org, t.brand, t.subs["owner"], t.subs["marketer"])
    key = await shop.issue()
    seen = at(day.start, 8, zone)

    def via(code: str) -> list[dict[str, str]]:
        return [{"occurred_at": seen, "utm_source": "instagram", "utm_content": code}]

    orders = [
        order(
            "P1",
            ordered_at=at(day.start, 10, zone),
            value_minor=80_000,
            touchpoints=via(made["code"]),
        ),
        order(
            "P2",
            ordered_at=at(day.start, 11, zone),
            value_minor=20_000,
            touchpoints=via(made["code"]),
        ),
        order(
            "B1",
            ordered_at=at(day.start, 12, zone),
            value_minor=50_000,
            touchpoints=via(plain["code"]),
        ),
        # The day before: not yesterday's.
        order(
            "O1",
            ordered_at=at(day.before.start, 12, zone),
            value_minor=90_000,
            touchpoints=via(made["code"]),
        ),
    ]
    assert (await shop.send(key, "orders", {"orders": orders})).status_code == 200
    sold = (await t.call("viewer", "GET", "/daily-page")).json()["post_sales"]
    assert (sold["model"], sold["posts_with_links"]) == ("last_touch", 1)
    [post] = sold["posts"]
    assert (post["calendar_entry_id"], post["topic"], post["orders"]) == (
        entry["id"],
        entry["topic"],
        2,
    )
    assert (post["sales"]["value"], post["sales"]["classification"]) == ("1000.00", "calculated")
    # Not published yet: no post address, the planned post still named.
    assert post["publication_id"] is None
