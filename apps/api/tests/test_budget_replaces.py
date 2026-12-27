"""A budget change replaces a campaign's earlier reservations from a day (backlog 7.4.3,
P7 exit 1): the ledger never counts the old budget and the new one for the same days;
until the platform says a change ran it counts the larger of the change running and not;
a change that keeps a day of the earlier reservations runs before the day they stop
counting; random launches, changes, runs and failures never take a hard budget past its
limit."""

import dataclasses
import itertools
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from mos.budget import exposure, ledger, periods, usage
from mos.budget.models import Budget, BudgetReservation
from mos.connectors.sdk import ExecutionResult
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, submit
from tests.test_budget_reservations import JAN, KEY, ads, budget, codes, spend

IST = "Asia/Kolkata"
MONTH = periods.Window(JAN, date(2027, 2, 1))


def day(n: int) -> date:
    """The n-th of January 2027."""
    return date(2027, 1, n)


def daily(first: date, last: date, per_day: int, replaces: date | None = None) -> dict[str, Any]:
    out = spend(first=first, days=(last - first).days + 1, per_day=per_day)
    out["total_minor"] = per_day * ((last - first).days + 1)
    if replaces is not None:
        out["replaces_from"] = replaces.isoformat()
    return out


def entry(
    money: dict[str, Any], status: str = "committed", applied: bool = True, seq: int = 0
) -> ledger.Entry:
    e = exposure.parse({"spend": money})
    return ledger.Entry(seq, status, applied, e.most_in(MONTH, IST), e, e.replaces_from)


def counted(*rows: ledger.Entry) -> int:
    return ledger.weigh(rows, MONTH, IST).counted_minor


# --- weighing one campaign's reservations ---------------------------------------------------

LAUNCH = daily(day(1), day(31), 100)  # 3,100 for January


def test_a_raise_counts_the_old_budget_before_its_day_and_the_new_one_after() -> None:
    raise_ = daily(day(15), day(31), 150, replaces=day(16))  # 17 days at 150
    # In doubt: the larger of 3,100 (it did not run) and 15 x 100 + 17 x 150 = 4,050.
    assert counted(entry(LAUNCH), entry(raise_, "held", False)) == 4_050
    assert counted(entry(LAUNCH), entry(raise_)) == 4_050


def test_a_raise_counts_its_day_once_at_the_new_budget() -> None:
    # Owner, 2026-12-23: the change day counts the larger budget, never both.
    raise_ = daily(day(15), day(31), 150, replaces=day(15))
    assert counted(entry(LAUNCH), entry(raise_)) == 14 * 100 + 17 * 150
    # Still in doubt: the larger of it running and not.
    assert counted(entry(LAUNCH), entry(raise_, "held", False)) == 14 * 100 + 17 * 150


def test_a_cut_on_a_running_day_counts_that_day_once_at_the_old_budget() -> None:
    cut = {**daily(day(16), day(31), 50, replaces=day(16)), "run_by": day(16).isoformat()}
    assert counted(entry(LAUNCH), entry(cut)) == 15 * 100 + 16 * 50


def test_a_change_with_run_by_lapses_on_that_day_in_the_accounts_zone() -> None:
    cut = {**daily(day(16), day(31), 50, replaces=day(16)), "run_by": day(16).isoformat()}
    row = BudgetReservation(exposure=cut, replaces_from=day(16))
    zone = ZoneInfo(IST)
    assert not ledger.late(row, datetime(2027, 1, 15, 23, 59, tzinfo=zone))
    assert ledger.late(row, datetime(2027, 1, 16, 0, 0, tzinfo=zone))
    raise_ = BudgetReservation(
        exposure=daily(day(15), day(31), 150, replaces=day(15)), replaces_from=day(15)
    )
    assert not ledger.late(raise_, datetime(2027, 1, 20, tzinfo=zone))


def test_a_cut_frees_room_only_once_the_platform_says_it_ran() -> None:
    cut = daily(day(15), day(31), 50, replaces=day(16))
    assert counted(entry(LAUNCH), entry(cut, "held", False)) == 3_100
    assert counted(entry(LAUNCH), entry(cut, "committed", False)) == 3_100
    assert counted(entry(LAUNCH), entry(cut)) == 1_500 + 17 * 50


