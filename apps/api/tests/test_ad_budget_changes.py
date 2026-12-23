"""Changing a running paid campaign's budget as a decision (backlog 7.4.3): the new budget's
reservation replaces what the launch held for the days left, so a raise holds only what it
adds and a cut frees room once the platform says it ran; a raise past a hard budget is
refused and the campaign keeps its budget; a lost answer is read before anything is sent
again; a hold that lapsed fails the decision; nothing changes while the platform learns."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import decisions
from mos.ads.models import AdCampaign
from mos.budget import ledger, usage
from mos.budget.models import Budget
from mos.connectors.sdk import AdBudget, ApprovedAction, ExecutionResult, TransientError
from mos.connectors.simulated.ads import _SimulatedAds
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionExecution
from mos.integrations import service as integrations
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_decisions import decide, run, running
from tests.test_ad_launch import (
    attempt,
    audit_kinds,
    budget,
    drafted,
    holds,
    launched,
    requests_of,
    shown,
    system,
    twin,
)
from tests.test_calendar import Team, problem, team

pytestmark = pytest.mark.integration

# Meta may spend 25% over a daily budget on a day.
META_DAY = 5, 4


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_a_change_is_sized_in_percent_rounded_up() -> None:
    assert decisions.change_percent(200_000, 300_000) == 50
    assert decisions.change_percent(300, 301) == 1
    assert decisions.change_percent(3, 1) == 67


async def learned(t: Team, test_db: DbHandles, c: dict[str, Any]) -> dict[str, Any]:
    """The platform's learning period is over."""
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await session.get(AdCampaign, UUID(c["id"]))
        assert row is not None
        row.learning_until = datetime.now(UTC) - timedelta(minutes=1)
    return await shown(t, c)


async def used(t: Team, test_db: DbHandles) -> int:
    async with tenant_session(system(t), test_db.app_maker) as session:
        [b] = await session.scalars(select(Budget))
        found = (await usage.current(session, [b]))[b.id]
        assert found is not None
        return found.used_minor


