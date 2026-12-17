"""The Phase 7 exit criteria (DEVELOPMENT_ROADMAP.md, backlog 7.9.1), on the simulated Meta
Ads and Google Ads twins and first-party orders, end to end through the outbox relay,
Temporal and the connector worker:

1. concurrent reservations never take an enclosing budget past its limit: launches asked
   at once are held by the Action Gateway up to the limit and refused past it, the
   connector worker commits the holds of the campaigns it made and releases the hold of
   the one the platform refused, and the room freed is reserved again;
2. daily spend reconciliation: a spend discrepancy injected in the platform's report
   raises one alert (audited, on the event stream), and reading the day again raises none;
3. every ad decision has its rationale, data refs and expected outcome (refused without
   them), and its observed outcome is filled in from measurement after its window;
4. platform-reported conversions are never added across platforms (a registry rule every
   KPI version obeys, and the per-platform report has no total), while first-party
   orders count once by their key whichever way they arrive, and attribution names its
   model, window and limitations;
5. the emergency pause stops new actions first, in under five seconds at the gateway and
   at the connector worker, then pauses the platform's campaigns with ``ads.pause``,
   verified by reading them back.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.ads import outcomes, spend_checks
from mos.ads.models import AdDecision
from mos.audit.models import AuditEvent
from mos.budget.models import BudgetReservation
from mos.connectors.sdk import SyncWindow
from mos.core.config import Settings, get_settings
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations import service as integrations
from mos.measurement.registry import PLATFORM_REPORTED
from mos.orchestration import client as temporal
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import (
    AdCampaignRequest,
    AdDecisionRequest,
    AdOutcomesReport,
    AdOutcomesRequest,
    CampaignPauseReport,
    CampaignPauseRequest,
    ChangeReport,
    SpendCheckReport,
    SpendCheckRequest,
)
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import (
    AdCampaignWorkflow,
    AdDecisionWorkflow,
    AdOutcomesWorkflow,
    CampaignPauseWorkflow,
    SpendCheckWorkflow,
)
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests import test_attribution
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_ad_campaigns import body as draft_body
from tests.test_ad_campaigns import draft, ready
from tests.test_ad_campaigns import launch as launch_body
from tests.test_ad_decisions import decide
from tests.test_ad_launch import (
    _account,
    attempt,
    budget,
    drafted,
    holds,
    launched,
    requests_of,
    shown,
    system,
    twin,
)
from tests.test_ad_outcomes import noon
from tests.test_api_measurement import inr, obs, source, upload
from tests.test_calendar import Team, team
from tests.test_commerce_import import upload as import_csv
from tests.test_commerce_ingest import order, shop
from tests.test_outbox_relay import drain
from tests.test_publish_engine import TOKENS

LIMIT_SECONDS = 5.0
GOOGLE = "simulated_google_ads"


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@asynccontextmanager
async def running_twins(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
) -> AsyncIterator[Relay]:
    """The outbox relay, the orchestration worker and the connector worker."""
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    deps = Dependencies(maker=test_db.app_maker, store=s3_store, limiter=None, tokens=TOKENS)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, connectors:
            yield relay
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()


async def launch_done(temporal_client: Client, t: Team, c: dict[str, Any]) -> ChangeReport:
    request = AdCampaignRequest(org_id=UUID(t.org), campaign_id=UUID(c["id"]))
    handle = temporal_client.get_workflow_handle_for(AdCampaignWorkflow.run, request.workflow_id)
    report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
    return report


async def all_holds(test_db: DbHandles, t: Team) -> list[BudgetReservation]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return list(
            await session.scalars(select(BudgetReservation).order_by(BudgetReservation.created_at))
        )


def in_use(rows: list[BudgetReservation]) -> int:
    return sum(r.amount_minor for r in rows if r.status in ("held", "committed"))


async def read_spend(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    account: dict[str, Any],
    first: date,
    day: date,
    monkeypatch: pytest.MonkeyPatch,
) -> UUID:
    """The twin's clock at noon on ``day``, its spend read from ``first`` to the day before
    (as the daily sync does); the sync run's id."""
    monkeypatch.setattr(twin(), "clock", lambda: noon(day))
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        done = await integrations.sync(
            session,
            system(t),
            store,
            row,
            resource="campaign_spend",
            window=SyncWindow(first, day - timedelta(days=1)),
        )
    assert done.ingest is not None
    return done.ingest.run.id


