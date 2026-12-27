"""A site change's page before and after it went live (backlog 6.3.2): the site's Search
Console and Analytics accounts, the page tracked once the change is verified, the days
before asked for, and two equal windows put side by side, never as a cause."""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.audit.models import AuditEvent
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.models import MetricObservation
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import SyncReport, SyncRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import IntegrationSyncWorkflow
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.website.models import SiteChange
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_outbox_relay import drain
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_site_changes import act, page_at
from tests.test_site_publishing import approved, ask, send, site_at

IST = ZoneInfo("Asia/Kolkata")

BACKFILL = "integration.backfill_requested"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def setup(t: Team) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A WordPress site with a Search Console property for its domain and an Analytics
    property, both simulated."""
    site = await site_at(t, f"wp-{uuid4().hex[:8]}")
    search = await connect(t, "simulated_search_console", site["domain"])
    traffic = await connect(t, "simulated_analytics", f"prop-{uuid4().hex[:8]}")
    return site, search, traffic


async def live_change(
    t: Team, test_db: DbHandles, store: S3ObjectStore, site: dict[str, Any]
) -> dict[str, Any]:
    about = await page_at(t, site, "/about")
    change = await approved(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    assert (await act(t, site, "marketer", change, "publish", ask())).status_code == 202
    assert await send(t, test_db, store, change["id"]) == "published"
    return await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{change['id']}", None)


async def account(t: Team, account_id: str) -> dict[str, Any]:
    r = await t.call("viewer", "GET", "/integrations")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = next(a for a in r.json() if a["id"] == account_id)
    return found


async def backfills(t: Team, test_db: DbHandles) -> list[OutboxEvent]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(OutboxEvent).where(OutboxEvent.event_type == BACKFILL).order_by(OutboxEvent.id)
        )
        return list(rows)


async def went_live(test_db: DbHandles, change_id: str, day: date, hour_utc: int = 9) -> None:
    """Moves a published change back in time. A published change never changes otherwise
    (its trigger refuses it), so the test skips triggers for this one statement."""
    when = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=hour_utc)
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            update(SiteChange).where(SiteChange.id == UUID(change_id)).values(verified_at=when)
        )


async def sync(t: Team, account_id: str, resource: str, start: date, end: date) -> None:
    await t.made(
        "owner",
        "POST",
        f"/integrations/{account_id}/sync",
        {"resource": resource, "window_start": start.isoformat(), "window_end": end.isoformat()},
    )


def by_kpi(found: dict[str, Any], account_id: str) -> dict[str, dict[str, Any]]:
    entry = next(a for a in found["accounts"] if a["account_id"] == account_id)
    return {v["kpi"]: v for v in entry["values"]}


@pytest.mark.integration
async def test_a_changes_page_before_and_after_it_went_live(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site, search, traffic = await setup(t)
    other_site = await connect(t, "simulated_search_console", "elsewhere.example")
    social = await connect(t, "simulated_social", f"demo-{uuid4().hex[:6]}")
    path = f"/sites/{site['id']}/page-accounts"

    # Only page numbers accounts that read the site's address can be linked.
    offered = await t.made("viewer", "GET", path, None)
    assert offered["accounts"] == []
    assert {c["id"] for c in offered["choices"]} == {search["id"], traffic["id"]}
    assert offered["max_accounts"] == 4
    linked = {"account_ids": [search["id"], traffic["id"]]}
    assert (await t.call("marketer", "PUT", path, linked)).status_code == 403
    for ids, expected in [
        ([social["id"]], (422, "no_page_reads")),
        ([other_site["id"]], (422, "account_does_not_cover_site")),
        ([str(uuid4()) for _ in range(5)], (422, "too_many_accounts")),
        ([str(uuid4())], (404, "not_found")),
    ]:
        assert problem(await t.call("owner", "PUT", path, {"account_ids": ids})) == expected
    # An assisted site is live: a simulated account reads demo sites only.
    blog = {"name": "Blog", "base_url": f"https://blog-{uuid4().hex[:6]}.example"}
    live = await t.made("owner", "POST", "/sites", blog)
    assert live["data_realm"] == "live"
    mixed = await t.call(
        "owner", "PUT", f"/sites/{live['id']}/page-accounts", {"account_ids": [search["id"]]}
    )
    assert problem(mixed) == (422, "realm_mismatch")
    done = await t.made("owner", "PUT", path, linked)
    assert [a["id"] for a in done["accounts"]] == [search["id"], traffic["id"]]
    async with tenant_session(system(t), test_db.app_maker) as session:
        audited = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "site.page_accounts_set")
            .order_by(AuditEvent.seq)
        )
        events = list(audited)
    assert [(e.entity_id, e.data["accounts"]) for e in events] == [
        (UUID(site["id"]), linked["account_ids"])
    ]
    # Nothing live yet, so nothing tracked and nothing asked for.
    assert await backfills(t, test_db) == []

    # A draft is not compared.
    about = await page_at(t, site, "/about")
    draft = await approved(t, site, page_ref=about["ref"], fields={"title": "Draft only"})
    shown = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{draft['id']}/numbers", None
    )
    assert (shown["reason"], shown["accounts"]) == (
        "Numbers are compared once the change is live.",
        [],
    )

    # Once live and verified, its page is read by both accounts and the days before are
    # asked for.
    change = await live_change(t, test_db, s3_store, site)
    url = change["url"]
    assert (await account(t, search["id"]))["tracked_urls"] == [url]
    assert (await account(t, traffic["id"]))["tracked_urls"] == [url]
    # The brand's day (the team's brand is in India): analytics days are the brand's days.
    today = datetime.now(IST).date()
    asked = await backfills(t, test_db)
    assert [(e.entity_id, e.data["resource"]) for e in asked] == [
        (UUID(search["id"]), "page_search"),
        (UUID(traffic["id"]), "page_traffic"),
    ]
    assert {(e.data["window_start"], e.data["window_end"]) for e in asked} == {
        ((today - timedelta(days=28)).isoformat(), (today - timedelta(days=1)).isoformat())
    }

    numbers = f"/sites/{site['id']}/changes/{change['id']}/numbers"
    now = await t.made("viewer", "GET", numbers, None)
    assert now["went_live_on"] == today.isoformat()
    assert now["before"] == {
        "start": (today - timedelta(days=28)).isoformat(),
        "end": (today - timedelta(days=1)).isoformat(),
    }
    assert now["after"]["end"] == (today + timedelta(days=28)).isoformat()
    assert "not evidence that the change caused it" in now["statement"]
    clicks = by_kpi(now, search["id"])["page_clicks"]
    assert clicks["before"]["reason"] == "Read for 0 of 28 days."
    last = today + timedelta(days=28)
    ends = f"The 28 days after it went live end on {last.day} {last:%b %Y}."
    assert clicks["after"]["reason"] == ends
    assert list(by_kpi(now, traffic["id"])) == [
        "landing_sessions",
        "landing_key_events",
        "landing_key_event_rate",
    ]

    # Forty days later (the change moved back in time), both windows can be read.
    day = today - timedelta(days=40)
    await went_live(test_db, change["id"], day)
    await sync(t, search["id"], "page_search", day - timedelta(days=28), day - timedelta(days=15))
    partly = await t.made("viewer", "GET", numbers, None)
    half = by_kpi(partly, search["id"])["page_clicks"]
    assert (half["before"]["reason"], half["before_days_read"]) == ("Read for 14 of 28 days.", 14)
    assert half["after"]["reason"] == "Read for 0 of 28 days."
    for account_id, resource in ((search["id"], "page_search"), (traffic["id"], "page_traffic")):
        await sync(t, account_id, resource, day - timedelta(days=28), day + timedelta(days=28))
    full = await t.made("viewer", "GET", numbers, None)
    assert full["went_live_on"] == day.isoformat()
    for account_id in (search["id"], traffic["id"]):
        for kpi, value in by_kpi(full, account_id).items():
            for side in ("before", "after"):
                got = value[side]
                assert got["status"] == "ok", (kpi, side, got["reason"])
                assert got["data_realm"] == "demo"
                assert value[f"{side}_days_read"] == 28
    # Live at 02:30 IST (21:00 UTC the day before): it went live on the brand's day, and the
    # windows are around that day.
    await went_live(test_db, change["id"], day - timedelta(days=1), hour_utc=21)
    late = await t.made("viewer", "GET", numbers, None)
    assert late["went_live_on"] == day.isoformat()
    assert late["before"]["end"] == (day - timedelta(days=1)).isoformat()
    assert late["after"]["start"] == (day + timedelta(days=1)).isoformat()
    await went_live(test_db, change["id"], day)
    search_numbers = by_kpi(full, search["id"])
    assert search_numbers["page_clicks"]["before"]["classification"] == "measured"
    assert search_numbers["page_ctr"]["after"]["classification"] == "calculated"
    assert search_numbers["page_clicks"]["before"]["period"] == [
        (day - timedelta(days=28)).isoformat(),
        (day - timedelta(days=1)).isoformat(),
    ]
    # The value is the sum of the page's stored days in the window, and nothing else.
    async with tenant_session(system(t), test_db.app_maker) as session:
        stored = await session.scalars(
            select(MetricObservation.value).where(
                MetricObservation.metric_key == "page_clicks",
                MetricObservation.entity_id == url,
                MetricObservation.period_start >= day - timedelta(days=28),
                MetricObservation.period_end <= day - timedelta(days=1),
            )
        )
        total = sum(int(v) for v in stored if v is not None)
    assert search_numbers["page_clicks"]["before"]["value"] == str(total)

    # Rolled back: the days after no longer show the change alone.
    rollback = await act(t, site, "marketer", change, "rollback", ask())
    assert rollback.status_code == 202, rollback.text
    assert await send(t, test_db, s3_store, rollback.json()["id"]) == "published"
    gone = await t.made("viewer", "GET", numbers, None)
    assert gone["reason"] == (
        "The change was rolled back, so the days after it went live do not show it alone."
    )


@pytest.mark.integration
async def test_an_account_linked_later_reads_the_recent_changes_pages(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    site, search, traffic = await setup(t)
    change = await live_change(t, test_db, s3_store, site)
    path = f"/sites/{site['id']}/page-accounts"
    shown = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{change['id']}/numbers", None
    )
    assert shown["reason"] == "No Search Console or Analytics account reads this site's pages."
    await t.made("owner", "PUT", path, {"account_ids": [search["id"]]})
    assert (await account(t, search["id"]))["tracked_urls"] == [change["url"]]
    assert len(await backfills(t, test_db)) == 1
    # Setting the same accounts again changes nothing; adding one reads the page for it only.
    await t.made("owner", "PUT", path, {"account_ids": [search["id"]]})
    await t.made("owner", "PUT", path, {"account_ids": [search["id"], traffic["id"]]})
    assert [e.entity_id for e in await backfills(t, test_db)] == [
        UUID(search["id"]),
        UUID(traffic["id"]),
    ]
    # An account that stops reading the page says so.
    await t.made("owner", "PUT", f"/integrations/{traffic['id']}/pages", {"urls": []})
    shown = await t.made(
        "viewer", "GET", f"/sites/{site['id']}/changes/{change['id']}/numbers", None
    )
    entry = next(a for a in shown["accounts"] if a["account_id"] == traffic["id"])
    assert entry["reason"] == "This account does not read this page (it reads at most 25 pages)."
    # Unlinking leaves the accounts as they are.
    await t.made("owner", "PUT", path, {"account_ids": []})
    assert (await t.made("viewer", "GET", path, None))["accounts"] == []
    # An archived site takes no accounts.
    await t.made("owner", "POST", f"/sites/{site['id']}/archive", {})
    archived = await t.call("owner", "PUT", path, {"account_ids": [search["id"]]})
    assert problem(archived) == (409, "site_archived")


@pytest.mark.integration
async def test_page_accounts_stay_in_their_organization(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore, t: Team
) -> None:
    site, search, _ = await setup(t)
    change = await live_change(t, test_db, s3_store, site)
    other = await team(client, test_db)
    own, own_search, _ = await setup(other)
    for method, suffix, body in [
        ("GET", "/page-accounts", None),
        ("PUT", "/page-accounts", {"account_ids": [own_search["id"]]}),
        ("GET", f"/changes/{change['id']}/numbers", None),
    ]:
        r = await other.call("owner", method, f"/sites/{site['id']}{suffix}", body)
        assert r.status_code == 404, (method, suffix, r.text)
    # Another organization's account cannot be linked to one's own site.
    r = await other.call(
        "owner", "PUT", f"/sites/{own['id']}/page-accounts", {"account_ids": [search["id"]]}
    )
    assert r.status_code == 404


# --- the backfill in the worker ----------------------------------------------------------------


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
async def test_the_relay_reads_the_days_before_in_the_worker(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    site, search, _ = await setup(t)
    await t.made(
        "owner", "PUT", f"/sites/{site['id']}/page-accounts", {"account_ids": [search["id"]]}
    )
    await drain(relay_maker)
    change = await live_change(t, test_db, s3_store, site)
    (event,) = await backfills(t, test_db)
    request = SyncRequest(
        org_id=UUID(t.org),
        brand_id=event.brand_id or uuid4(),
        account_id=event.entity_id,
        resource="page_search",
        window_start=date.fromisoformat(event.data["window_start"]),
        window_end=date.fromisoformat(event.data["window_end"]),
    )
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                IntegrationSyncWorkflow.run, f"{request.workflow_id}:backfill:{event.id}"
            )
            report: SyncReport = await asyncio.wait_for(handle.result(), timeout=60)
            assert report.written > 0
            # Delivered again, the same event starts nothing new.
            await relay.deliver(event)
    finally:
        await redis.aclose()
    async with tenant_session(system(t), test_db.app_maker) as session:
        days = await session.scalars(
            select(MetricObservation.period_start)
            .where(
                MetricObservation.metric_key == "page_clicks",
                MetricObservation.entity_id == change["url"],
            )
            .order_by(MetricObservation.period_start)
        )
        read = list(days)
    assert (read[0], read[-1], len(read)) == (request.window_start, request.window_end, 28)
