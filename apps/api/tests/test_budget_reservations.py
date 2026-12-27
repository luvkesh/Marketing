"""Reservations in the Action Gateway (backlog 7.1.2, P7 exit 1): a spend is held against
every budget that encloses it, in every window it touches, at the most it could cost
there; concurrent and random spends never take an enclosing hard budget past its limit;
holds are committed when the action runs and released when it fails, is rejected or its
approval expires."""

import asyncio
import itertools
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from mos.budget import exposure, ledger, periods
from mos.budget import service as budgets
from mos.budget.models import Budget, BudgetReservation
from mos.connectors.sdk import ExecutionResult
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import approvals, execution, service
from mos.governance.models import ActionRequest
from mos.iam.permissions import permissions_for
from tests.conftest import DbHandles
from tests.helpers import add_member, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, submit

KEY = Settings(environment="ci").execution_token_key
JAN = date(2027, 1, 1)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = await first_brand(client, owner, created["id"])
    return Org(owner, UUID(created["id"]), UUID(brand), await user_id_of(client, owner))


def spend(
    currency: str = "INR",
    first: date = JAN,
    days: int = 1,
    total: int = 1_000,
    per_day: int | None = None,
    per_month: int | None = None,
    zone: str = "Asia/Kolkata",
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "currency": currency,
        "first_day": first.isoformat(),
        "last_day": (first + timedelta(days=days - 1)).isoformat(),
        "time_zone": zone,
        "total_minor": total,
    }
    if per_day is not None:
        out["per_day_minor"] = per_day
    if per_month is not None:
        out["per_month_minor"] = per_month
    return out


def ads(o: Org, key: str, money: dict[str, Any], **fields: Any) -> service.ActionRequestIn:
    return service.ActionRequestIn(
        **{
            "brand_id": o.brand_id,
            "action_type": "ads.budget_change",
            "department": "paid_media",
            "channel": "meta_ads",
            "idempotency_key": key,
            "payload": {"campaign_ref": "c-1", "spend": money},
            **fields,
        }
    )


async def budget(test_db: DbHandles, o: Org, **fields: Any) -> Budget:
    values: dict[str, Any] = {
        "name": "Paid media",
        "period": "month",
        "starts_on": JAN,
        "limit_minor": 10_000,
        "currency": "INR",
        "time_zone": "Asia/Kolkata",
        **fields,
    }
    ctx = o.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await budgets.create(session, ctx, budgets.BudgetIn(**values))


async def holds(test_db: DbHandles, o: Org, request_id: UUID) -> list[BudgetReservation]:
    async with tenant_session(o.ctx(), test_db.app_maker) as session:
        return await ledger.of_request(session, request_id)


def codes(s: service.Submitted) -> list[str]:
    return [r["code"] for r in s.request.reasons]


# --- the most a spend can cost -------------------------------------------------------------


def test_googles_daily_budget_is_held_at_twice_a_day_and_30_4_times_a_month() -> None:
    # An average daily budget of INR 1,000 for all of January and February.
    daily = 100_000
    e = exposure.parse(
        {"spend": spend(days=59, total=59 * 2 * daily, per_day=2 * daily, per_month=3_040_000)}
    )
    month = periods.Window(JAN, date(2027, 2, 1))
    assert e.most_in(month, "Asia/Kolkata") == 3_040_000  # 30.4 x, not 31 x 2 x
    assert e.most_in(periods.Window(JAN, date(2027, 1, 2)), "Asia/Kolkata") == 200_000
    week = periods.Window(date(2027, 1, 4), date(2027, 1, 11))
    assert e.most_in(week, "Asia/Kolkata") == 1_400_000
    # Outside its days it costs nothing; a total caps everything.
    assert e.most_in(periods.Window(date(2027, 3, 1), date(2027, 4, 1)), "Asia/Kolkata") == 0
    capped = exposure.parse({"spend": spend(days=59, total=500_000, per_day=200_000)})
    assert capped.most_in(month, "Asia/Kolkata") == 500_000