def test_a_new_total_budget_replaces_the_old_from_the_first_day() -> None:
    old = spend(first=day(1), days=31, total=5_000)
    lower = {**spend(first=day(1), days=31, total=3_000), "replaces_from": day(1).isoformat()}
    higher = {**lower, "total_minor": 8_000}
    assert counted(entry(old), entry(lower, "held", False)) == 5_000
    assert counted(entry(old), entry(lower)) == 3_000
    assert counted(entry(old), entry(higher, "held", False)) == 8_000


def test_each_change_cuts_every_earlier_reservation() -> None:
    first = daily(day(10), day(31), 150, replaces=day(11))
    second = daily(day(20), day(31), 80, replaces=day(21))
    # 10 days at 100, 11 at 150, 12 at 80.
    assert counted(entry(LAUNCH), entry(first), entry(second)) == 1_000 + 1_650 + 960


def test_a_change_in_doubt_is_never_cut_by_a_later_one() -> None:
    older = daily(day(10), day(31), 150, replaces=day(11))
    newer = daily(day(20), day(31), 80, replaces=day(21))
    # The older change may still run after the newer one: it counts all its days.
    ran = 22 * 150 + 1_000 + 960
    did_not = 2_000 + 960
    assert counted(entry(LAUNCH), entry(older, "held", False), entry(newer)) == max(ran, did_not)


def test_many_changes_in_doubt_each_count_in_full() -> None:
    changes = [
        entry(daily(day(n), day(31), 10 * n, replaces=day(n + 1)), "held", False)
        for n in range(2, 2 + ledger.MAX_IN_DOUBT + 1)
    ]
    assert counted(entry(LAUNCH), *changes) == 3_100 + sum(c.amount for c in changes)


def test_a_reservation_kept_without_its_spend_counts_in_full() -> None:
    legacy = ledger.Entry(0, "committed", True, 3_100, None, None)
    assert counted(legacy, entry(daily(day(15), day(31), 50, replaces=day(16)))) == 3_100 + 850


def ahead(today: date, *rows: ledger.Entry) -> tuple[int, int]:
    """What counts, and how much of it is set aside for days still to come."""
    w = ledger.weigh(rows, MONTH, IST, today)
    assert w.counted_minor == counted(*rows)  # knowing the day changes nothing that counts
    return w.counted_minor, w.ahead_minor


def test_a_running_campaigns_reservation_is_for_days_still_to_come() -> None:
    # Launched on the 1st for the whole month: that day, all 3,100 is set aside for later.
    assert ahead(day(1), entry(LAUNCH)) == (3_100, 3_100)
    assert ahead(day(30), entry(LAUNCH)) == (3_100, 3_100)
    # On its last day and after, none of it is.
    assert ahead(day(31), entry(LAUNCH)) == (3_100, 0)
    short = daily(day(1), day(10), 100)
    assert ahead(day(9), entry(short)) == (1_000, 1_000)
    assert ahead(day(10), entry(short)) == (1_000, 0)
    # One that runs into February: January's part is gone once January is.
    long = daily(day(20), date(2027, 2, 20), 100)
    assert ahead(day(25), entry(long)) == (1_200, 1_200)
    assert ahead(date(2027, 2, 5), entry(long)) == (1_200, 0)
    # A reservation kept without its spend names no days, so none of it is for later.
    assert ahead(day(1), ledger.Entry(0, "committed", True, 3_100, None, None)) == (3_100, 0)
    # Without a day, nothing is said to lie ahead.
    assert ledger.weigh([entry(LAUNCH)], MONTH, IST).ahead_minor == 0


def test_a_replaced_budget_lies_ahead_only_up_to_the_day_it_stops_counting() -> None:
    raise_ = daily(day(15), day(31), 150, replaces=day(16))  # 15 days at 100, 17 at 150
    rows = (entry(LAUNCH), entry(raise_))
    assert ahead(day(10), *rows) == (4_050, 4_050)
    # After the 15th the old budget's days are gone; only the new one's lie ahead.
    assert ahead(day(20), *rows) == (4_050, 17 * 150)


