"""A hard budget reached by spend stops its campaigns (backlog 7.5.2): once what the ad
platforms reported in a hard budget's window reaches its limit, it is reached once per
window and version (audited, on the event stream), every active campaign under it is
paused as the budget itself (verified on the platform, which then spends nothing more),
and a campaign under it is not resumed until the budget is raised. A soft budget only
counts; campaigns outside the budget keep running."""

import re
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import budget_stops
from mos.ads.models import AdCampaign, BudgetStop
from mos.ads.pausing import PauseRound
from mos.audit.models import AuditEvent
from mos.budget import service as budgets
from mos.budget.models import Budget
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_decisions import decide, status_on_platform
from tests.test_ad_decisions import run as run_decision
from tests.test_ad_launch import (
    attempt,
    budget,
    drafted,
    launched,
    person,
    requests_of,
    shown,
    system,
    twin,
)
from tests.test_ad_outcomes import noon, sync_until
from tests.test_calendar import Team, problem, team
from tests.test_publish_engine import TOKENS
from tests.test_spend_checks import counted, org_call

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def live(
    t: Team, test_db: DbHandles, store: S3ObjectStore, platform: str = "simulated_meta_ads"
) -> tuple[dict[str, Any], dict[str, Any]]:
    fields = {"objective": "SEARCH"} if platform == "simulated_google_ads" else {}
    account, c = await drafted(t, test_db, platform, **fields)
    assert (await launched(t, c)).status_code == 200, c
    assert await attempt(t, test_db, store, c) == "active"
    return account, await shown(t, c)


async def reached(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    account: dict[str, Any],
    c: dict[str, Any],
    extra_minor: int,
    monkeypatch: pytest.MonkeyPatch,
) -> list[BudgetStop]:
    """The platform reports ``extra_minor`` more for the campaign's first day than it may
    spend; its spend is read the next day at noon, then the budgets are weighed."""
    first = date.fromisoformat(c["first_day"])
    twin(account["platform"]).discrepancy(
        account["account_ref"], c["platform_ref"], first, extra_minor
    )
    day = first + timedelta(days=1)
    await sync_until(t, test_db, store, account, first, day, monkeypatch)
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await budget_stops.check(session, system(t), UUID(account["id"]), now=noon(day))


async def stopped(
    t: Team, test_db: DbHandles, store: S3ObjectStore, stop: BudgetStop
) -> PauseRound:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await budget_stops.run(session, system(t), store, TOKENS, stop.id)


async def budget_named(t: Team, test_db: DbHandles, name: str) -> Budget:
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.scalar(select(Budget).where(Budget.name == name))
    assert found is not None
    return found


