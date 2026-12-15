"""Observed outcomes of paid campaign decisions (backlog 7.4.3, P7 exit criterion 3): once a
decision's days are over and the platform's numbers for them are settled, its outcome is
filled in from measurement, with its classification; missing numbers are unavailable with
the reason, never zero."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ads import outcomes
from mos.ads.models import AdDecision
from mos.audit.models import AuditEvent
from mos.connectors.sdk import SyncWindow
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.integrations import service as integrations
from mos.measurement.values import MetricValue
from mos.outbox.models import OutboxEvent
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_ad_campaigns import ZONE, launch
from tests.test_ad_decisions import decide, run
from tests.test_ad_launch import attempt, budget, drafted, launched, shown, system, twin
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def today() -> date:
    return datetime.now(ZoneInfo(ZONE)).date()


def noon(day: date) -> datetime:
    return datetime.combine(day, time(12), ZoneInfo(ZONE)).astimezone(UTC)


async def sync_until(
    t: Team,
    test_db: DbHandles,
    store: S3ObjectStore,
    account: dict[str, Any],
    first: date,
    day: date,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The twin's clock at noon on ``day``, and its spend read from ``first`` to then."""
    monkeypatch.setattr(twin(), "clock", lambda: noon(day))
    async with tenant_session(system(t), test_db.app_maker) as session:
        row = await integrations.get_account(session, UUID(t.brand), UUID(account["id"]))
        await integrations.sync(
            session,
            system(t),
            store,
            row,
            resource="campaign_spend",
            window=SyncWindow(first, day - timedelta(days=1)),
        )


async def judged(
    t: Team, test_db: DbHandles, account: dict[str, Any], day: date
) -> outcomes.Evaluated:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await outcomes.evaluate_due(session, system(t), UUID(account["id"]), now=noon(day))


async def decision_of(test_db: DbHandles, t: Team, decision_id: str) -> AdDecision:
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.get(AdDecision, UUID(decision_id))
        assert found is not None
        return found


async def test_a_launch_is_judged_once_its_days_are_over_and_settled(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db)
    expected = {"kpi_key": "cpc", "direction": "at_most", "target": "100000", "within_days": 7}
    account, c = await drafted(t, test_db, launch=launch(expected_outcome=expected))
    assert (await launched(t, c)).status_code == 200
    assert await attempt(t, test_db, s3_store, c) == "active"
    first = date.fromisoformat(c["first_day"])
    [d] = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")).json()
    assert d["evaluate_after"] == (first + timedelta(days=7)).isoformat()

    # Not before its days are over.
    assert await judged(t, test_db, account, first + timedelta(days=3)) == outcomes.Evaluated(0, 1)
    # Over, but the platform still revises its last days.
    await sync_until(t, test_db, s3_store, account, first, first + timedelta(days=8), monkeypatch)
    assert await judged(t, test_db, account, first + timedelta(days=8)) == outcomes.Evaluated(0, 1)
    assert (await decision_of(test_db, t, d["id"])).status == "executed"
    # Settled: judged from the registry's formula over its own seven days.
    settled = first + timedelta(days=11)
    await sync_until(t, test_db, s3_store, account, first, settled, monkeypatch)
    assert await judged(t, test_db, account, settled) == outcomes.Evaluated(1, 0)
    found = await decision_of(test_db, t, d["id"])
    assert found.status == "evaluated"
    observed = found.observed_outcome
    assert observed is not None
    after = observed["after"]
    assert (after["first_day"], after["last_day"]) == (
        first.isoformat(),
        (first + timedelta(days=6)).isoformat(),
    )
    assert (after["status"], after["classification"], after["days"]) == ("ok", "calculated", 7)
    assert after["days_reported"] == 7
    assert after["observation_ids"]
    assert Decimal(after["value"]) > 0
    assert (observed["met"], observed["classification"], observed["before"]) == (
        True,
        "calculated",
        None,
    )
    assert (observed["kpi_key"], observed["data_realm"]) == ("cpc", "demo")
    shown_d = (await t.call("viewer", "GET", f"/ad-decisions/{d['id']}")).json()
    assert shown_d["observed_outcome"] == observed
    # Judged once.
    assert await judged(t, test_db, account, settled + timedelta(days=1)) == outcomes.Evaluated(
        0, 0
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        kinds = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.entity_id == UUID(d["id"]))
                .order_by(AuditEvent.seq)
            )
        )
        assert kinds == [outcomes.EVALUATED]
        [event] = await session.scalars(
            select(OutboxEvent.data).where(
                OutboxEvent.entity_id == UUID(d["id"]),
                OutboxEvent.event_type == outcomes.EVALUATED,
            )
        )
        assert (event["met"], event["classification"]) == (True, "calculated")