async def spend_checked(
    temporal_client: Client, t: Team, account: dict[str, Any], run: UUID
) -> SpendCheckReport:
    request = SpendCheckRequest(
        org_id=UUID(t.org), integration_account_id=UUID(account["id"]), sync_run_id=run
    )
    handle = temporal_client.get_workflow_handle_for(SpendCheckWorkflow.run, request.workflow_id)
    report: SpendCheckReport = await asyncio.wait_for(handle.result(), timeout=60)
    return report


async def outcomes_done(
    temporal_client: Client, t: Team, account: dict[str, Any], run: UUID
) -> AdOutcomesReport:
    request = AdOutcomesRequest(
        org_id=UUID(t.org), integration_account_id=UUID(account["id"]), sync_run_id=run
    )
    handle = temporal_client.get_workflow_handle_for(AdOutcomesWorkflow.run, request.workflow_id)
    report: AdOutcomesReport = await asyncio.wait_for(handle.result(), timeout=60)
    return report


async def counted(test_db: DbHandles, t: Team, model: Any, kind: str) -> int:
    column = model.action if model is AuditEvent else model.event_type
    async with tenant_session(system(t), test_db.app_maker) as session:
        n = await session.scalar(select(func.count()).select_from(model).where(column == kind))
    return int(n or 0)


def codes(request: ActionRequest) -> set[str]:
    return {str(r["code"]) for r in request.reasons}


# --- P7 exit 1: budgets are never exceeded -----------------------------------------------------