async def test_overdelivery_reaching_a_hard_budget_pauses_its_campaign_until_it_is_raised(
    t: Team,
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ₹36,000 in all: the campaign's 14 days at up to ₹2,500 a day are reserved in it.
    await budget(t, test_db, limit_minor=3_600_000)
    b = await budget_named(t, test_db, "Paid media")
    account, c = await live(t, test_db, s3_store)
    ref = c["platform_ref"]
    first = date.fromisoformat(c["first_day"])

    # The platform delivers ₹40,000 past the campaign's budget on its first day.
    [stop] = await reached(t, test_db, s3_store, account, c, 4_000_000, monkeypatch)
    assert (stop.budget_id, stop.budget_version, stop.limit_minor) == (b.id, 1, 3_600_000)
    assert stop.spent_minor > 4_000_000
    assert (stop.kind, stop.data_realm, stop.settled_at) == ("estimated", "demo", None)
    # Reading again reaches nothing new.
    async with tenant_session(system(t), test_db.app_maker) as session:
        again = await budget_stops.check(
            session, system(t), UUID(account["id"]), now=noon(first + timedelta(days=1))
        )
    assert again == []
    assert await counted(test_db, t, AuditEvent, budget_stops.REACHED) == 1
    assert await counted(test_db, t, OutboxEvent, budget_stops.REACHED) == 1

    done = await stopped(t, test_db, s3_store, stop)
    assert (done.paused, done.failed, done.pending) == (1, 0, 0)
    out = await shown(t, c)
    assert out["status"] == "paused"
    assert out["reason"].startswith("Paused: the hard budget Paid media is spent until")
    # Days and money as people read them, and what it takes to run again.
    said = r"spent until \d{1,2} [A-Z][a-z]{2} \d{4} \(₹[\d,]+\.\d\d of ₹36,000\.00\)\."
    assert re.search(said, out["reason"]), out["reason"]
    assert "INR" not in out["reason"]
    assert out["reason"].endswith("It stays paused until you resume it, once the budget is raised.")
    assert out["budget_stop"] == "holding"
    # A pause stored before reasons were worded for people (ISO day, "INR 1,234.56") reads
    # like a new one while its budget holds it: written again from the stop's numbers.
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(c["id"]))
        assert row is not None
        row.reason = (
            f"Paused: the hard budget Paid media is spent until {first.isoformat()} "
            "(INR 40,000.00 of INR 36,000.00). It stays paused until you resume it, once the "
            "budget is raised."
        )
    assert (await shown(t, c))["reason"] == out["reason"]
    # The campaign's history lists the pause no person decided, by the budget.
    r = await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/automatic-pauses")
    assert r.status_code == 200, r.text
    [auto] = r.json()
    assert (auto["by"], auto["name"], auto["status"]) == ("budget", "Paid media", "executed")
    assert auto["finished_at"] is not None
    assert await status_on_platform(test_db, t, account, ref) == "paused"
    [asked] = [r for r in await requests_of(test_db, t, c) if r.action_type == "ads.pause"]
    assert (asked.requester_type, asked.requester_ref) == ("budget", str(b.id))
    assert asked.decision == "allow"
    assert asked.idempotency_key == f"budget-stop:{stop.id}:{c['id']}:1"
    # Another round asks for nothing more, and the stop is settled once.
    assert (await stopped(t, test_db, s3_store, stop)).final
    assert await counted(test_db, t, AuditEvent, budget_stops.SETTLED) == 1
    assert len([r for r in await requests_of(test_db, t, c) if r.action_type == "ads.pause"]) == 1

    # It spends nothing after the day it was paused.
    later = first + timedelta(days=6)
    monkeypatch.setattr(twin(), "clock", lambda: noon(later))
    pause_day = first + timedelta(days=1)
    assert twin().spent(account["account_ref"], ref) == twin().spent(
        account["account_ref"], ref, before=pause_day + timedelta(days=1)
    )

    r = await org_call(t, "viewer", "GET", f"/budget-stops?open=true&brand_id={t.brand}")
    assert r.status_code == 200, r.text
    [shown_stop] = r.json()
    assert shown_stop["id"] == str(stop.id)
    assert (shown_stop["budget_name"], shown_stop["paused"], shown_stop["failed"]) == (
        "Paid media",
        1,
        0,
    )
    assert shown_stop["in_force"] is True
    assert shown_stop["settled_at"] is not None

    # A resume is refused while the budget is as it was reached.
    r = await decide(t, out, kind="resume")
    assert problem(r) == (409, "budget_reached"), r.text
    # The owner raises it: the campaign may resume, and the stop is no longer in force.
    owner = await person(t)
    async with tenant_session(owner, test_db.app_maker) as session:
        await budgets.change(
            session,
            owner,
            b.id,
            budgets.BudgetChange(version=1, limit_minor=10_000_000),
            may_loosen=lambda: None,
        )
    r = await org_call(t, "viewer", "GET", "/budget-stops?open=true")
    assert r.json() == []
    # Nothing resumes on its own: the campaign says the budget no longer holds it.
    lifted = await shown(t, c)
    assert (lifted["status"], lifted["budget_stop"]) == ("paused", "lifted")
    assert lifted["reason"].startswith("Paused when the hard budget Paid media was spent.")
    assert "you can resume it now" in lifted["reason"]
    r = await decide(t, lifted, kind="resume")
    assert r.status_code == 201, r.text
    assert await run_decision(t, test_db, s3_store, r.json()) == "executed"
    assert (await shown(t, c))["status"] == "active"


