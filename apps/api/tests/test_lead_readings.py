"""Lead Hunter's funnel on Results and The Daily Grow (backlog L.4.1): Lead Hunter's round
counts leads found, calls booked and leads won per day in the brand's time zone, and only
measurement records them (``mos.measurement.lead_readings``). Per channel and first post,
a raw file per recording, nothing written twice, a cancelled call withdrawn from its day
(a missing reading, not zero), sample leads kept in the demo realm, another organization's
leads never read, and a brand without leads shown no lead rows on the morning page."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.leads import booking, funnel
from mos.leads.hunter_models import Lead
from mos.measurement import lead_readings
from mos.measurement.models import DataSource, MetricObservation, SyncRun
from mos.orchestration.activities import LeadHuntActivities
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community import published

pytestmark = pytest.mark.integration

EVERY_DAY = {d: [["00:00", "23:55"]] for d in booking.WEEKDAYS}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def a_lead(t: Team, email: str) -> dict[str, Any]:
    person = await t.made("marketer", "POST", "/contacts", {"email": email})
    return await t.made("marketer", "POST", "/lead-hunter/leads", {"contact_id": person["id"]})


async def zone_of(t: Team) -> ZoneInfo:
    brand = await t.made("viewer", "GET", "", None)
    return ZoneInfo(brand["timezone"])


async def first_seen(test_db: DbHandles, lead_id: str, day: date, zone: ZoneInfo) -> None:
    """Moves a lead's first sighting to noon of ``day`` (the API only makes today's)."""
    async with AsyncSession(test_db.owner_engine) as session, session.begin():
        await session.execute(
            update(Lead)
            .where(Lead.id == UUID(lead_id))
            .values(first_seen_at=datetime.combine(day, time(12), zone))
        )


async def round_of(test_db: DbHandles, store: S3ObjectStore, org: str) -> int:
    done = await LeadHuntActivities(test_db.app_maker, store).round(UUID(org))
    return done.readings


async def readings(test_db: DbHandles, org: str) -> dict[tuple[str, str, date], Any]:
    """The newest reading of each (metric, first post, day), superseded ones left out."""
    async with AsyncSession(test_db.owner_engine) as session:
        rows = (
            await session.scalars(
                select(MetricObservation)
                .where(
                    MetricObservation.organization_id == UUID(org),
                    MetricObservation.metric_key.in_(lead_readings.ALL_KEYS),
                )
                .order_by(MetricObservation.id)
            )
        ).all()
    replaced = {r.supersedes_id for r in rows if r.supersedes_id is not None}
    return {
        (r.metric_key, r.entity_id or "", r.period_start): (
            None if r.value_status != "present" else int(r.value or 0)
        )
        for r in rows
        if r.id not in replaced
    }


async def book_first_free(t: Team, client: AsyncClient, lead: dict[str, Any]) -> None:
    link = await t.made("marketer", "GET", f"/lead-hunter/leads/{lead['id']}/booking", None)
    page = "/api/v1/book/" + link["url"].rsplit("/", 1)[1]
    shown = (await client.get(page)).json()
    body = {"starts_at": shown["free"][0], "name": "Meera", "phone": "+91 98100 00000"}
    assert (await client.post(page, json=body)).status_code in (200, 201)


async def test_the_round_records_leads_found_calls_booked_and_leads_won(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    zone = await zone_of(t)
    today = datetime.now(UTC).astimezone(zone).date()
    yesterday = today - timedelta(days=1)
    asha = await a_lead(t, "asha@example.com")
    ravi = await a_lead(t, "ravi@example.com")
    await first_seen(test_db, asha["id"], yesterday, zone)
    await t.made(
        "marketer",
        "PUT",
        "/lead-hunter/booking-times",
        {"taking": True, "hours": EVERY_DAY, "notice_hours": 0, "days_ahead": 2},
    )
    await book_first_free(t, client, asha)
    await t.made("marketer", "PATCH", f"/lead-hunter/leads/{ravi['id']}", {"stage": "won"})

    assert await round_of(test_db, s3_store, t.org) == 5
    got = await readings(test_db, t.org)
    assert got == {
        ("hunted_leads", "none", yesterday): 1,
        ("hunted_leads", "none", today): 1,
        ("calls_booked", "none", today): 1,
        ("leads_won", "none", today): 1,
        # Asha has a call booked and Ravi is won: none ready to buy, a measured 0.
        ("ready_leads", "", today): 0,
    }
    async with AsyncSession(test_db.owner_engine) as session:
        src = await session.scalar(
            select(DataSource).where(
                DataSource.organization_id == UUID(t.org),
                DataSource.kind == lead_readings.KIND,
            )
        )
        assert src is not None
        assert src.data_realm == "live"
        run = await session.scalar(select(SyncRun).where(SyncRun.data_source_id == src.id))
        assert run is not None
        assert run.raw_storage_key is not None
    raw = json.loads(await s3_store.read(run.raw_storage_key, 1_000_000))
    assert raw["method"] == "lead_readings@1"
    assert len(raw["counts"]) == 5

    # The same counts again: nothing written.
    assert await round_of(test_db, s3_store, t.org) == 0

    # The call is cancelled: its day's reading is withdrawn (missing, not zero).
    calls = await t.made("marketer", "GET", f"/lead-hunter/leads/{asha['id']}/booking", None)
    call_id = calls["bookings"][0]["id"]
    await t.made("marketer", "POST", f"/lead-hunter/bookings/{call_id}/cancel", {"reason": "Ill"})
    assert await round_of(test_db, s3_store, t.org) >= 1
    assert (await readings(test_db, t.org))[("calls_booked", "none", today)] is None

    # Results reads them as any other number: yesterday's leads found is 1, measured.
    r = await t.call(
        "owner",
        "POST",
        "/measurement/calculations",
        {"kpi": "hunted_leads", "period_start": str(yesterday), "period_end": str(yesterday)},
    )
    assert r.status_code == 201, r.text
    value = r.json()
    assert (value["status"], value["value"], value["classification"]) == ("ok", "1", "measured")

    # The morning page shows the funnel once the brand has leads.
    page = (await t.made("viewer", "GET", "/daily-page", None))["numbers"]
    shown = {n["key"]: n for n in page}
    assert shown["kpi:hunted_leads"]["yesterday"]["value"] == "1"
    assert shown["kpi:hunted_leads"]["day_before"]["status"] == "unavailable"
    assert {"kpi:calls_booked", "kpi:leads_won", "kpi:ready_leads"} <= shown.keys()


async def test_a_brand_without_leads_gets_no_lead_rows_on_the_morning_page(t: Team) -> None:
    page = (await t.made("viewer", "GET", "/daily-page", None))["numbers"]
    assert not [n for n in page if n["key"].removeprefix("kpi:") in lead_readings.ALL_KEYS]


async def test_counts_are_per_brand_day_realm_and_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    a = await team(client, test_db)
    b = await team(client, test_db)
    zone = await zone_of(a)
    today = datetime.now(UTC).astimezone(zone).date()
    lead = await a_lead(a, "asha@example.com")
    await a_lead(b, "bina@example.com")
    # A sample lead stays in the demo realm.
    async with AsyncSession(test_db.owner_engine) as session, session.begin():
        await session.execute(
            update(Lead).where(Lead.id == UUID(lead["id"])).values(data_realm="demo")
        )
    await a_lead(a, "chetan@example.com")

    await round_of(test_db, s3_store, a.org)
    async with AsyncSession(test_db.owner_engine) as session:
        rows = (
            await session.execute(
                select(MetricObservation.data_realm, MetricObservation.value).where(
                    MetricObservation.organization_id == UUID(a.org),
                    MetricObservation.metric_key == lead_readings.HUNTED,
                    MetricObservation.period_start == today,
                )
            )
        ).all()
        assert sorted((realm, int(v or 0)) for realm, v in rows) == [("demo", 1), ("live", 1)]
        # Organization A's round never reads B's leads.
        assert not (
            await session.scalars(
                select(MetricObservation.id).where(
                    MetricObservation.organization_id == UUID(b.org),
                    MetricObservation.metric_key.in_(lead_readings.KEYS),
                )
            )
        ).all()

    # Row security: A's session sees none of B's leads to count.
    ctx = OrgContext(UUID(a.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert (
            await funnel.funnel_days(session, UUID(b.brand), today, today, zone.key, "live") == {}
        )


def test_a_count_that_is_not_a_lead_reading_is_refused() -> None:
    with pytest.raises(ValueError, match="not a lead reading"):
        lead_readings._rows({date(2027, 1, 1): [lead_readings.Count("sessions", "x", None, 1)]})


async def test_ready_to_buy_is_today_s_count_and_past_days_stay_as_they_were(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    zone = await zone_of(t)
    today = datetime.now(UTC).astimezone(zone).date()
    lead = await a_lead(t, "asha@example.com")
    await t.made("marketer", "PATCH", f"/lead-hunter/leads/{lead['id']}", {"stage": "ready"})
    await round_of(test_db, s3_store, t.org)
    assert (await readings(test_db, t.org))[("ready_leads", "", today)] == 1
    # A day earlier's count, as a past round left it.
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await lead_readings.record(
            session,
            ctx,
            s3_store,
            UUID(t.brand),
            "live",
            today - timedelta(days=1),
            today - timedelta(days=1),
            {},
            3,
        )
    await t.made("marketer", "PATCH", f"/lead-hunter/leads/{lead['id']}", {"stage": "won"})
    await round_of(test_db, s3_store, t.org)
    got = await readings(test_db, t.org)
    assert got[("ready_leads", "", today)] == 0
    assert got[("ready_leads", "", today - timedelta(days=1))] == 3
    # Read for one day it is the count; over two days it is never added up.
    one = await t.made(
        "owner",
        "POST",
        "/measurement/calculations",
        {"kpi": "ready_leads", "period_start": str(today), "period_end": str(today)},
    )
    assert (one["status"], one["value"]) == ("ok", "0")
    two = await t.made(
        "owner",
        "POST",
        "/measurement/calculations",
        {
            "kpi": "ready_leads",
            "period_start": str(today - timedelta(days=1)),
            "period_end": str(today),
        },
    )
    assert two["status"] == "unavailable"


async def test_the_posts_that_bring_leads(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    pub, _ = await published(t, test_db, s3_store)
    post = UUID(pub["id"])
    lead = await a_lead(t, "asha@example.com")
    await a_lead(t, "ravi@example.com")
    async with AsyncSession(test_db.owner_engine) as session, session.begin():
        await session.execute(
            update(Lead).where(Lead.id == UUID(lead["id"])).values(first_publication_id=post)
        )
    await t.made("marketer", "PATCH", f"/lead-hunter/leads/{lead['id']}", {"stage": "won"})
    # Before any reading: no post is listed.
    assert (await t.made("marketer", "GET", "/lead-hunter/posts", None))["posts"] == []
    await round_of(test_db, s3_store, t.org)
    shown = await t.made("marketer", "GET", "/lead-hunter/posts?days=7", None)
    # Ravi came from no post, so only Asha's post is listed.
    assert [p["publication_id"] for p in shown["posts"]] == [str(post)]
    (row,) = shown["posts"]
    assert row["channel"] == "instagram"
    assert (row["leads_found"]["status"], row["leads_found"]["value"]) == ("ok", "1")
    assert (row["leads_won"]["status"], row["leads_won"]["value"]) == ("ok", "1")
    # No call was booked from it: unavailable, never 0.
    assert row["calls_booked"]["status"] == "unavailable"
    assert (await t.call("marketer", "GET", "/lead-hunter/posts?days=91")).status_code == 422
    demo = await t.made("marketer", "GET", "/lead-hunter/posts?realm=demo", None)
    assert demo["posts"] == []