@pytest.mark.temporal
async def test_p7_exit_concurrent_launches_never_pass_the_budget_and_holds_settle(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    metas = [(await drafted(t, test_db))[1] for _ in range(5)]
    google, refused_by_google = await drafted(
        t, test_db, GOOGLE, objective="DISPLAY", budget_kind="lifetime", budget_minor=500_000
    )
    most = metas[0]["most_minor"]
    small = refused_by_google["most_minor"]
    assert all(c["most_minor"] == most for c in metas)
    assert most > small + 1_000
    # A hard budget with room for three Meta launches and the Google one, not four Meta ones.
    limit = 3 * most + small + 1_000
    await budget(t, test_db, limit_minor=limit)
    await drain(relay_maker)

    # (1) Five launches asked at once: the gateway holds three and refuses two.
    answers = await asyncio.gather(*(launched(t, c) for c in metas))
    assert all(r.status_code == 200 for r in answers), [r.text for r in answers]
    queued = [c for c, r in zip(metas, answers, strict=True) if r.json()["status"] == "launching"]
    stopped = [c for c, r in zip(metas, answers, strict=True) if r.json()["status"] == "draft"]
    assert (len(queued), len(stopped)) == (3, 2)
    for c in stopped:
        [asked] = await requests_of(test_db, t, c)
        assert asked.decision == "deny"
        assert "budget_exceeded" in codes(asked)
        assert await holds(test_db, t, asked.id) == []
    assert in_use(await all_holds(test_db, t)) == 3 * most <= limit
    assert (await launched(t, refused_by_google)).json()["launch_state"] == "queued"
    assert in_use(await all_holds(test_db, t)) == 3 * most + small <= limit

    async with running_twins(t, temporal_client, settings, test_db, s3_store) as relay:
        assert await relay_batch(relay_maker, relay.deliver) >= 4
        for c in queued:
            assert (await launch_done(temporal_client, t, c)).status == "active"
        assert (await launch_done(temporal_client, t, refused_by_google)).status == "draft"

    # The worker committed the holds of the campaigns it made, each once...
    for c in queued:
        [asked] = await requests_of(test_db, t, c)
        [hold] = await holds(test_db, t, asked.id)
        after = await shown(t, c)
        assert (after["status"], hold.status, hold.amount_minor) == ("active", "committed", most)
        assert hold.campaign_ref == after["platform_ref"]
    # ...and released the hold of the one the platform refused.
    [asked] = await requests_of(test_db, t, refused_by_google)
    [hold] = await holds(test_db, t, asked.id)
    assert (hold.status, hold.release_reason) == ("released", "failed")
    assert twin(GOOGLE).made(google["account_ref"]) == 0
    assert in_use(await all_holds(test_db, t)) == 3 * most

    # The freed room is reserved again; a fourth Meta launch still does not fit.
    _, search = await drafted(
        t, test_db, GOOGLE, objective="SEARCH", budget_kind="lifetime", budget_minor=500_000
    )
    assert (await launched(t, search)).json()["launch_state"] == "queued"
    again = (await launched(t, await shown(t, stopped[0]))).json()
    assert again["status"] == "draft"
    assert "budget" in again["reason"]
    assert in_use(await all_holds(test_db, t)) == 3 * most + small <= limit


# --- P7 exit 2: an injected discrepancy raises one alert ---------------------------------------


@pytest.mark.temporal
async def test_p7_exit_an_injected_spend_discrepancy_raises_one_alert(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await shown(t, c)
    first = date.fromisoformat(c["first_day"])
    late = first + timedelta(days=1)
    # The platform reports ₹3,000 more for the second day than the campaign could spend.
    twin().discrepancy(account["account_ref"], c["platform_ref"], late, 300_000)
    await drain(relay_maker)

    async with running_twins(t, temporal_client, settings, test_db, s3_store) as relay:
        run = await read_spend(
            t, test_db, s3_store, account, first, first + timedelta(days=5), monkeypatch
        )
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        checked = await spend_checked(temporal_client, t, account, run)
        assert (checked.days, checked.alerted, checked.reached) == (5, 1, 0)
        # The next day's read checks the day again: no second alert.
        run = await read_spend(
            t, test_db, s3_store, account, first, first + timedelta(days=6), monkeypatch
        )
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        checked = await spend_checked(temporal_client, t, account, run)
        # (Only the days this read changed are checked again: the restated ones and the new.)
        assert checked.days >= 2
        assert checked.alerted == 0

    r = await t.call(
        "viewer", "GET", f"/spend-checks?integration_account_id={account['id']}&alerts=open"
    )
    assert r.status_code == 200, r.text
    [alert] = r.json()
    assert alert["day"] == late.isoformat()
    assert alert["over_minor"] > 0
    assert alert["over_minor"] == alert["reported_minor"] - alert["allowed_minor"]
    assert await counted(test_db, t, AuditEvent, spend_checks.DISCREPANCY) == 1
    assert await counted(test_db, t, OutboxEvent, spend_checks.DISCREPANCY) == 1


# --- P7 exit 3: every decision is a record, its outcome filled in after its window ------------


class _Settled(datetime):
    """``datetime`` whose ``now`` is a fixed moment: the outcomes engine judges at it."""

    at: datetime = datetime.now(UTC)

    @classmethod
    def now(cls, tz: Any = None) -> "_Settled":
        moment = cls.at.astimezone(tz) if tz is not None else cls.at.replace(tzinfo=None)
        return cls.fromtimestamp(moment.timestamp(), tz)


@pytest.mark.temporal
async def test_p7_exit_every_ad_decision_is_a_record_and_its_outcome_is_filled_in(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    # Without a rationale, data refs or an expected outcome, nothing is drafted or decided.
    account, adaptation = await ready(t, test_db)
    for missing in ("rationale", "data_refs", "expected_outcome"):
        bare = {k: v for k, v in launch_body().items() if k != missing}
        r = await draft(t, draft_body(account, adaptation, launch=bare))
        assert r.status_code == 422, (missing, r.text)
    expected = {"kpi_key": "cpc", "direction": "at_most", "target": "100000", "within_days": 7}
    judged_acct, judged = await drafted(t, test_db, launch=launch_body(expected_outcome=expected))
    paused_acct, paused = await drafted(t, test_db)
    for c in (judged, paused):
        assert (await launched(t, c)).status_code == 200
        assert await attempt(t, test_db, s3_store, c) == "active"
    paused = await shown(t, paused)
    for missing in ("rationale", "data_refs", "expected_outcome"):
        r = await t.call(
            "marketer",
            "POST",
            f"/ad-campaigns/{paused['id']}/decisions",
            {"kind": "pause", "version": paused["version"]}
            | {
                k: v
                for k, v in {
                    "rationale": "Clicks fell by half in three days.",
                    "data_refs": ["kpi:cpc"],
                    "expected_outcome": {
                        "kpi_key": "cpc",
                        "direction": "decrease",
                        "change_percent": 10,
                        "within_days": 2,
                    },
                }.items()
                if k != missing
            },
        )
        assert r.status_code == 422, (missing, r.text)
    await drain(relay_maker)
    decided = await decide(
        t,
        paused,
        expected_outcome={
            "kpi_key": "cpc",
            "direction": "decrease",
            "change_percent": 10,
            "within_days": 2,
        },
    )
    assert decided.status_code == 201, decided.text
    pause = decided.json()
    first = date.fromisoformat(judged["first_day"])
    settled = first + timedelta(days=11)
    monkeypatch.setattr(_Settled, "at", noon(settled))
    monkeypatch.setattr(outcomes, "datetime", _Settled)

    async with running_twins(t, temporal_client, settings, test_db, s3_store) as relay:
        # The pause runs through the gateway and the connector worker, read back paused.
        assert await relay_batch(relay_maker, relay.deliver) >= 1
        request = AdDecisionRequest(org_id=UUID(t.org), decision_id=UUID(pause["id"]))
        handle = temporal_client.get_workflow_handle_for(
            AdDecisionWorkflow.run, request.workflow_id
        )
        report: ChangeReport = await asyncio.wait_for(handle.result(), timeout=60)
        assert (report.status, report.attempts) == ("executed", 1)
        # Each account's spend is read once its days are settled; the relay starts AdOutcomes.
        runs = {
            "judged": await read_spend(
                t, test_db, s3_store, judged_acct, first, settled, monkeypatch
            ),
            "paused": await read_spend(
                t, test_db, s3_store, paused_acct, first, settled, monkeypatch
            ),
        }
        assert await relay_batch(relay_maker, relay.deliver) >= 2
        done = await outcomes_done(temporal_client, t, judged_acct, runs["judged"])
        assert (done.evaluated, done.waiting) == (1, 0)
        done = await outcomes_done(temporal_client, t, paused_acct, runs["paused"])
        # The pause is judged; its launch's fourteen days are not over yet.
        assert (done.evaluated, done.waiting) == (1, 1)

    listed: list[dict[str, Any]] = []
    for c in (judged, paused):
        r = await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")
        assert r.status_code == 200, r.text
        listed += r.json()
    assert sorted(d["kind"] for d in listed) == ["launch", "launch", "pause"]
    for d in listed:
        assert d["rationale"]
        assert d["data_refs"]
        assert d["expected_outcome"]["kpi_key"] == "cpc"
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = {
            str(d.id): d
            for d in await session.scalars(
                select(AdDecision).where(AdDecision.status == "evaluated")
            )
        }
    assert len(rows) == 2
    launched_d = next(d for d in listed if d["kind"] == "launch" and d["id"] in rows)
    observed = rows[launched_d["id"]].observed_outcome
    assert observed is not None
    # Filled in from measurement: the registry's formula over the campaign's own days.
    assert (observed["kpi_key"], observed["met"], observed["classification"]) == (
        "cpc",
        True,
        "calculated",
    )
    assert (observed["after"]["days"], observed["after"]["days_reported"]) == (7, 7)
    assert observed["after"]["observation_ids"]
    assert observed["data_realm"] == "demo"
    # The pause stopped the campaign before it ran: no numbers, so unavailable, never zero.
    observed = rows[pause["id"]].observed_outcome
    assert observed is not None
    assert observed["after"]["value"] is None
    assert observed["after"]["reason"]
    assert (observed["met"], observed["classification"]) == (None, "unavailable")
    assert await counted(test_db, t, AuditEvent, outcomes.EVALUATED) == 2


# --- P7 exit 4: no cross-platform conversion sums; first-party totals count once ---------------


def test_p7_exit_no_kpi_adds_platform_reported_conversions_across_platforms() -> None:
    assert {"conversions", "attributed_revenue"} <= PLATFORM_REPORTED
    test_attribution.test_no_kpi_version_adds_platform_reported_conversions_across_platforms()


@pytest.mark.integration
async def test_p7_exit_platform_numbers_stay_per_platform_and_first_party_counts_once(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    # Both ad platforms report conversions for the same days.
    for channel, conversions, revenue in (("meta_ads", 7, 70_000), ("google_ads", 5, 40_000)):
        src = await source(client, s.base, s.owner, name=f"{channel} export", channel=channel)
        r = await upload(
            client,
            s.base,
            s.owner,
            src["id"],
            [
                obs("conversions", conversions, date(2026, 12, 5)),
                inr("attributed_revenue", revenue, date(2026, 12, 5)),
            ],
        )
        assert r.status_code == 201, r.text
    found = await s.get("/attribution/platform-reported?start=2026-12-01&end=2026-12-31")
    assert [(p["channel"], p["label"]) for p in found["platforms"]] == [
        ("google_ads", "platform_reported"),
        ("meta_ads", "platform_reported"),
    ]
    assert "total" not in found
    r = await client.post(
        f"{s.base}/measurement/calculations",
        json={
            "kpi": "platform_conversions",
            "period_start": "2026-12-01",
            "period_end": "2026-12-31",
        },
        headers=auth(s.owner),
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "unavailable"
    assert "never added across platforms" in r.json()["reason"]

    # First-party orders: sent twice by the API and once more in a file, counted once by key.
    key = await s.issue()
    body = {
        "orders": [
            order(
                "P7-1",
                ordered_at="2026-12-10T10:00:00Z",
                value_minor=60_000,
                touchpoints=[{"occurred_at": "2026-12-10T09:00:00Z", "fbclid": "f-1"}],
            ),
            order(
                "P7-2",
                ordered_at="2026-12-11T10:00:00Z",
                value_minor=40_000,
                touchpoints=[{"occurred_at": "2026-12-11T09:00:00Z", "gclid": "g-1"}],
            ),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 2
    assert (await s.send(key, "orders", body)).json()["duplicate"] == 2
    csv = (
        "Order_ID,ordered_at,currency,value\n"
        "P7-1,2026-12-10T10:00:00Z,INR,600\n"
        "P7-3,2026-12-12T10:00:00Z,INR,250\n"
    )
    imported = await import_csv(s, csv)
    assert (imported["created"], imported["duplicate"]) == (1, 1), imported
    window = "start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"
    revenue = await s.get(f"/revenue?{window}")
    [inr_total] = revenue["by_currency"]
    assert (inr_total["orders"], inr_total["net_minor"]) == (3, 125_000)
    assert revenue["classification"] == "measured"

    # Attribution credits each first-party order once and names its model and window.
    last = await s.get(f"/attribution?model=last_touch&{window}")
    assert (last["status"], last["method"], last["lookback_days"]) == ("ok", "attribution@1", 30)
    assert last["orders"] == 3
    assert sorted((c["key"], c["credited_minor"]) for c in last["by_channel"]) == [
        ("google_ads", 40_000),
        ("meta_ads", 60_000),
    ]
    assert sum(c["credited_minor"] for c in last["unattributed"]) == 25_000
    assert any("not incremental" in line for line in last["limitations"])
    # Platform-reported conversions never enter the first-party totals (7 + 5 is nowhere).
    assert revenue["by_currency"][0]["net_minor"] != 110_000


# --- P7 exit 5: the emergency pause stops spend first ------------------------------------------


@pytest.mark.temporal
async def test_p7_exit_the_emergency_pause_stops_new_actions_first_then_the_platforms(
    t: Team,
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    meta, on_meta = await drafted(t, test_db)
    google, on_google = await drafted(t, test_db, GOOGLE, objective="SEARCH")
    for c in (on_meta, on_google):
        assert (await launched(t, c)).status_code == 200
        assert await attempt(t, test_db, s3_store, c) == "active"
    on_meta, on_google = await shown(t, on_meta), await shown(t, on_google)
    waiting_acct, waiting = await drafted(t, test_db)
    _, refused = await drafted(t, test_db)
    await drain(relay_maker)

    async with running_twins(t, temporal_client, settings, test_db, s3_store) as relay:
        # Decided before the pause, its launch waits in the outbox for the worker.
        assert (await launched(t, waiting)).json()["launch_state"] == "queued"
        started = monotonic()
        r = await t.client.post(
            f"/api/v1/orgs/{t.org}/governance/pauses",
            json={"scope_type": "org", "reason": "Spend runaway", "pause_platform": True},
            headers=auth(t.subs["owner"]),
        )
        assert r.status_code == 201, r.text
        pause = r.json()
        assert pause["pause_platform"] is True
        # At the gateway: the next spending action is refused.
        back = (await launched(t, refused)).json()
        at_gateway = monotonic() - started
        assert back["status"] == "draft"
        assert "paused at org scope" in back["reason"]
        # At the connector worker: the launch decided before the pause does not run.
        assert await relay_batch(relay_maker, relay.deliver) >= 2
        assert (await launch_done(temporal_client, t, waiting)).status == "draft"
        at_worker = monotonic() - started
        # Then the platform's campaigns are paused as the pause, each once.
        request = CampaignPauseRequest(org_id=UUID(t.org), pause_id=UUID(pause["id"]))
        handle = temporal_client.get_workflow_handle_for(
            CampaignPauseWorkflow.run, request.workflow_id
        )
        paused: CampaignPauseReport = await asyncio.wait_for(handle.result(), timeout=60)
        assert (paused.paused, paused.failed) == (2, 0)

    assert at_gateway < LIMIT_SECONDS
    assert at_worker < LIMIT_SECONDS
    assert "actions are paused at org scope" in (await shown(t, waiting))["reason"]
    assert twin().made(waiting_acct["account_ref"]) == 0
    # Verified by reading the platforms' campaigns back.
    for account, c, platform in (
        (meta, on_meta, "simulated_meta_ads"),
        (google, on_google, GOOGLE),
    ):
        acct = integrations.account_for(await _account(test_db, t, account))
        [read] = [x for x in await twin(platform).campaigns(acct) if x.ref == c["platform_ref"]]
        assert read.status == "paused"
        assert (await shown(t, c))["status"] == "paused"
    async with tenant_session(system(t), test_db.app_maker) as session:
        asked = list(
            await session.scalars(
                select(ActionRequest)
                .where(ActionRequest.action_type == "ads.pause")
                .order_by(ActionRequest.created_at, ActionRequest.id)
            )
        )
    assert len(asked) == 2
    assert all(
        (a.requester_type, a.requester_ref, a.decision) == ("pause", pause["id"], "allow")
        for a in asked
    )
    # Paused before their first day, they spend nothing on the days that follow.
    first = date.fromisoformat(on_meta["first_day"])
    monkeypatch.setattr(twin(), "clock", lambda: noon(first + timedelta(days=5)))
    assert twin().spent(meta["account_ref"], on_meta["platform_ref"]) == 0