def test_a_budget_in_another_time_zone_counts_the_days_the_real_offset_touches() -> None:
    # 31 Jan in Kolkata is 30 Jan 10:30 to 31 Jan 10:30 in Los Angeles, and 31 Jan 08:30 to
    # 1 Feb 08:30 in Kiritimati (UTC+14).
    e = exposure.parse({"spend": spend(first=date(2027, 1, 31), per_day=300, total=300)})
    feb = periods.Window(date(2027, 2, 1), date(2027, 3, 1))
    assert e.most_in(feb, "Asia/Kolkata") == 0
    assert e.most_in(feb, "America/Los_Angeles") == 0
    assert e.most_in(feb, "Pacific/Kiritimati") == 300

    # A day it straddles counts whole in both (a safe upper bound), a day it cannot touch
    # counts nothing.
    def day(d: int) -> periods.Window:
        return periods.Window(date(2027, 1, d), date(2027, 1, d) + timedelta(days=1))

    assert [e.most_in(day(d), "America/Los_Angeles") for d in (29, 30, 31)] == [0, 300, 300]
    assert [e.most_in(day(d), "Pacific/Kiritimati") for d in (30, 31)] == [0, 300]


def test_a_month_of_kolkata_days_is_held_in_no_other_month_of_a_los_angeles_budget() -> None:
    # 23 to 31 Dec in Kolkata all fall in December in Los Angeles: nothing in January.
    e = exposure.parse(
        {"spend": spend(first=date(2026, 12, 23), days=9, total=11_250, per_day=1_250)}
    )
    jan = periods.Window(date(2027, 1, 1), date(2027, 2, 1))
    dec = periods.Window(date(2026, 12, 1), date(2027, 1, 1))
    assert e.most_in(jan, "America/Los_Angeles") == 0
    assert e.most_in(dec, "America/Los_Angeles") == 11_250
    # Kiritimati is ahead: 31 Dec Kolkata runs into 1 Jan there.
    assert e.most_in(jan, "Pacific/Kiritimati") == 1_250


def test_days_touched_uses_the_real_offset() -> None:
    start, end = date(2026, 12, 22), date(2026, 12, 23)
    assert exposure.days_touched(start, end, "Asia/Kolkata", "Asia/Kolkata") == (start, end)
    # 22 Dec Kolkata is 21 Dec 18:30 to 22 Dec 18:30 UTC: 21 and 22 Dec, never 23 Dec.
    assert exposure.days_touched(start, end, "Asia/Kolkata", "UTC") == (date(2026, 12, 21), end)
    assert exposure.days_touched(start, end, "UTC", "Asia/Kolkata") == (
        start,
        date(2026, 12, 24),
    )
    # The same offset under another zone's name: the same day.
    assert exposure.days_touched(start, end, "Asia/Kolkata", "Asia/Colombo") == (start, end)


@pytest.mark.parametrize(
    ("money", "message"),
    [
        (None, "does not state"),
        ({**spend(), "currency": "inr"}, "currency"),
        ({**spend(), "total_minor": 0}, "total_minor"),
        ({**spend(), "total_minor": 1.5}, "total_minor"),
        ({**spend(), "total_minor": True}, "total_minor"),
        ({**spend(), "per_day_minor": -1}, "per_day_minor"),
        ({**spend(), "first_day": "2027-1-1"}, "first_day"),
        ({**spend(), "last_day": "2026-12-31"}, "before"),
        (spend(days=3 * 366 + 1), "three years"),
        ({**spend(), "time_zone": "Mars/Olympus"}, "time_zone"),
    ],
)
def test_a_spend_that_cannot_be_read_one_way_is_unreadable(
    money: dict[str, Any] | None, message: str
) -> None:
    with pytest.raises(exposure.UnreadableSpendError, match=message):
        exposure.parse({} if money is None else {"spend": money})


# --- the gateway's budget step -------------------------------------------------------------

pytestmark = pytest.mark.integration


