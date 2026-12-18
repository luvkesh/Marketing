"""Page refresh proposals (backlog 6.10.2; AC: the proposal shows the before and after numbers
it rests on): pages that lost Search Console clicks or position over 28 days, computed in
code from the stored page numbers, kept once per window, and made into cited ``refresh``
opportunities. A day not read is never counted as zero."""

import json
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
from mos.measurement import page_declines
from mos.measurement import service as measurement
from mos.measurement.models import DataSource
from mos.measurement.values import MetricValue
from mos.research import refreshes
from mos.research.models import PageRefreshSignal, ResearchSource
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, user_id_of
from tests.test_research import brand

pytestmark = pytest.mark.integration

START = date(2026, 9, 1)
# 2026-09-01..28 (before) and 2026-09-29..10-26 (after).
DAYS = 28
SITE = "https://www.example.com"
FLIGHTS, HOTELS, HOME, NEW = (f"{SITE}/flights", f"{SITE}/hotels", f"{SITE}/", f"{SITE}/new")
# Per page and window: clicks, impressions and position per day.
Daily = tuple[int, int, float]
PAGES: dict[str, tuple[Daily, Daily]] = {
    # 4 clicks a day, then 2: -50%, clicks lost.
    FLIGHTS: ((4, 100, 3.0), (2, 100, 3.5)),
    # Clicks steady, position 5.0 then 9.0: position lost.
    HOTELS: ((1, 50, 5.0), (1, 50, 9.0)),
    # Nothing lost.
    HOME: ((10, 300, 1.5), (10, 310, 1.4)),
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def answers(start: date, days: int, pages: dict[str, Daily | None]) -> bytes:
    """A ``page_search`` sync's stored answer: the property has final data each day; a page
    given None has no row (a zero on a final day, as Google lists only pages shown)."""
    every = [start + timedelta(days=n) for n in range(days)]

    def rows(daily: Daily) -> list[dict[str, Any]]:
        c, i, p = daily
        return [
            {"keys": [d.isoformat()], "clicks": c, "impressions": i, "position": p} for d in every
        ]

    return json.dumps(
        {
            "platform": "search_console",
            "resource": "page_search",
            "window": {"start": every[0].isoformat(), "end": every[-1].isoformat()},
            "days": {
                "request": {},
                "response": {"rows": [{"keys": [d.isoformat()]} for d in every]},
            },
            "pages": [
                {"url": url, "request": {}, "response": {"rows": rows(d) if d else []}}
                for url, d in pages.items()
            ],
        }
    ).encode()


def system(b: dict[str, str]) -> OrgContext:
    return OrgContext(UUID(b["org"]), "system", None)


async def sync(
    test_db: DbHandles, store: S3ObjectStore, b: dict[str, str], source_id: UUID, raw: bytes
) -> None:
    payload = json.loads(raw)
    window = SyncWindow(
        date.fromisoformat(payload["window"]["start"]), date.fromisoformat(payload["window"]["end"])
    )
    async with tenant_session(system(b), test_db.app_maker) as s:
        source = await s.get(DataSource, source_id)
        assert source is not None
        await measurement.ingest_connector_sync(
            s,
            system(b),
            store,
            source,
            resource="page_search",
            window=window,
            result=SyncResult(raw, "application/json", tuple(parse(raw, "organic_search"))),
        )


async def page_rows(
    test_db: DbHandles,
    store: S3ObjectStore,
    b: dict[str, str],
    account: str = "sc-domain:example.com",
) -> str:
    """Two syncs of 28 days each, exactly as a Search Console page sync stores them; a page
    first tracked in the second has no numbers for the first window (not zero)."""
    ctx = system(b)
    async with tenant_session(ctx, test_db.app_maker) as s:
        source = await measurement.create_connector_source(
            s,
            ctx,
            UUID(b["brand"]),
            kind="search_console",
            connector="search_console",
            name=f"{account} (search_console)",
            channel="organic_search",
            account_ref=account,
            realm="live",
            settlement_days=4,
        )
        source_id = source.id
    before = {url: daily[0] for url, daily in PAGES.items()}
    after: dict[str, Daily | None] = {url: daily[1] for url, daily in PAGES.items()}
    after[NEW] = (50, 500, 2.0)
    await sync(test_db, store, b, source_id, answers(START, DAYS, dict(before)))
    await sync(test_db, store, b, source_id, answers(START + timedelta(days=DAYS), DAYS, after))
    return str(source_id)


def base(b: dict[str, str]) -> str:
    return f"/api/v1/orgs/{b['org']}/brands/{b['brand']}"


async def detect(
    client: AsyncClient, b: dict[str, str], status: int = 200, **body: Any
) -> dict[str, Any]:
    r = await client.post(f"{base(b)}/page-refreshes/detect", json=body, headers=auth(b["owner"]))
    assert r.status_code == status, r.text
    out: dict[str, Any] = r.json()
    return out


def by_kpi(values: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {v["kpi"]: v for v in values}


def test_the_rules() -> None:
    def v(kpi: str, value: str | None) -> MetricValue:
        return MetricValue(
            kpi=kpi,
            version=1,
            status="ok" if value is not None else "unavailable",
            value=value,
            unit="count",
            classification="measured" if value is not None else "unavailable",
            reason=None if value is not None else "Read for 27 of 28 days.",
        )

    def window(clicks: str | None, impressions: str, position: str | None) -> list[MetricValue]:
        return [
            v("page_clicks", clicks),
            v("page_impressions", impressions),
            v("page_ctr", None),
            v("page_search_position", position),
        ]

    judge = page_declines.judge
    # Clicks not known for a window: no comparison at all.
    assert judge("u", window(None, "100", "3.0"), window("1", "100", "3.0")) is None
    # Exactly -25% with 20 clicks before: lost.
    lost = judge("u", window("20", "50", "3.0"), window("15", "50", "3.0"))
    assert lost is not None
    assert (lost.clicks_lost, lost.position_lost) == (True, False)
    assert lost.click_change == Decimal("-0.25")
    # 19 clicks before is too few to judge clicks.
    assert judge("u", window("19", "50", "3.0"), window("0", "50", "3.0")) is None
    # No clicks before: the change is unavailable with the reason, never 0; 2.0 places worse
    # with 100 impressions before: position lost.
    dropped = judge("u", window("0", "100", "8.0"), window("0", "90", "10.0"))
    assert dropped is not None
    assert dropped.position_lost
    assert not dropped.clicks_lost
    assert (dropped.click_change, dropped.click_change_reason) == (None, "no_clicks_before")
    assert dropped.position_change == Decimal("2.0")
    # Position unknown after (no impressions): unavailable, not a drop.
    gone = judge("u", window("0", "100", "8.0"), window("0", "0", None))
    assert gone is None
    # 99 impressions before is too few to judge position.
    assert judge("u", window("0", "99", "8.0"), window("0", "99", "12.0")) is None


async def test_pages_that_lost_clicks_or_position_name_their_numbers(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    assert (await detect(client, b, 409))["code"] == "no_page_data"
    source = await page_rows(test_db, s3_store, b)

    found = await detect(client, b)
    (compared,) = found["sources"]
    assert compared["data_source_id"] == source
    assert (compared["previous_start"], compared["previous_end"]) == ("2026-09-01", "2026-09-28")
    assert (compared["current_start"], compared["current_end"]) == ("2026-09-29", "2026-10-26")
    assert compared["provisional"] is False
    # The new page has no numbers for the first window: not compared, never counted as zero.
    assert (compared["considered"], compared["incomplete"], found["unchanged"]) == (3, 1, 0)
    assert found["methodology"] == page_declines.METHODOLOGY
    flights, hotels = found["created"]
    assert (flights["url"], flights["clicks_lost"], flights["position_lost"]) == (
        FLIGHTS,
        True,
        False,
    )
    assert flights["status"] == "new"
    before, after = by_kpi(flights["before"]), by_kpi(flights["after"])
    assert before["page_clicks"]["value"] == "112"
    assert after["page_clicks"]["value"] == "56"
    assert before["page_clicks"]["classification"] == "measured"
    assert before["page_search_position"]["classification"] == "calculated"
    assert (before["page_search_position"]["value"], after["page_search_position"]["value"]) == (
        "3.0",
        "3.5",
    )
    assert before["page_clicks"]["period"] == ["2026-09-01", "2026-09-28"]
    assert after["page_clicks"]["rows"] == DAYS
    assert flights["click_change"] == {
        "status": "ok",
        "value": "-0.5000",
        "unit": "ratio",
        "classification": "calculated",
        "reason": None,
        "methodology": page_declines.METHODOLOGY,
    }
    assert Decimal(flights["position_change"]["value"]) == Decimal("0.5")
    assert flights["evidence"] == (
        f"Search Console numbers for {FLIGHTS}, 2026-09-01 to 2026-09-28 against 2026-09-29 to "
        "2026-10-26: clicks went from 112 to 56 (-50%); average position went from 3.0 to 3.5 "
        "(a larger number is lower on the page); impressions went from 2800 to 2800. "
        "It lost clicks."
    )
    assert (hotels["url"], hotels["clicks_lost"], hotels["position_lost"]) == (
        HOTELS,
        False,
        True,
    )
    assert Decimal(hotels["position_change"]["value"]) == Decimal("4.0")
    assert Decimal(hotels["click_change"]["value"]) == Decimal(0)

    # Kept once per window: asking again changes nothing and is not audited again.
    again = await detect(client, b)
    assert (again["created"], again["unchanged"]) == ([], 2)
    owner = auth(b["owner"])
    listed = (await client.get(f"{base(b)}/page-refreshes", headers=owner)).json()
    assert [r["url"] for r in listed] == [FLIGHTS, HOTELS]
    one = await client.get(f"{base(b)}/page-refreshes/{flights['id']}", headers=owner)
    assert one.json() == flights
    async with tenant_session(system(b), test_db.app_maker) as s:
        audits = list(
            await s.scalars(select(AuditEvent).where(AuditEvent.action == refreshes.DETECTED))
        )
        assert len(audits) == 1
        assert audits[0].data["created"] == 2
        # The numbers are kept as computed: only the status may change.
        changes: list[dict[str, Any]] = [{"clicks_after": 1}, {"url": "other"}, {"values": {}}]
        for change in changes:
            with pytest.raises(DBAPIError):
                async with s.begin_nested():
                    await s.execute(
                        update(PageRefreshSignal)
                        .where(PageRefreshSignal.id == UUID(flights["id"]))
                        .values(**change)
                    )
        # After a page sync, detection runs for that source by itself.
        after_sync = await refreshes.detect_after_sync(s, system(b), UUID(b["brand"]), UUID(source))
        assert after_sync is not None
        assert after_sync.unchanged == 2

    # A viewer reads proposals but does not detect or dismiss them.
    owner_id = await user_id_of(client, b["owner"])
    viewer, _ = await add_member(test_db, UUID(b["org"]), owner_id, "viewer")
    assert (await client.get(f"{base(b)}/page-refreshes", headers=auth(viewer))).status_code == 200
    refused = await client.post(f"{base(b)}/page-refreshes/detect", json={}, headers=auth(viewer))
    assert refused.status_code == 403
    # Another organization sees none of it.
    other = await brand(client)
    elsewhere = await client.get(
        f"{base(other)}/page-refreshes/{flights['id']}", headers=auth(other["owner"])
    )
    assert elsewhere.status_code == 404
    assert (
        await client.get(f"{base(other)}/page-refreshes", headers=auth(other["owner"]))
    ).json() == []


async def test_a_proposal_becomes_one_cited_refresh_opportunity(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    await page_rows(test_db, s3_store, b)
    flights, hotels = (await detect(client, b))["created"]
    owner = auth(b["owner"])

    made = await client.post(
        f"{base(b)}/page-refreshes/{flights['id']}/opportunity",
        json={"relevance": "0.90", "effort": 2},
        headers=owner,
    )
    assert made.status_code == 201, made.text
    opportunity = made.json()
    assert (opportunity["kind"], opportunity["page_refresh_signal_id"]) == (
        "refresh",
        flights["id"],
    )
    assert opportunity["trend_signal_id"] is None
    assert (opportunity["topic"], opportunity["description"]) == (
        "Refresh /flights",
        flights["evidence"],
    )
    assert len(opportunity["finding_ids"]) == 1
    assert opportunity["active_finding_grades"] == ["A"]
    used = (await client.get(f"{base(b)}/page-refreshes/{flights['id']}", headers=owner)).json()
    assert used["status"] == "used"
    async with tenant_session(system(b), test_db.app_maker) as s:
        cited = await s.scalar(
            select(ResearchSource).where(
                ResearchSource.page_refresh_signal_id == UUID(flights["id"])
            )
        )
        assert cited is not None
        assert (cited.kind, cited.max_grade, cited.excerpt) == (
            "page_refresh_signal",
            "A",
            flights["evidence"],
        )
    twice = await client.post(
        f"{base(b)}/page-refreshes/{flights['id']}/opportunity",
        json={"relevance": "0.5"},
        headers=owner,
    )
    assert twice.json()["code"] == "refresh_used"

    # Dismissed with a reason, once; a dismissed proposal makes no opportunity.
    dismissed = await client.post(
        f"{base(b)}/page-refreshes/{hotels['id']}/dismiss",
        json={"reason": "seasonal"},
        headers=owner,
    )
    assert (dismissed.json()["status"], dismissed.json()["status_reason"]) == (
        "dismissed",
        "seasonal",
    )
    refused = await client.post(
        f"{base(b)}/page-refreshes/{hotels['id']}/opportunity",
        json={"relevance": "0.5"},
        headers=owner,
    )
    assert refused.json()["code"] == "refresh_dismissed"

    # A second account reading the same page: its proposal for that page is refused while
    # the first one's opportunity is open.
    await page_rows(test_db, s3_store, b, account="https://www.example.com/")
    later = await detect(client, b)
    again = next(r for r in later["created"] if r["url"] == FLIGHTS)
    exists = await client.post(
        f"{base(b)}/page-refreshes/{again['id']}/opportunity",
        json={"relevance": "0.5"},
        headers=owner,
    )
    assert exists.status_code == 409
    assert exists.json()["detail"] == {"opportunity_id": opportunity["id"]}
    async with tenant_session(system(b), test_db.app_maker) as s:
        actions = set(
            await s.scalars(
                select(AuditEvent.action).where(AuditEvent.action.like("research.page_refresh%"))
            )
        )
    assert actions == {
        "research.page_refresh_dismissed",
        "research.page_refresh_used",
        refreshes.DETECTED,
    }
