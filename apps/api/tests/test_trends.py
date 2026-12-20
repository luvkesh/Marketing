"""Trend signals (backlog 6.9.1; AC: a trend names the numbers it rests on, and missing
numbers are never zero): rising and emerging Search Console queries computed in code from
stored observations, kept once per window, and made into cited ``trend`` opportunities."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.connectors.sdk import SyncResult, SyncWindow
from mos.connectors.search_console import parse
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement import search_trends
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from mos.research import trends
from mos.research.models import ResearchSource, TrendSignal
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_research import brand
from tests.test_search_query_reports import answers, synced, term

pytestmark = pytest.mark.integration

START = date(2026, 10, 1)
# Two weeks: 2026-10-01..07 (previous) and 2026-10-08..14 (current).
WEEK = 7


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


Rows = dict[date, list[tuple[str, int, int, float]]]


def weeks(days: int = 2 * WEEK, start: date = START) -> Rows:
    """Per day: query, clicks, impressions, position, by which week the day is in."""
    out: Rows = {}
    for n in range(days):
        day = start + timedelta(days=n)
        current = (day - START).days >= WEEK
        rows = [
            # 20 a day, then 50 a day: +150%.
            ("goa monsoon packages", 2, 50 if current else 20, 8.0),
            # 100 then 110 a day: +10%, considered but not rising.
            ("cheap flights delhi to goa", 9, 110 if current else 100, 3.0),
            # Branded: rising, but the brand's own search.
            ("aertrip offers", 5, 40 if current else 10, 1.0),
            # Under 100 impressions in the week.
            ("rare query", 0, 5, 30.0),
        ]
        if current:
            # Not listed at all the week before: emerging, growth unavailable.
            rows.append(("kedarnath helicopter booking", 1, 30, 12.0))
            # Listed on 3 of the previous 7 days only: that week's total is incomplete.
            rows.append(("visa on arrival thailand", 1, 40, 9.0))
        elif (day - START).days < 3:
            rows.append(("visa on arrival thailand", 0, 10, 15.0))
        if not current or (day - START).days < 2 * WEEK - 2:
            # Listed on 5 of the current 7 days: not considered.
            rows.append(("late query", 1, 60, 5.0))
        out[day] = rows
    return out


def base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"


async def detect(
    client: AsyncClient, b: dict[str, str], status: int = 200, **body: Any
) -> dict[str, Any]:
    r = await client.post(f"{base(b)}/trends/detect", json=body, headers=auth(b["owner"]))
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


def system(b: dict[str, str]) -> OrgContext:
    return OrgContext(UUID(b["org"]), "system", None)


async def more(
    test_db: DbHandles, store: S3ObjectStore, b: dict[str, str], source_id: UUID, days: Rows
) -> None:
    """Another sync of the same source."""
    raw = answers(days)
    async with tenant_session(system(b), test_db.app_maker) as s:
        source = await s.get(DataSource, source_id)
        assert source is not None
        await measurement.ingest_connector_sync(
            s,
            system(b),
            store,
            source,
            resource="search_queries",
            window=SyncWindow(min(days), max(days)),
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )


async def test_rising_and_emerging_queries_name_their_numbers(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    source = await synced(test_db, s3_store, b, weeks())
    await term(client, b, "AerTrip")

    found = await detect(client, b)
    assert (found["previous_start"], found["previous_end"]) == ("2026-10-01", "2026-10-07")
    assert (found["current_start"], found["current_end"]) == ("2026-10-08", "2026-10-14")
    assert found["data_source_id"] == source
    assert found["provisional"] is False
    # goa monsoon, cheap flights, kedarnath and visa; not the branded, rare or late query.
    assert (found["considered"], found["partial"], found["unchanged"]) == (4, 1, 0)
    assert found["methodology"] == search_trends.METHODOLOGY
    assert found["notes"] == [search_trends.LISTED_ONLY]
    rising, emerging = found["created"]
    assert (rising["term"], rising["kind"], rising["status"]) == (
        "goa monsoon packages",
        "rising",
        "new",
    )
    assert (rising["current_value"], rising["previous_value"]) == (350, 140)
    assert (rising["current_days"], rising["previous_days"]) == (7, 7)
    assert Decimal(rising["growth"]) == Decimal("1.5")
    assert rising["growth_reason"] is None
    assert (rising["clicks"], rising["previous_clicks"]) == (14, 14)
    assert (rising["position"], rising["previous_position"]) == ("8.0", "8.0")
    assert rising["evidence"] == (
        "Search Console impressions for “goa monsoon packages” rose 150% week over week: "
        "140 from 1 Oct 2026 to 7 Oct 2026, 350 from 8 Oct 2026 to 14 Oct 2026 and 14 clicks."
    )
    assert (emerging["term"], emerging["kind"]) == ("kedarnath helicopter booking", "emerging")
    # Not listed the week before: unknown, never zero.
    assert (emerging["previous_value"], emerging["previous_days"]) == (None, 0)
    assert (emerging["growth"], emerging["growth_reason"]) == (None, search_trends.NOT_LISTED)
    assert emerging["previous_clicks"] is None
    assert (emerging["position"], emerging["previous_position"]) == ("12.0", None)
    assert "how much it grew is unavailable" in emerging["evidence"]

    # Kept once per window: asking again changes nothing and is not audited again.
    again = await detect(client, b)
    assert (again["created"], again["unchanged"]) == ([], 2)
    owner = auth(b["owner"])
    listed = (await client.get(f"{base(b)}/trends", headers=owner)).json()
    assert [t["term"] for t in listed] == ["goa monsoon packages", "kedarnath helicopter booking"]
    one = await client.get(f"{base(b)}/trends/{rising['id']}", headers=owner)
    assert one.json() == rising
    async with tenant_session(system(b), test_db.app_maker) as s:
        audits = list(
            await s.scalars(select(AuditEvent).where(AuditEvent.action == trends.DETECTED))
        )
        assert len(audits) == 1
        assert audits[0].data["created"] == 2
        assert "goa monsoon packages" not in str(audits[0].data)
        # The numbers are kept as computed: only the status may change.
        for change in ({"current_value": 1}, {"growth": Decimal(9)}, {"term": "other"}):
            with pytest.raises(DBAPIError):
                async with s.begin_nested():
                    await s.execute(
                        update(TrendSignal)
                        .where(TrendSignal.id == UUID(rising["id"]))
                        .values(**change)
                    )

    # A viewer reads trends but does not detect or dismiss them.
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    assert (await client.get(f"{base(b)}/trends", headers=auth(viewer))).status_code == 200
    refused = await client.post(f"{base(b)}/trends/detect", json={}, headers=auth(viewer))
    assert refused.status_code == 403
    # Another organization sees none of it.
    other = await brand(client)
    elsewhere = await client.get(
        f"{base(other)}/trends/{rising['id']}", headers=auth(other["owner"])
    )
    assert elsewhere.status_code == 404
    assert (await client.get(f"{base(other)}/trends", headers=auth(other["owner"]))).json() == []


async def test_too_few_days_or_several_sources_give_no_trend(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    assert (await detect(client, b, 409))["code"] == "no_query_data"
    # Ten days: the previous week has only three.
    first = await synced(test_db, s3_store, b, weeks(days=10, start=START + timedelta(days=4)))
    short = await detect(client, b, 409)
    assert short["code"] == "not_enough_days"
    assert short["detail"] == {"current": 7, "previous": 3, "needed": 7}
    async with tenant_session(system(b), test_db.app_maker) as s:
        assert await trends.detect_after_sync(s, system(b), UUID(b["brand"]), UUID(first)) is None

    # Two properties of the same site report the same queries: one must be chosen.
    second = await synced(test_db, s3_store, b, weeks(), account="https://www.example.com/")
    assert (await detect(client, b, 409))["code"] == "ambiguous_sources"
    chosen = await detect(client, b, data_source_id=second)
    # No search terms: the brand's own searches are not told apart, and the result says so.
    assert search_trends.NO_TERMS in chosen["notes"]
    assert [t["term"] for t in chosen["created"]] == [
        "goa monsoon packages",
        "aertrip offers",
        "kedarnath helicopter booking",
    ]

    # After a sync of query rows, detection runs for that source by itself.
    async with tenant_session(system(b), test_db.app_maker) as s:
        after = await trends.detect_after_sync(s, system(b), UUID(b["brand"]), UUID(second))
        assert after is not None
        assert (after.created, after.unchanged) == ([], 3)


async def test_a_trend_becomes_one_cited_opportunity(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    source = await synced(test_db, s3_store, b, weeks())
    await term(client, b, "aertrip")
    rising, emerging = (await detect(client, b))["created"]
    owner = auth(b["owner"])

    made = await client.post(
        f"{base(b)}/trends/{rising['id']}/opportunity",
        json={"relevance": "0.80", "effort": 2},
        headers=owner,
    )
    assert made.status_code == 201, made.text
    opportunity = made.json()
    assert (opportunity["kind"], opportunity["trend_signal_id"]) == ("trend", rising["id"])
    assert (opportunity["topic"], opportunity["description"]) == (
        "goa monsoon packages",
        rising["evidence"],
    )
    # Cited as research: one finding, graded A (final, measured counts).
    assert len(opportunity["finding_ids"]) == 1
    assert opportunity["active_finding_grades"] == ["A"]
    used = (await client.get(f"{base(b)}/trends/{rising['id']}", headers=owner)).json()
    assert used["status"] == "used"
    async with tenant_session(system(b), test_db.app_maker) as s:
        cited = await s.scalar(
            select(ResearchSource).where(ResearchSource.trend_signal_id == UUID(rising["id"]))
        )
        assert cited is not None
        assert (cited.kind, cited.max_grade, cited.excerpt) == (
            "trend_signal",
            "A",
            rising["evidence"],
        )
    twice = await client.post(
        f"{base(b)}/trends/{rising['id']}/opportunity", json={"relevance": "0.8"}, headers=owner
    )
    assert twice.json()["code"] == "trend_used"

    # The next day's window finds the same term rising again: one opportunity per term.
    day = START + timedelta(days=2 * WEEK)
    await more(test_db, s3_store, b, UUID(source), {day: weeks(days=2 * WEEK + 1)[day]})
    later = await detect(client, b)
    assert later["current_end"] == "2026-10-15"
    newer = next(t for t in later["created"] if t["term"] == "goa monsoon packages")
    exists = await client.post(
        f"{base(b)}/trends/{newer['id']}/opportunity", json={"relevance": "0.8"}, headers=owner
    )
    assert exists.status_code == 409
    assert exists.json()["detail"] == {"opportunity_id": opportunity["id"]}

    # Dismissed with a reason, once; a dismissed trend makes no opportunity.
    dismissed = await client.post(
        f"{base(b)}/trends/{emerging['id']}/dismiss", json={"reason": "a one-off"}, headers=owner
    )
    assert (dismissed.json()["status"], dismissed.json()["status_reason"]) == (
        "dismissed",
        "a one-off",
    )
    again = await client.post(
        f"{base(b)}/trends/{emerging['id']}/dismiss", json={"reason": "again"}, headers=owner
    )
    assert again.json()["code"] == "trend_dismissed"
    refused = await client.post(
        f"{base(b)}/trends/{emerging['id']}/opportunity", json={"relevance": "0.5"}, headers=owner
    )
    assert refused.json()["code"] == "trend_dismissed"
    async with tenant_session(system(b), test_db.app_maker) as s:
        actions = set(
            await s.scalars(
                select(AuditEvent.action).where(AuditEvent.action.like("research.trend%"))
            )
        )
    assert actions == {"research.trend_dismissed", "research.trend_used", trends.DETECTED}