async def test_a_resume_decided_before_the_budget_is_reached_fails_when_it_runs(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db, limit_minor=3_600_000)
    account, c = await live(t, test_db, s3_store)
    paused = (await decide(t, c)).json()
    assert await run_decision(t, test_db, s3_store, paused) == "executed"
    queued = (await decide(t, await shown(t, c), kind="resume")).json()
    assert queued["status"] == "requested"
    [stop] = await reached(t, test_db, s3_store, account, c, 4_000_000, monkeypatch)
    # Nothing active under it: nothing to pause.
    done = await stopped(t, test_db, s3_store, stop)
    assert (done.paused, done.failed, done.pending) == (0, 0, 0)
    assert await run_decision(t, test_db, s3_store, queued) == "failed"
    out = (await t.call("viewer", "GET", f"/ad-decisions/{queued['id']}")).json()
    assert out["reason"].startswith("The hard budget Paid media is spent until")
    assert (await shown(t, c))["status"] == "paused"


async def test_a_reached_budget_pauses_only_the_campaigns_under_it(
    t: Team,
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A soft budget for everything, and a hard one for Meta: two campaigns fill it.
    await budget(t, test_db, name="All paid", hard=False, limit_minor=100_000_000)
    await budget(t, test_db, name="Meta", channel="meta_ads", limit_minor=7_100_000)
    account, c = await live(t, test_db, s3_store)
    other_account, other = await live(t, test_db, s3_store)
    _, google = await live(t, test_db, s3_store, "simulated_google_ads")

    [stop] = await reached(t, test_db, s3_store, account, c, 7_100_000, monkeypatch)
    assert stop.budget_id == (await budget_named(t, test_db, "Meta")).id
    done = await stopped(t, test_db, s3_store, stop)
    assert (done.paused, done.failed, done.pending) == (2, 0, 0)
    assert (await shown(t, c))["status"] == "paused"
    assert (await shown(t, other))["status"] == "paused"
    assert await status_on_platform(test_db, t, other_account, other["platform_ref"]) == "paused"
    # Google's campaign is not under the Meta budget, and a soft budget never stops one.
    assert (await shown(t, google))["status"] == "active"
    assert [r for r in await requests_of(test_db, t, google) if r.action_type == "ads.pause"] == []

    r = await org_call(t, "viewer", "GET", f"/budget-stops?budget_id={stop.budget_id}")
    assert [s["id"] for s in r.json()] == [str(stop.id)]
    # Another organization sees none of it.
    elsewhere = await team(client, test_db)
    r = await org_call(elsewhere, "owner", "GET", f"/budget-stops?budget_id={stop.budget_id}")
    assert (r.status_code, r.json()) == (200, [])


async def test_a_soft_budget_reached_by_spend_stops_nothing(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db, hard=False, limit_minor=3_600_000)
    account, c = await live(t, test_db, s3_store)
    assert await reached(t, test_db, s3_store, account, c, 4_000_000, monkeypatch) == []
    assert (await shown(t, c))["status"] == "active"


def test_a_campaign_is_under_a_budget_by_its_scope_and_days() -> None:
    b = Budget(
        currency="INR", brand_id=UUID(int=1), channel="meta_ads", campaign_id=None, version=1
    )
    c = AdCampaign(
        currency="INR",
        brand_id=UUID(int=1),
        channel="meta_ads",
        campaign_id=None,
        first_day=date(2090, 1, 10),
        last_day=date(2090, 1, 20),
    )
    assert budget_stops.under(b, c)
    assert not budget_stops.under(b, AdCampaign(**{**_fields(c), "currency": "USD"}))
    assert not budget_stops.under(b, AdCampaign(**{**_fields(c), "channel": "google_ads"}))
    assert not budget_stops.under(b, AdCampaign(**{**_fields(c), "brand_id": UUID(int=2)}))
    # A day's slack either way: another time zone's window may still hold its days.
    assert budget_stops.may_spend_in(c, date(2090, 1, 21), date(2090, 2, 1))
    assert not budget_stops.may_spend_in(c, date(2090, 1, 22), date(2090, 2, 1))
    assert budget_stops.may_spend_in(c, date(2090, 1, 1), date(2090, 1, 10))
    assert not budget_stops.may_spend_in(c, date(2090, 1, 1), date(2090, 1, 9))


def _fields(c: AdCampaign) -> dict[str, Any]:
    keys = ("currency", "brand_id", "channel", "campaign_id", "first_day", "last_day")
    return {k: getattr(c, k) for k in keys}