async def on_platform(t: Team, test_db: DbHandles, account: dict[str, Any], ref: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        acct = integrations.account_for(row)
    [found] = [x for x in await twin().campaigns(acct) if x.ref == ref]
    return found


def day(c: dict[str, Any], key: str = "first_day") -> date:
    return date.fromisoformat(c[key])


async def test_a_raise_holds_what_it_adds_and_is_read_back(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    launch_most = 250_000 * 14
    assert await used(t, test_db) == launch_most
    # Nothing but a pause or a resume while the platform learns.
    early = await decide(t, c, kind="budget_change", budget_minor=300_000)
    assert problem(early) == (409, "learning_period")
    c = await learned(t, test_db, c)

    r = await decide(t, c, kind="budget_change", budget_minor=300_000)
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["kind"], d["status"], d["change"]) == (
        "budget_change",
        "requested",
        {"budget_kind": "daily", "previous_minor": 200_000, "budget_minor": 300_000},
    )
    _, asked = await requests_of(test_db, t, c)
    first = day(c)  # it has not started: the change applies from its first day
    assert asked.action_type == "ads.budget_change"
    assert asked.payload["budget"] == {
        "kind": "daily",
        "amount_minor": 300_000,
        "previous_minor": 200_000,
        "change_percent": 50,
    }
    assert (asked.payload["first_day"], asked.payload["last_day"]) == (
        c["first_day"],
        c["last_day"],
    )
    spend = asked.payload["spend"]
    new_most = 375_000 * 14
    assert (spend["total_minor"], spend["replaces_from"], spend.get("run_by")) == (
        new_most,
        first.isoformat(),
        None,
    )
    # The first day counts once, at the larger (new) budget: the launch counts no day of it.
    assert await used(t, test_db) == new_most

    assert await run(t, test_db, s3_store, d) == "executed"
    after = await shown(t, c)
    assert (after["budget_minor"], after["version"]) == (300_000, c["version"] + 1)
    read = await on_platform(t, test_db, account, c["platform_ref"])
    assert read.budget == AdBudget("daily", 300_000)
    assert read.spend_cap_minor == new_most
    [hold] = await holds(test_db, t, asked.id)
    assert (hold.status, hold.applied_at is not None, hold.campaign_ref) == (
        "committed",
        True,
        c["platform_ref"],
    )
    assert await used(t, test_db) == new_most
    assert "ads.campaign.budget_changed" in await audit_kinds(test_db, t, c["id"])
    assert (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()["status"] == (
        "executed"
    )


async def test_a_raise_past_a_hard_budget_is_refused_and_a_cut_frees_room_once_it_ran(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db, limit_minor=3_600_000)
    account, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)

    raised = (await decide(t, c, kind="budget_change", budget_minor=300_000)).json()
    assert raised["status"] == "rejected"
    assert raised["reason"].startswith("Your controls stopped it: the hard budget “Paid media” has")
    assert (await shown(t, c))["budget_minor"] == 200_000
    assert await used(t, test_db) == 3_500_000

    cut = (await decide(t, c, kind="budget_change", budget_minor=100_000)).json()
    assert cut["status"] == "requested"
    # It may not run: the launch still counts in full.
    assert await used(t, test_db) == 3_500_000
    *_, asked = await requests_of(test_db, t, c)
    # It has not started: the cut replaces the launch from its first day, if it runs first.
    first = day(c).isoformat()
    assert (asked.payload["spend"]["replaces_from"], asked.payload["spend"]["run_by"]) == (
        first,
        first,
    )
    assert await run(t, test_db, s3_store, cut) == "executed"
    assert await used(t, test_db) == 125_000 * 14
    read = await on_platform(t, test_db, account, c["platform_ref"])
    assert read.budget == AdBudget("daily", 100_000)


async def test_a_new_total_budget_replaces_the_old_one_from_the_first_day(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await budget(t, test_db)
    account, c = await drafted(t, test_db, budget_kind="lifetime", budget_minor=2_000_000)
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    c = await learned(t, test_db, await shown(t, c))
    d = (await decide(t, c, kind="budget_change", budget_minor=1_500_000)).json()
    _, asked = await requests_of(test_db, t, c)
    spend = asked.payload["spend"]
    assert (spend["first_day"], spend["replaces_from"], spend["total_minor"]) == (
        c["first_day"],
        c["first_day"],
        1_500_000,
    )
    assert await used(t, test_db) == 2_000_000
    assert await run(t, test_db, s3_store, d) == "executed"
    assert await used(t, test_db) == 1_500_000
    read = await on_platform(t, test_db, account, c["platform_ref"])
    assert (read.budget, read.spend_cap_minor) == (AdBudget("lifetime", 1_500_000), 1_500_000)


def losing(monkeypatch: pytest.MonkeyPatch, *, after_sending: bool) -> list[str]:
    """The twin loses the first budget change's answer, after or before it changed it."""
    sim: _SimulatedAds = twin()
    real = sim.execute
    sent: list[str] = []

    async def lose_once(platform_account: Any, action: ApprovedAction) -> ExecutionResult:
        if action.action_type != "ads.budget_change":
            return await real(platform_account, action)
        first = not sent
        if first and not after_sending:
            sent.append("lost before")
            raise TransientError("simulated timeout before the budget changed")
        sent.append(action.action_type)
        done = await real(platform_account, action)
        if first:
            raise TransientError("simulated timeout after the budget changed")
        return done

    monkeypatch.setattr(sim, "execute", lose_once)
    return sent


async def test_a_lost_answer_is_read_before_anything_is_sent_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    _, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)
    sent = losing(monkeypatch, after_sending=True)
    d = (await decide(t, c, kind="budget_change", budget_minor=300_000)).json()
    assert await run(t, test_db, s3_store, d) == "requested"
    lost = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert lost["reason"].startswith("Outcome unknown")
    # Read back with the new budget: settled, not asked again, its hold kept once.
    assert await run(t, test_db, s3_store, d) == "executed"
    assert sent == ["ads.budget_change"]
    after = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert (after["requests"], after["attempts"]) == (1, 1)
    _, asked = await requests_of(test_db, t, c)
    [hold] = await holds(test_db, t, asked.id)
    assert (hold.status, hold.applied_at is not None) == ("committed", True)
    async with tenant_session(system(t), test_db.app_maker) as session:
        [ex] = await session.scalars(
            select(ActionExecution).where(ActionExecution.action_request_id == asked.id)
        )
        assert (ex.status, ex.verified) == ("succeeded", True)
    assert (await shown(t, c))["budget_minor"] == 300_000
    assert await used(t, test_db) == 375_000 * 14


async def test_a_change_lost_before_it_ran_frees_its_hold_and_asks_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    account, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)
    sent = losing(monkeypatch, after_sending=False)
    d = (await decide(t, c, kind="budget_change", budget_minor=300_000)).json()
    assert await run(t, test_db, s3_store, d) == "requested"
    assert await run(t, test_db, s3_store, d) == "executed"
    assert sent == ["lost before", "ads.budget_change"]
    after = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert (after["requests"], after["attempts"]) == (2, 2)
    _, first, second = await requests_of(test_db, t, c)
    assert [(h.status, h.release_reason) for h in await holds(test_db, t, first.id)] == [
        ("released", "failed")
    ]
    assert [h.status for h in await holds(test_db, t, second.id)] == ["committed"]
    assert await used(t, test_db) == 375_000 * 14
    read = await on_platform(t, test_db, account, c["platform_ref"])
    assert read.budget == AdBudget("daily", 300_000)


async def test_a_lapsed_hold_fails_the_change_and_odd_changes_are_refused(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    _, draft = await drafted(t, test_db)
    assert problem(await decide(t, draft, kind="budget_change", budget_minor=300_000)) == (
        409,
        "not_running",
    )
    _, c = await running(t, test_db, s3_store)
    c = await learned(t, test_db, c)
    assert problem(await decide(t, c, kind="budget_change", budget_minor=200_000)) == (
        422,
        "budget_unchanged",
    )
    assert problem(await decide(t, c, kind="budget_change")) == (422, "validation_failed")
    assert problem(await decide(t, c, kind="pause", budget_minor=1)) == (422, "validation_failed")

    # Midnight passed in the account's time zone before it ran: its hold has lapsed.
    d = (await decide(t, c, kind="budget_change", budget_minor=300_000)).json()
    monkeypatch.setattr(ledger, "late", lambda r, now: r.replaces_from is not None)
    assert await run(t, test_db, s3_store, d) == "failed"
    out = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert out["reason"].startswith("Its budget hold lapsed before it ran")
    assert (await shown(t, c))["budget_minor"] == 200_000