async def test_a_spend_is_held_in_every_enclosing_budget_and_window(
    test_db: DbHandles, org: Org
) -> None:
    nothing = await submit(test_db, org, ads(org, "a-1", spend()))
    assert (nothing.request.decision, codes(nothing)) == ("deny", ["no_budget"])
    await budget(test_db, org, currency="USD")
    usd_only = await submit(test_db, org, ads(org, "a-2", spend()))
    assert codes(usd_only) == ["no_budget"]

    monthly = await budget(test_db, org)
    daily = await budget(
        test_db, org, brand_id=org.brand_id, channel="meta_ads", period="day", limit_minor=500
    )
    await budget(test_db, org, brand_id=org.brand_id, channel="google_ads")  # not this one
    # Five days at up to 400 a day, 1,200 in all, from 30 January.
    money = spend(first=date(2027, 1, 30), days=5, total=1_200, per_day=400)
    allowed = await submit(test_db, org, ads(org, "a-3", money))
    assert (allowed.request.decision, allowed.request.estimated_cost_minor) == ("allow", 1_200)
    assert allowed.request.currency == "INR"
    held = [
        (r.budget_id, r.window_start, r.amount_minor, r.status)
        for r in await holds(test_db, org, allowed.request.id)
    ]
    expected = sorted(
        [
            (monthly.id, date(2027, 1, 1), 800, "held"),
            (monthly.id, date(2027, 2, 1), 1_200, "held"),
            *((daily.id, date(2027, 1, 30) + timedelta(days=d), 400, "held") for d in range(5)),
        ],
        key=lambda h: (str(h[0]), h[1]),
    )
    assert sorted(held, key=lambda h: (str(h[0]), h[1])) == expected

    # The same request again is the first decision: nothing more is held.
    again = await submit(test_db, org, ads(org, "a-3", money))
    assert again.replayed
    assert len(await holds(test_db, org, allowed.request.id)) == 7

    # 400 of the daily 500 is held on 1 February: another 200 that day is refused, naming
    # the budget and the window; nothing is held for it.
    more = spend(first=date(2027, 2, 1), total=200)
    refused = await submit(test_db, org, ads(org, "a-4", more))
    assert (refused.request.decision, codes(refused)) == ("deny", ["budget_exceeded"])
    assert "has ₹1.00 of ₹5.00 left for 1 Feb 2027" in refused.request.reasons[0]["message"]
    assert await holds(test_db, org, refused.request.id) == []
    # 100 fits.
    fits = await submit(test_db, org, ads(org, "a-5", spend(first=date(2027, 2, 1), total=100)))
    assert fits.request.decision == "allow"


async def test_a_daily_budget_in_another_zone_holds_only_the_days_the_spend_touches(
    test_db: DbHandles, org: Org
) -> None:
    # A Kolkata day (21 Dec 18:30 to 22 Dec 18:30 UTC) touches 21 and 22 Dec of a UTC
    # budget, never 23 Dec: a full 23 Dec does not refuse it, and nothing is held there.
    daily = await budget(
        test_db,
        org,
        period="day",
        starts_on=date(2026, 12, 1),
        limit_minor=1_000,
        time_zone="UTC",
    )
    first = await submit(
        test_db, org, ads(org, "z-1", spend(first=date(2026, 12, 23), total=1_000, zone="UTC"))
    )
    assert first.request.decision == "allow"
    money = spend(first=date(2026, 12, 22), total=200)
    allowed = await submit(
        test_db, org, ads(org, "z-2", money, payload={"campaign_ref": "c-2", "spend": money})
    )
    assert allowed.request.decision == "allow", allowed.request.reasons
    held = sorted(
        (r.window_start, r.amount_minor)
        for r in await holds(test_db, org, allowed.request.id)
        if r.budget_id == daily.id
    )
    assert held == [(date(2026, 12, 21), 200), (date(2026, 12, 22), 200)]


async def test_a_stated_cost_must_be_the_most_it_can_cost(test_db: DbHandles, org: Org) -> None:
    await budget(test_db, org)
    unstated = await submit(test_db, org, ads(org, "s-1", None))  # type: ignore[arg-type]
    assert (unstated.request.decision, codes(unstated)) == ("deny", ["spend_unknown"])
    with pytest.raises(ProblemError) as wrong:
        await submit(
            test_db, org, ads(org, "s-2", spend(), estimated_cost_minor=10, currency="INR")
        )
    assert wrong.value.code == "validation_failed"


async def test_nothing_is_held_for_a_request_an_earlier_step_refuses(
    test_db: DbHandles, org: Org
) -> None:
    await budget(test_db, org)
    viewer = OrgContext(
        org.org_id, "user", org.owner_id, org.owner_id, "viewer", frozenset({"org.read"})
    )
    refused = await submit(test_db, org, ads(org, "p-1", spend()), ctx=viewer)
    assert refused.request.decision == "deny"
    assert codes(refused)[-1] != "budget_exceeded"
    assert await holds(test_db, org, refused.request.id) == []