async def test_missing_numbers_and_nothing_to_compare_are_unavailable_not_zero(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await budget(t, test_db, limit_minor=100_000_000)
    # A launch expecting a decrease has no days before it to compare with.
    expected = {"kpi_key": "cpc", "direction": "decrease", "change_percent": 10, "within_days": 3}
    account, c = await drafted(t, test_db, launch=launch(expected_outcome=expected))
    # Another is paused before it ever ran: the platform reports nothing for its days.
    other, paused = await drafted(t, test_db)
    for x in (c, paused):
        assert (await launched(t, x)).status_code == 200
        assert await attempt(t, test_db, s3_store, x) == "active"
    decided = await decide(
        t,
        await shown(t, paused),
        expected_outcome={
            "kpi_key": "cpc",
            "direction": "decrease",
            "change_percent": 10,
            "within_days": 2,
        },
    )
    assert decided.status_code == 201, decided.text
    assert await run(t, test_db, s3_store, decided.json()) == "executed"

    first = date.fromisoformat(c["first_day"])
    settled = first + timedelta(days=8)
    await sync_until(t, test_db, s3_store, account, first, settled, monkeypatch)
    assert await judged(t, test_db, account, settled) == outcomes.Evaluated(1, 0)
    [d] = (await t.call("viewer", "GET", f"/ad-campaigns/{c['id']}/decisions")).json()
    observed = d["observed_outcome"]
    assert observed["after"]["status"] == "ok"
    assert (observed["met"], observed["change_percent"], observed["classification"]) == (
        None,
        None,
        "unavailable",
    )
    assert observed["reason"] == "Before: no days before it"

    start = today()
    # Still waiting while the source may yet report the pause's days.
    assert await judged(t, test_db, other, start + timedelta(days=3)) == outcomes.Evaluated(0, 2)
    await sync_until(t, test_db, s3_store, other, start, settled, monkeypatch)
    # Judged; its launch's fourteen days are not over yet.
    assert await judged(t, test_db, other, settled) == outcomes.Evaluated(1, 1)
    found = await decision_of(test_db, t, decided.json()["id"])
    observed = found.observed_outcome
    assert observed is not None
    assert observed["after"]["status"] == "unavailable"
    assert observed["after"]["value"] is None
    assert observed["after"]["reason"]
    assert (observed["met"], observed["classification"]) == (None, "unavailable")


def value(v: str | None, status: str = "ok", reason: str | None = None) -> MetricValue:
    return MetricValue(
        kpi="cpc",
        version=1,
        status="ok" if status == "ok" else "unavailable",
        value=v,
        unit="currency",
        classification="calculated" if status == "ok" else "unavailable",
        reason=reason,
    )


def test_the_judgement_is_decimal_and_says_when_it_cannot_judge() -> None:
    down = {"direction": "decrease", "change_percent": 20}
    assert outcomes.judge(down, value("8.00"), value("10.00")) == {
        "met": True,
        "change_percent": "-20.00",
        "reason": None,
    }
    assert outcomes.judge(down, value("8.01"), value("10.00"))["met"] is False
    up = {"direction": "increase", "change_percent": 50}
    assert outcomes.judge(up, value("0.15"), value("0.10"))["met"] is True
    assert outcomes.judge(up, value("0.149"), value("0.10"))["met"] is False
    assert outcomes.judge(up, value("1"), value("0"))["reason"].startswith(
        "Before: the value was 0"
    )
    gone = outcomes.judge(down, value(None, "unavailable", "zero clicks"), value("1"))
    assert gone == {"met": None, "change_percent": None, "reason": "zero clicks"}
    most = {"direction": "at_most", "target": "12.50"}
    assert outcomes.judge(most, value("12.50"), None)["met"] is True
    assert outcomes.judge(most, value("12.51"), None)["met"] is False
    least = {"direction": "at_least", "target": "0.02"}
    assert outcomes.judge(least, value("0.019"), None)["met"] is False