@pytest.mark.parametrize(
    ("money", "message"),
    [
        ({**LAUNCH, "replaces_from": "2026-12-31"}, "replaces_from"),
        ({**LAUNCH, "replaces_from": "2027-02-01"}, "replaces_from"),
        ({**LAUNCH, "replaces_from": "16 Jan"}, "replaces_from"),
    ],
)
def test_a_change_replaces_from_a_day_of_its_own(money: dict[str, Any], message: str) -> None:
    with pytest.raises(exposure.UnreadableSpendError, match=message):
        exposure.parse({"spend": money})


def test_a_change_that_keeps_a_day_runs_before_the_next() -> None:
    zone = ZoneInfo(IST)
    keeps = daily(day(15), day(31), 150, replaces=day(16))
    r = BudgetReservation(
        exposure=exposure.parse({"spend": keeps}).as_json(), replaces_from=day(16)
    )
    assert not ledger.late(r, datetime(2027, 1, 15, 23, 59, tzinfo=zone))
    assert ledger.late(r, datetime(2027, 1, 16, 0, 1, tzinfo=zone))
    # A new total replaces from the first day and may run any day.
    whole = {**spend(first=day(1), days=31, total=3_000), "replaces_from": day(1).isoformat()}
    r = BudgetReservation(exposure=exposure.parse({"spend": whole}).as_json(), replaces_from=day(1))
    assert not ledger.late(r, datetime(2027, 1, 30, tzinfo=zone))


# Each reservation spends only a daily rate here, so what one campaign can spend in January
# is the sum, over its days, of the rates of the reservations still counting that day.
row_st = st.tuples(
    st.integers(1, 31),  # first day
    st.integers(0, 30),  # days more
    st.integers(1, 500),  # per day
    st.sampled_from(["launch", "keeps", "whole"]),
    st.sampled_from(["held", "committed", "applied"]),
)


def _oracle(rows: Sequence[ledger.Entry], ran: set[int]) -> int:
    """Day by day: a reservation spends its rate on its days until a later change that ran
    replaces it, unless it is itself a change in doubt."""
    total = 0
    for i, r in enumerate(rows):
        if r.in_doubt and i not in ran:
            continue
        assert r.exposure is not None
        assert r.exposure.per_day_minor is not None
        cuts = [
            rows[j].replaces_from
            for j in range(i + 1, len(rows))
            if rows[j].replaces_from is not None and (not rows[j].in_doubt or j in ran)
        ]
        stop = min((c for c in cuts if c is not None), default=None)
        d = r.exposure.first_day
        while d <= r.exposure.last_day:
            if (stop is None or r.in_doubt or d < stop) and MONTH.start <= d < MONTH.end:
                total += r.exposure.per_day_minor
            d += timedelta(days=1)
    return total


@settings(max_examples=300, deadline=None)
@given(st.lists(row_st, min_size=1, max_size=6))
def test_a_campaign_never_counts_less_than_it_could_spend(
    specs: list[tuple[int, int, int, str, str]],
) -> None:
    rows = []
    for seq, (first, more, rate, kind, status) in enumerate(specs):
        start = day(first)
        last = min(start + timedelta(days=more), day(31))
        replaces = {"launch": None, "keeps": start + timedelta(days=1), "whole": start}[kind]
        if replaces is not None and replaces > last:
            replaces = None
        money = daily(start, last, rate, replaces)
        made = entry(money, "held" if status == "held" else "committed", status == "applied")
        rows.append(dataclasses.replace(made, seq=seq))
    result = counted(*rows)
    doubt = [i for i, r in enumerate(rows) if r.in_doubt]
    ways = [set(c) for n in range(len(doubt) + 1) for c in itertools.combinations(doubt, n)]
    # Never less than any way the changes in doubt go, never more than all of it, and
    # exactly what was spendable once nothing is in doubt.
    assert all(result >= _oracle(rows, ran) for ran in ways)
    assert result <= sum(r.amount for r in rows)
    if not doubt:
        assert result == _oracle(rows, set())
    # Hearing that a change ran, or that it did not (released), never counts more.
    for i in doubt:
        settled = [*rows]
        settled[i] = dataclasses.replace(rows[i], status="committed", applied=True)
        assert counted(*settled) <= result
        assert counted(*rows[:i], *rows[i + 1 :]) <= result