async def test_a_soft_budget_is_passed_only_with_an_approval_and_a_rejection_frees_it(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    soft = await budget(test_db, org, limit_minor=1_000, hard=False)
    within = await submit(test_db, org, ads(org, "f-1", spend(total=600)))
    assert within.request.decision == "allow"
    over = await submit(test_db, org, ads(org, "f-2", spend(total=600)))
    assert (over.request.decision, codes(over)) == ("needs_approval", ["over_soft_budget"])
    rows = await holds(test_db, org, over.request.id)
    assert [(r.budget_id, r.amount_minor, r.over_soft) for r in rows] == [(soft.id, 600, True)]
    # Its hold waits as long as its approval, and a day more to run.
    assert rows[0].expires_at > datetime.now(UTC) + timedelta(hours=70)

    sub, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    admin_id = await user_id_of(client, sub)
    admin = OrgContext(org.org_id, "user", admin_id, admin_id, "admin", permissions_for("admin"))
    async with tenant_session(admin, test_db.app_maker) as session:
        pending = await approvals.for_request(session, over.request.id)
        assert pending is not None
        await approvals.decide(session, admin, pending.id, approve=False, comment="Not this month")
    released = await holds(test_db, org, over.request.id)
    assert [(r.status, r.release_reason) for r in released] == [("released", "rejected")]
    # Room again for 400.
    after = await submit(test_db, org, ads(org, "f-3", spend(total=400)))
    assert after.request.decision == "allow"


async def test_a_withdrawn_request_frees_its_hold_as_withdrawn_not_rejected(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    # tester-c #10: the asker turning their own request down is a withdrawal.
    await budget(test_db, org, limit_minor=1_000, hard=False)
    over = await submit(test_db, org, ads(org, "w-1", spend(total=1_200)))
    assert (over.request.decision, codes(over)) == ("needs_approval", ["over_soft_budget"])
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        pending = await approvals.for_request(session, over.request.id)
        assert pending is not None
        await approvals.decide(session, ctx, pending.id, approve=False, comment="Not needed")
    released = await holds(test_db, org, over.request.id)
    assert [(r.status, r.release_reason) for r in released] == [("released", "withdrawn")]


async def test_a_hold_is_committed_when_it_runs_and_released_when_the_platform_refuses(
    test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    await budget(test_db, org, limit_minor=1_000)
    ran = await submit(test_db, org, ads(org, "e-1", spend(total=700)))
    failed = await submit(test_db, org, ads(org, "e-2", spend(total=300)))
    ctx = org.ctx()
    for request, result in (
        (ran.request, ExecutionResult("succeeded", "ref-1", b"{}")),
        (failed.request, ExecutionResult("failed", None, b"{}", "budget too low")),
    ):
        token = execution.issue(KEY, ctx, request, 300)
        async with tenant_session(ctx, test_db.app_maker) as session:
            redeemed = await execution.redeem(session, ctx, KEY, token)
            assert {r.status for r in await ledger.of_request(session, request.id)} == {"committed"}
            await execution.record(session, ctx, s3_store, redeemed, result, None)
    assert [r.status for r in await holds(test_db, org, ran.request.id)] == ["committed"]
    assert [(r.status, r.release_reason) for r in await holds(test_db, org, failed.request.id)] == [
        ("released", "failed")
    ]
    # 700 is spent; 300 is free again.
    assert (await submit(test_db, org, ads(org, "e-3", spend(total=300)))).request.decision == (
        "allow"
    )
    assert codes(await submit(test_db, org, ads(org, "e-4", spend(total=1)))) == ["budget_exceeded"]


async def test_a_lapsed_hold_stops_the_action_and_frees_its_room(
    test_db: DbHandles, org: Org
) -> None:
    await budget(test_db, org, limit_minor=1_000)
    request = (await submit(test_db, org, ads(org, "l-1", spend(total=1_000)))).request
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await ledger.of_request(session, request.id)
        for r in rows:
            r.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    # It no longer counts, and it cannot run.
    assert (await submit(test_db, org, ads(org, "l-2", spend(total=1_000)))).request.decision == (
        "allow"
    )
    token = execution.issue(KEY, org.ctx(), request, 300)
    ctx = org.ctx()
    with pytest.raises(ProblemError) as stopped:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await execution.redeem(session, ctx, KEY, token)
    assert stopped.value.code == "budget_hold_expired"


# --- P7 exit 1: never past an enclosing hard budget ---------------------------------------


async def test_concurrent_spends_never_pass_a_hard_budget(test_db: DbHandles, org: Org) -> None:
    month = await budget(test_db, org, limit_minor=1_000)
    channel = await budget(
        test_db,
        org,
        brand_id=org.brand_id,
        channel="meta_ads",
        period="total",
        ends_on=date(2027, 12, 31),
        limit_minor=1_500,
    )

    async def one(n: int) -> str:
        s = await submit(test_db, org, ads(org, f"c-{n}", spend(first=JAN, total=100)))
        return s.request.decision

    decisions = await asyncio.gather(*(one(n) for n in range(25)))
    assert decisions.count("allow") == 10
    assert decisions.count("deny") == 15
    windows = {month.id: date(2027, 2, 1), channel.id: date(2028, 1, 1)}
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        for budget_id, end in windows.items():
            window = periods.Window(JAN, end)
            b = await session.get(Budget, budget_id)
            assert b is not None
            uses = await ledger.use(session, b, [window], datetime.now(UTC))
            assert uses[window.start].used_minor == 1_000


_currencies = (f"Q{a}{b}" for a, b in itertools.product("ABCDEFGHIJKLMNOPQRSTUVWXYZ", repeat=2))

scope_st = st.sampled_from(["org", "brand", "channel"])
period_st = st.sampled_from(["day", "week", "month", "quarter", "total"])
budget_st = st.tuples(scope_st, period_st, st.integers(1, 2_000), st.booleans())
spend_st = st.tuples(
    st.integers(0, 120),  # first day after 1 January
    st.integers(1, 60),  # days
    st.integers(1, 1_500),  # total
    st.one_of(st.none(), st.integers(1, 200)),  # per day
    st.sampled_from(["meta_ads", "google_ads"]),
    st.sampled_from(["Asia/Kolkata", "UTC"]),
)


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    st.lists(budget_st, min_size=1, max_size=4),
    st.lists(spend_st, min_size=1, max_size=10),
)
async def test_random_spends_never_pass_an_enclosing_hard_budget(
    test_db: DbHandles,
    org: Org,
    budget_specs: list[tuple[str, str, int, bool]],
    spend_specs: list[tuple[int, int, int, int | None, str, str]],
) -> None:
    # Each example has a currency of its own, so earlier examples' budgets never enclose it.
    currency = next(_currencies)
    made = []
    for scope, period, limit, hard in budget_specs:
        made.append(
            await budget(
                test_db,
                org,
                currency=currency,
                period=period,
                ends_on=date(2027, 6, 30) if period == "total" else None,
                limit_minor=limit,
                hard=hard,
                brand_id=None if scope == "org" else org.brand_id,
                channel="meta_ads" if scope == "channel" else None,
            )
        )
    requests: list[ActionRequest] = []
    for n, (offset, days, total, per_day, channel, zone) in enumerate(spend_specs):
        money = spend(currency, JAN + timedelta(days=offset), days, total, per_day, zone=zone)
        key = f"{currency}-{n}"
        s = await submit(test_db, org, ads(org, key, money, channel=channel))
        requests.append(s.request)

    now = datetime.now(UTC)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        for b in made:
            rows = list(
                await session.scalars(
                    select(BudgetReservation).where(
                        BudgetReservation.budget_id == b.id, ledger.counting(now)
                    )
                )
            )
            per_window: dict[date, int] = {}
            for r in rows:
                per_window[r.window_start] = per_window.get(r.window_start, 0) + r.amount_minor
            if b.hard:
                assert all(v <= b.limit_minor for v in per_window.values()), (b.period, per_window)
        # A refused spend holds nothing; one let by holds in every budget that encloses it.
        for req in requests:
            mine = await ledger.of_request(session, req.id)
            if req.decision == "deny":
                assert mine == []
                continue
            e = exposure.parse(req.payload)
            for b in await ledger.enclosing(
                session,
                brand_id=req.brand_id,
                channel=req.channel,
                campaign_id=None,
                exposure=e,
                lock=False,
            ):
                assert any(h.budget_id == b.id for h in mine), (b.period, req.payload)
