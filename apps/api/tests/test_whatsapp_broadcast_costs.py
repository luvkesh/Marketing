"""A broadcast's budget reservation settles to what Meta charged (backlog 6.6.2 part 3b):
while messages are open it counts what was charged so far plus the worst case of the open
ones, never less than what could still be charged; once every message is final it counts
what was charged, delivered messages without a confirmed rate keeping their worst case; the
ledger only ever lowers a committed reservation, never raises one again."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.api.whatsapp_broadcast_routes import _cost
from mos.audit.models import AuditEvent
from mos.budget import ledger, periods
from mos.budget.models import Budget
from mos.connectors.whatsapp_cloud import rates
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from mos.whatsapp import costs
from mos.whatsapp.models import BroadcastMessage, WhatsAppBroadcast
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org, submit
from tests.test_budget_reservations import (
    KEY,
    ads,
    budget,
    codes,
    holds,
    org,  # noqa: F401
    spend,
)
from tests.test_calendar import Team, team
from tests.test_whatsapp_broadcast_statuses import read, sent_to
from tests.test_whatsapp_broadcasts import shown, system

MARKETING = rates.CARD[("INR", "91")]["MARKETING"]
ZONES = ("UTC", "Asia/Kolkata", "America/Los_Angeles")
START = datetime(2027, 1, 1, tzinfo=UTC)


def money(amount: int, classification: str) -> dict[str, Any]:
    return {
        "amount_minor": amount,
        "currency": "INR",
        "classification": classification,
        "reason": None,
    }


def up(per_thousand: int) -> int:
    return -(-per_thousand // 1_000)


# --- what the messages can still cost in a window (pure) ------------------------------------


def message(**fields: Any) -> BroadcastMessage:
    values: dict[str, Any] = {"status": "sent", "delivery": None, "charge_per_thousand": None}
    return BroadcastMessage(**{**values, **fields})


def test_charged_so_far_is_unknown_until_meta_reports_on_a_message() -> None:
    """Missing is not zero: with every message still open, nothing has been measured."""
    row = WhatsAppBroadcast(currency="INR", reserved_minor=500)
    waiting = costs.Summary(0, 500, charged=0, unpriced=0, open=5, final=False)
    shown = _cost(row, waiting)
    assert shown is not None
    assert shown["charged"] == {
        "amount_minor": None,
        "currency": "INR",
        "classification": "unavailable",
        "reason": "Meta has not reported on these messages yet",
    }
    # Once Meta has reported (free or not delivered), zero is a real zero.
    done = _cost(row, costs.Summary(0, 0, charged=0, unpriced=0, open=0, final=True))
    assert done is not None
    assert done["charged"] == {"amount_minor": 0, "currency": "INR", "classification": "calculated"}


def test_each_message_is_charged_unpriced_open_or_costs_nothing() -> None:
    at = START
    cases = [
        (message(delivery="delivered", delivered_at=at, charge_per_thousand=MARKETING), "charged"),
        (message(delivery="read", delivered_at=at, charge_per_thousand=0), "charged"),
        # Delivered without a confirmed rate, or before Meta's pricing was read.
        (message(delivery="delivered", delivered_at=at, pricing_type="regular"), "unpriced"),
        (message(delivery="delivered", delivered_at=at), "unpriced"),
        (message(delivery="failed"), "none"),
        (message(status="failed"), "none"),
        (message(status="skipped"), "none"),
        (message(), "open"),
        (message(status="unknown"), "open"),
        (message(status="pending"), "open"),
    ]
    assert [costs.state_of(m, over=False) for m, _ in cases] == [s for _, s in cases]
    # Past the last reserved day, a message never reported on is no longer charged.
    lapsed = [costs.state_of(m, over=True) for m, _ in cases]
    assert lapsed == [s if s != "open" else "none" for _, s in cases]


def test_a_window_counts_what_was_delivered_in_it_and_every_open_message() -> None:
    jan, feb = (
        periods.Window(date(2027, 1, 1), date(2027, 2, 1)),
        periods.Window(date(2027, 2, 1), date(2027, 3, 1)),
    )
    late_jan = datetime(2027, 1, 31, 20, 0, tzinfo=UTC)  # 1 February in India
    found = [
        costs.Cost("charged", 1_500, late_jan),
        costs.Cost("unpriced", 2_000, START),
        costs.Cost("open", 700),
        costs.Cost("none"),
    ]
    assert costs.owed(found, jan, "UTC") == up(1_500 + 2_000 + 700)
    assert costs.owed(found, feb, "UTC") == up(700)
    assert costs.owed(found, jan, "Asia/Kolkata") == up(2_000 + 700)
    assert costs.owed(found, feb, "Asia/Kolkata") == up(1_500 + 700)
    # A worst case not known (the number was erased) leaves the window alone.
    assert costs.owed([*found, costs.Cost("open")], feb, "UTC") is None
    assert costs.owed([costs.Cost("charged", 0, START), costs.Cost("none")], jan, "UTC") == 0


@st.composite
def broadcasts(draw: st.DrawFn) -> tuple[list[int], list[tuple[str, int, int]]]:
    """Each message's worst case, and how it ends: charged at most its worst (with what it
    cost and its delivery day), unpriced (on a day), or nothing."""
    worst = draw(st.lists(st.integers(1, 200_000), min_size=1, max_size=12))
    ends = [
        (
            draw(st.sampled_from(("charged", "unpriced", "none"))),
            draw(st.integers(0, w)),
            draw(st.integers(0, 89)),
        )
        for w in worst
    ]
    return worst, ends


@settings(max_examples=150, deadline=None)
@given(
    broadcasts(),
    st.lists(st.booleans(), min_size=12, max_size=12),
    st.sampled_from(ZONES),
    st.sampled_from(("day", "week", "month", "total")),
)
def test_settling_never_counts_less_than_could_still_be_charged_nor_rises(
    found: tuple[list[int], list[tuple[str, int, int]]],
    reported: list[bool],
    zone: str,
    period: str,
) -> None:
    """Oracle: messages are reported on in any order. In every window, what is counted is
    never less than what the messages delivered there were charged (or could be, unpriced
    or open) and never more than the worst case held, and it never rises as more is known."""
    worst, ends = found
    first, end = date(2027, 1, 1), date(2027, 4, 1)
    windows = list(periods.overlapping(period, first, end, first, end))

    def at(day: int) -> datetime:
        return START + timedelta(days=day, hours=13)

    def known(done: set[int]) -> list[costs.Cost]:
        out = []
        for i, (w, (state, cost, day)) in enumerate(zip(worst, ends, strict=True)):
            if i not in done:
                out.append(costs.Cost("open", w))
            elif state == "charged":
                out.append(costs.Cost("charged", cost, at(day)))
            elif state == "unpriced":
                out.append(costs.Cost("unpriced", w, at(day)))
            else:
                out.append(costs.Cost("none"))
        return out

    order = [i for i, r in zip(range(len(worst)), reported, strict=False) if r]
    order += [i for i in range(len(worst)) if i not in order]
    counted = {w.start: up(sum(worst)) for w in windows}
    for n in range(len(order) + 1):
        done = set(order[:n])
        for w in windows:
            owed = costs.owed(known(done), w, zone)
            assert owed is not None
            # What the ledger keeps: never raised.
            counted[w.start] = min(counted[w.start], owed)
            could = 0
            for i, (state, cost, day) in enumerate(ends):
                in_window = w.start <= at(day).astimezone(ZoneInfo(zone)).date() < w.end
                if i not in done:
                    could += worst[i]  # open: may yet be delivered here at its worst
                elif state == "charged" and in_window:
                    could += cost
                elif state == "unpriced" and in_window:
                    could += worst[i]
            assert up(could) <= counted[w.start] <= up(sum(worst))
    # Once all are known, each window counts exactly what was charged and left unpriced.
    for w in windows:
        assert counted[w.start] == costs.owed(known(set(order)), w, zone)


# --- the ledger only lowers -----------------------------------------------------------------


async def test_the_ledger_only_ever_lowers_a_committed_reservation(
    test_db: DbHandles,
    org: Org,  # noqa: F811
) -> None:
    await budget(test_db, org, limit_minor=1_000)
    ran = await submit(test_db, org, ads(org, "s-1", spend(total=700)))
    waiting = await submit(test_db, org, ads(org, "s-2", spend(total=300)))
    ctx = org.ctx()
    token = execution.issue(KEY, ctx, ran.request, 300)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await execution.redeem(session, ctx, KEY, token)
    assert codes(await submit(test_db, org, ads(org, "s-3", spend(total=1)))) == ["budget_exceeded"]
    async with tenant_session(ctx, test_db.app_maker) as session:
        [(committed, _)] = await ledger.of_request_locked(session, ran.request.id)
        [(held, _)] = await ledger.of_request_locked(session, waiting.request.id)
        # A hold that has not run is not settled; an amount above what it counts neither.
        assert not await ledger.settle(session, held, 0)
        assert not await ledger.settle(session, committed, 700)
        assert await ledger.settle(session, committed, 200)
        assert not await ledger.settle(session, committed, 500)
        assert await ledger.settle(session, committed, -5)
        assert (committed.amount_minor, committed.settled_minor) == (700, 0)
    # 0 committed and 300 held: 700 is free again.
    assert (await submit(test_db, org, ads(org, "s-4", spend(total=700)))).request.decision == (
        "allow"
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        b = await session.scalar(select(Budget))
        assert b is not None
        w = periods.Window(date(2027, 1, 1), date(2027, 2, 1))
        use = (await ledger.use(session, b, [w], datetime.now(UTC)))[w.start]
        assert (use.committed_minor, use.held_minor, use.used_minor) == (0, 1_000, 1_000)
    # Raising it again, or changing what it held, is refused by the database.
    for sql in (
        "UPDATE budget_reservation SET settled_minor = 1 WHERE id = :id",
        "UPDATE budget_reservation SET amount_minor = 600 WHERE id = :id",
    ):
        with pytest.raises(DBAPIError):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(sql), {"id": committed.id})
    [row] = await holds(test_db, org, ran.request.id)
    assert (row.status, row.settled_minor) == ("committed", 0)


# --- a broadcast settles as Meta reports ----------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
def confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rates, "CONFIRMED_UNTIL", date(2099, 12, 31))


async def counted(t: Team, test_db: DbHandles, row: dict[str, Any]) -> list[int]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        found = await session.get(WhatsAppBroadcast, UUID(row["id"]))
        assert found is not None
        assert found.action_request_id is not None
        return [r.counted_minor for r in await ledger.of_request(session, found.action_request_id)]


async def org_get(t: Team, path: str) -> Any:
    r = await t.client.get(f"/api/v1/orgs/{t.org}{path}", headers=auth(t.subs["owner"]))
    assert r.status_code == 200, r.text
    return r.json()


async def used(t: Team) -> int:
    found = await org_get(t, "/budgets")
    [b] = [b for b in found if b["currency"] == "INR"]
    return int(b["current"]["used_minor"])


async def settled_audits(t: Team, test_db: DbHandles) -> list[dict[str, Any]]:
    async with tenant_session(system(t), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent).where(AuditEvent.action == costs.SETTLED).order_by(AuditEvent.seq)
        )
        return [dict(a.data) for a in rows]


async def test_a_broadcast_counts_what_was_charged_and_the_worst_of_what_is_open(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, confirmed: None
) -> None:
    # Delivered, delivered then read, read at once; not delivered; only sent so far.
    numbers = ["+919876500011", "+919876500018", "+919876500019", "+919876511111"]
    numbers.append("+919876503333")
    account, row = await sent_to(t, test_db, s3_store, numbers)
    held = (await shown(t, row))["reserved_minor"]
    assert held == up(5 * MARKETING)
    # Sent and nothing reported: all five are open, so nothing is lowered.
    assert await counted(t, test_db, row) == [held]
    assert await used(t) == held

    await read(t, account)
    # Three charged, one not delivered, one open at its worst.
    assert await counted(t, test_db, row) == [up(4 * MARKETING)]
    assert await used(t) == up(4 * MARKETING)
    [shown_row] = await org_get(t, f"/budgets/{await budget_id(t)}/reservations")
    assert (shown_row["amount_minor"], shown_row["settled_minor"]) == (held, up(4 * MARKETING))

    cost = (await shown(t, row))["cost"]
    assert cost == {
        "held": money(held, "estimated"),
        "charged": money(up(3 * MARKETING), "calculated"),
        "counted": money(up(4 * MARKETING), "estimated"),
        "final": False,
        "open": 1,
        "unpriced": 0,
    }
    # Another organization sees none of it.
    other = await team(t.client, test_db)
    assert (
        await other.call("owner", "GET", f"/whatsapp-broadcasts/{row['id']}")
    ).status_code == 404

    # The same statuses read again change nothing, and say nothing.
    await read(t, account)
    assert await counted(t, test_db, row) == [up(4 * MARKETING)]
    assert len(await settled_audits(t, test_db)) == 1

    # Once the last reserved day passed, the message never reported on costs nothing.
    later = datetime.now(UTC) + timedelta(days=40)
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await costs.sweep(session, system(t), UUID(account["id"]), later) == 1
        assert await costs.sweep(session, system(t), UUID(account["id"]), later) == 0
        found = await session.get(WhatsAppBroadcast, UUID(row["id"]))
        assert found is not None
        assert found.cost_final_at is not None
        summary = await costs.of_broadcast(session, found, later)
    assert await counted(t, test_db, row) == [up(3 * MARKETING)]
    assert await used(t) == up(3 * MARKETING)
    assert (summary.charged_minor, summary.most_minor, summary.final) == (
        up(3 * MARKETING),
        up(3 * MARKETING),
        True,
    )
    audits = await settled_audits(t, test_db)
    assert [(a["open"], a["final"], a["charged_minor"]) for a in audits] == [
        (1, False, up(3 * MARKETING)),
        (0, True, up(3 * MARKETING)),
    ]
    assert all("98765" not in str(a) for a in audits)


async def budget_id(t: Team) -> str:
    return str(next(b["id"] for b in await org_get(t, "/budgets") if b["currency"] == "INR"))


async def test_delivered_messages_without_a_confirmed_rate_keep_their_worst_case(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Today is past the confirmed rates: reserved at the margin, never priced.
    monkeypatch.setattr(rates, "CONFIRMED_UNTIL", date(2020, 12, 31))
    account, row = await sent_to(t, test_db, s3_store, ["+919876500041", "+919876521111"])
    held = (await shown(t, row))["reserved_minor"]
    worst = -(-MARKETING * 3 // 2)
    assert held == up(2 * worst)
    await read(t, account)
    shown_row = await shown(t, row)
    assert shown_row["delivery"]["unpriced"] == 1
    # The one not delivered costs nothing; the delivered one keeps its worst case.
    assert await counted(t, test_db, row) == [up(worst)]
    cost = (await shown(t, row))["cost"]
    assert cost["charged"] == {
        "amount_minor": None,
        "currency": "INR",
        "classification": "unavailable",
        "reason": "1 delivered without a confirmed rate",
    }
    assert cost["counted"] == money(up(worst), "estimated")
    async with tenant_session(system(t), test_db.app_maker) as session:
        later = datetime.now(UTC) + timedelta(days=40)
        await costs.sweep(session, system(t), UUID(account["id"]), later)
        found = await session.get(WhatsAppBroadcast, UUID(row["id"]))
        assert found is not None
        summary = await costs.of_broadcast(session, found, later)
    assert await counted(t, test_db, row) == [up(worst)]
    assert (summary.charged_minor, summary.most_minor, summary.unpriced, summary.final) == (
        None,
        up(worst),
        1,
        True,
    )