# --- through the Action Gateway ------------------------------------------------------------

pytestmark = pytest.mark.integration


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


async def run(
    test_db: DbHandles,
    org: Org,
    store: S3ObjectStore,
    request: ActionRequest,
    status: Literal["succeeded", "failed", "unknown"] = "succeeded",
) -> None:
    ctx = org.ctx()
    token = execution.issue(KEY, ctx, request, 300)
    async with tenant_session(ctx, test_db.app_maker) as session:
        redeemed = await execution.redeem(session, ctx, KEY, token)
        error = "refused" if status == "failed" else None
        result = ExecutionResult(status, "c-1" if status == "succeeded" else None, b"{}", error)
        await execution.record(session, ctx, store, redeemed, result, None)


async def used(test_db: DbHandles, org: Org, b: Budget, window: periods.Window = MONTH) -> int:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        return (await ledger.use(session, b, [window], datetime.now(UTC)))[window.start].used_minor


async def test_a_raise_holds_only_what_the_new_budget_adds(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    b = await budget(test_db, org, limit_minor=4_100)
    launch = await submit(test_db, org, ads(org, "r-1", LAUNCH))
    await run(test_db, org, s3_store, launch.request)
    assert await used(test_db, org, b) == 3_100

    # Counted on top, 3,100 + 2,550 would pass 4,100; replacing from 16 January it is 4,050.
    on_top = await submit(test_db, org, ads(org, "r-2", daily(day(15), day(31), 150)))
    assert codes(on_top) == ["budget_exceeded"]
    raise_ = await submit(
        test_db, org, ads(org, "r-3", daily(day(15), day(31), 150, replaces=day(16)))
    )
    assert raise_.request.decision == "allow"
    assert await used(test_db, org, b) == 4_050
    refused = await submit(test_db, org, ads(org, "r-4", spend(total=51)))
    assert refused.request.reasons[0]["message"].startswith(
        "the hard budget “Paid media” has ₹0.50 of ₹41.00 left for 1 Jan 2027 to 31 Jan 2027;"
    )

    # A second raise of the same campaign is weighed the same way: what it adds.
    again = await submit(
        test_db, org, ads(org, "r-5", daily(day(15), day(31), 160, replaces=day(16)))
    )
    # Both in doubt, either may run after the other: both count in full.
    assert codes(again) == ["budget_exceeded"]
    assert again.request.reasons[0]["message"].endswith("could spend ₹27.20 more")

    # The reservations say what replaces what, and when it ran.
    await run(test_db, org, s3_store, raise_.request)
    r = await client.get(f"{org.base}/budgets/{b.id}/reservations", headers=auth(org.owner))
    assert r.status_code == 200, r.text
    shown = {row["action_request_id"]: row for row in r.json()}
    change = shown[str(raise_.request.id)]
    assert (change["replaces_from"], change["applied_at"] is not None) == ("2027-01-16", True)
    assert shown[str(launch.request.id)]["replaces_from"] is None
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        _, found = await usage.campaigns(session, b, JAN)
    assert [(c.campaign_ref, c.reserved_minor) for c in found] == [("c-1", 4_050)]


async def test_a_cut_frees_room_once_it_ran_and_a_failed_change_frees_nothing(
    test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    b = await budget(test_db, org, limit_minor=4_100)
    await run(test_db, org, s3_store, (await submit(test_db, org, ads(org, "d-1", LAUNCH))).request)

    cut = await submit(test_db, org, ads(org, "d-2", daily(day(15), day(31), 50, replaces=day(16))))
    assert cut.request.decision == "allow"
    assert await used(test_db, org, b) == 3_100  # it may not run
    await run(test_db, org, s3_store, cut.request)
    assert await used(test_db, org, b) == 1_500 + 850

    # A raise the platform refuses is released: the cut stands.
    refused = await submit(
        test_db, org, ads(org, "d-3", daily(day(20), day(31), 190, replaces=day(21)))
    )
    assert refused.request.decision == "allow"
    assert await used(test_db, org, b) == 1_500 + 6 * 50 + 12 * 190
    await run(test_db, org, s3_store, refused.request, "failed")
    assert await used(test_db, org, b) == 1_500 + 850

    # An unknown outcome stays in doubt: the larger of the two ways.
    unknown = await submit(
        test_db, org, ads(org, "d-4", daily(day(25), day(31), 280, replaces=day(26)))
    )
    await run(test_db, org, s3_store, unknown.request, "unknown")
    assert unknown.request.decision == "allow"
    assert await used(test_db, org, b) == 1_500 + 11 * 50 + 7 * 280


async def test_a_change_names_its_campaign_and_runs_before_its_kept_day_ends(
    test_db: DbHandles, org: Org
) -> None:
    today = datetime.now(ZoneInfo(IST)).date()
    await budget(
        test_db,
        org,
        period="total",
        starts_on=today - timedelta(days=10),
        ends_on=today + timedelta(days=40),
    )
    money = daily(today, today + timedelta(days=9), 10, today + timedelta(1))
    unnamed = ads(org, "n-1", money, payload={"spend": money})
    assert codes(await submit(test_db, org, unnamed)) == ["spend_unknown"]

    # Kept yesterday and replaces from today: run today, it would count today at the new
    # budget only, though the old one ran this morning.
    stale = ads(org, "n-2", daily(today - timedelta(days=1), today + timedelta(days=9), 10, today))
    on_time = ads(org, "n-3", daily(today, today + timedelta(days=9), 10, today + timedelta(1)))
    ctx = org.ctx()
    for req, ok in ((stale, False), (on_time, True)):
        s = await submit(test_db, org, req)
        assert s.request.decision == "allow"
        token = execution.issue(KEY, ctx, s.request, 300)
        if ok:
            async with tenant_session(ctx, test_db.app_maker) as session:
                await execution.redeem(session, ctx, KEY, token)
            continue
        with pytest.raises(ProblemError) as lapsed:
            async with tenant_session(ctx, test_db.app_maker) as session:
                await execution.redeem(session, ctx, KEY, token)
        assert lapsed.value.code == "budget_hold_expired"


_currencies = (f"R{a}{b}" for a, b in itertools.product("ABCDEFGHIJKLMNOPQRSTUVWXYZ", repeat=2))

run_st = st.tuples(
    st.sampled_from(["succeeded", "succeeded", "failed", "unknown"]), st.integers(0, 20)
)
op_st = st.one_of(
    st.tuples(st.just("launch"), st.integers(0, 2), st.integers(1, 100)),
    st.tuples(st.just("change"), st.integers(0, 2), st.integers(1, 200), st.integers(2, 30)),
    run_st,
    run_st,
)


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(st.integers(1_000, 9_000), st.booleans(), st.lists(op_st, min_size=1, max_size=14))
async def test_random_launches_and_changes_never_pass_a_hard_budget(
    test_db: DbHandles,
    org: Org,
    s3_store: S3ObjectStore,
    limit: int,
    weekly: bool,
    ops: list[tuple[Any, ...]],
) -> None:
    currency = next(_currencies)
    made = [await budget(test_db, org, currency=currency, limit_minor=limit)]
    if weekly:
        made.append(
            await budget(test_db, org, currency=currency, period="week", limit_minor=limit // 4 + 1)
        )
    allowed: list[ActionRequest] = []
    ran: set[UUID] = set()
    for n, op in enumerate(ops):
        if op[0] in ("launch", "change"):
            ref = f"c-{op[1]}"
            if op[0] == "launch":
                money = daily(day(1), day(31), op[2])
            else:
                first = day(op[3])
                money = daily(first, day(31), op[2], replaces=first + timedelta(days=1))
            money["currency"] = currency
            req = ads(org, f"{currency}-{n}", money, payload={"campaign_ref": ref, "spend": money})
            s = await submit(test_db, org, req)
            if s.request.decision == "allow":
                allowed.append(s.request)
        elif allowed:
            request = allowed[op[1] % len(allowed)]
            if request.id in ran:
                continue
            ran.add(request.id)
            await run(test_db, org, s3_store, request, op[0])
        async with tenant_session(org.ctx(), test_db.app_maker) as session:
            now = datetime.now(UTC)
            for b in made:
                found = list(periods.overlapping(b.period, b.starts_on, b.ends_on, JAN, MONTH.end))
                for window, u in (await ledger.use(session, b, found, now)).items():
                    assert u.used_minor <= b.limit_minor, (b.period, window, op)


async def test_a_replaced_reservation_says_so_and_the_rows_add_up_to_what_is_used(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    # r3-03: after a budget change, the launch's reservation still read "Used" in full.
    b = await budget(test_db, org, limit_minor=10_000)
    launch = await submit(test_db, org, ads(org, "x-1", LAUNCH))
    await run(test_db, org, s3_store, launch.request)
    raise_ = await submit(
        test_db, org, ads(org, "x-2", daily(day(15), day(31), 150, replaces=day(16)))
    )
    path = f"{org.base}/budgets/{b.id}/reservations"

    # In doubt: the launch may still count in full, and says the change has not run.
    shown = {
        row["action_request_id"]: row
        for row in (await client.get(path, headers=auth(org.owner))).json()
    }
    old = shown[str(launch.request.id)]
    assert (old["replaced_from"], old["replaced_applied"]) == ("2027-01-16", False)
    assert shown[str(raise_.request.id)]["replaced_from"] is None

    await run(test_db, org, s3_store, raise_.request)
    r = await client.get(path, headers=auth(org.owner))
    assert r.status_code == 200, r.text
    shown = {row["action_request_id"]: row for row in r.json()}
    old, change = shown[str(launch.request.id)], shown[str(raise_.request.id)]
    assert (old["replaced_from"], old["replaced_applied"]) == ("2027-01-16", True)
    assert (old["amount_minor"], old["counted_minor"]) == (3_100, 15 * 100)
    assert (change["replaced_from"], change["counted_minor"]) == (None, None)
    counts = [
        row["counted_minor"] if row["counted_minor"] is not None else row["amount_minor"]
        for row in r.json()
        if row["status"] in ("held", "committed")
    ]
    assert sum(counts) == await used(test_db, org, b) == 1_500 + 17 * 150


async def test_a_launch_waiting_for_approval_is_a_line_of_its_own(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    # r3-02: holds made before the platform names the campaign were left out of the lines.
    b = await budget(test_db, org, limit_minor=10_000)
    await run(test_db, org, s3_store, (await submit(test_db, org, ads(org, "w-1", LAUNCH))).request)
    account, drafted = UUID(int=7), UUID(int=8)
    money = spend(total=2_000)
    waiting = await submit(
        test_db,
        org,
        ads(
            org,
            "w-2",
            money,
            payload={"spend": money},
            target_ref={"integration_account_id": str(account), "ad_campaign_id": str(drafted)},
        ),
    )
    assert waiting.request.decision == "allow"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        _, found = await usage.campaigns(session, b, JAN)
    assert [(c.campaign_ref, c.action_request_id, c.counted_minor) for c in found] == [
        ("c-1", None, 3_100),
        (None, waiting.request.id, 2_000),
    ]
    assert sum(c.counted_minor for c in found) == await used(test_db, org, b) == 5_100

    r = await client.get(
        f"{org.base}/budgets/{b.id}/spend",
        params={"window_start": JAN.isoformat()},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text
    line = r.json()[1]
    assert line["waiting_launch"] is True
    assert line["campaign_ref"] is None
    assert line["integration_account_id"] == str(account)
    assert line["ad_campaign_id"] == str(drafted)
    assert line["counted_minor"] == 2_000
    assert r.json()[0]["waiting_launch"] is False
