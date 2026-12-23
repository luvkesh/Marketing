"""What a budget has used, window by window (backlog 7.1.2 read side, Studio Budgets page):
the same holds the Action Gateway counts (live holds and committed reservations, never an
expired hold), the window of today in the budget's time zone, and the reservations behind
them, with the request's action shown only to members who can see its brand."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from mos.budget import ledger, usage
from mos.budget.models import Budget
from mos.connectors.sdk import ExecutionResult
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, submit
from tests.test_budget_reservations import JAN, KEY, ads, budget, spend

# Far ahead, so what counts as "today" never moves into these budgets' days.
LATER = date(2090, 1, 1)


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


async def get(client: AsyncClient, o: Org, path: str, sub: str | None = None) -> Any:
    r = await client.get(f"{o.base}{path}", headers=auth(sub or o.owner))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_budget_shows_what_is_held_and_committed_in_each_window(
    client: AsyncClient, test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    b = await budget(test_db, org, starts_on=LATER, limit_minor=10_000)
    # 3,000 runs (committed), 2,000 waits (held), 1,500 lapses (counts nothing), 700 in
    # February.
    ran = (await submit(test_db, org, ads(org, "u-1", spend(first=LATER, total=3_000)))).request
    await submit(test_db, org, ads(org, "u-2", spend(first=LATER, total=2_000)))
    lapsed = (await submit(test_db, org, ads(org, "u-3", spend(first=LATER, total=1_500)))).request
    await submit(test_db, org, ads(org, "u-4", spend(first=date(2090, 2, 3), total=700)))
    ctx = org.ctx()
    token = execution.issue(KEY, ctx, ran, 300)
    async with tenant_session(ctx, test_db.app_maker) as session:
        redeemed = await execution.redeem(session, ctx, KEY, token)
        await execution.record(
            session, ctx, s3_store, redeemed, ExecutionResult("succeeded", "r-1", b"{}"), None
        )
    async with tenant_session(ctx, test_db.app_maker) as session:
        for r in await ledger.of_request(session, lapsed.id):
            r.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    # It has not started: its first window is shown.
    listed = await get(client, org, f"/budgets?brand_id={org.brand_id}")
    assert [x["id"] for x in listed] == [str(b.id)]
    assert listed[0]["current"] == {
        "start": "2090-01-01",
        "end": "2090-02-01",
        "limit_minor": 10_000,
        "held_minor": 2_000,
        "committed_minor": 3_000,
        "estimated_minor": 0,
        "confirmed_minor": 0,
        "used_minor": 5_000,
        "remaining_minor": 5_000,
    }
    one = await get(client, org, f"/budgets/{b.id}")
    assert one["current"] == listed[0]["current"]

    windows = await get(client, org, f"/budgets/{b.id}/windows?from=2090-01-01&to=2090-03-31")
    assert [(w["start"], w["held_minor"], w["committed_minor"]) for w in windows] == [
        ("2090-03-01", 0, 0),
        ("2090-02-01", 700, 0),
        ("2090-01-01", 2_000, 3_000),
    ]
    # The lapsed hold reads as expired; the newest first; one window only when asked.
    found = await get(client, org, f"/budgets/{b.id}/reservations")
    assert [(x["amount_minor"], x["status"]) for x in found] == [
        (700, "held"),
        (1_500, "expired"),
        (2_000, "held"),
        (3_000, "committed"),
    ]
    assert {x["action_type"] for x in found} == {"ads.budget_change"}
    assert {x["brand_id"] for x in found} == {str(org.brand_id)}
    feb = await get(client, org, f"/budgets/{b.id}/reservations?window_start=2090-02-01")
    assert [x["amount_minor"] for x in feb] == [700]

    # Retired: nothing is current any more, the windows are still there to read.
    retired = await client.post(
        f"{org.base}/budgets/{b.id}/retire", json={"version": 1}, headers=auth(org.owner, mfa=True)
    )
    assert retired.status_code == 200, retired.text
    assert retired.json()["current"] is None
    after = await get(client, org, f"/budgets/{b.id}/windows?from=2090-01-01&to=2090-01-31")
    assert after[0]["committed_minor"] == 3_000


async def test_a_soft_budget_passed_with_approval_shows_less_than_nothing_left(
    test_db: DbHandles, org: Org
) -> None:
    b = await budget(test_db, org, starts_on=LATER, limit_minor=1_000, hard=False)
    await submit(test_db, org, ads(org, "s-1", spend(first=LATER, total=800)))
    over = await submit(test_db, org, ads(org, "s-2", spend(first=LATER, total=500)))
    assert over.request.decision == "needs_approval"
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        use = (await usage.current(session, [b]))[b.id]
    assert use is not None
    assert (use.held_minor, use.remaining_minor) == (1_300, -300)


async def test_the_current_window_is_todays_in_the_budgets_time_zone(
    test_db: DbHandles, org: Org
) -> None:
    daily = await budget(test_db, org, period="day", limit_minor=500)
    finished = await budget(
        test_db, org, period="total", starts_on=JAN, ends_on=date(2027, 1, 31), limit_minor=900
    )
    # 20:00 UTC on 1 January is 01:30 on 2 January in Kolkata.
    evening = datetime(2027, 1, 1, 20, 0, tzinfo=UTC)
    february = datetime(2027, 2, 2, tzinfo=UTC)
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        now = await usage.current(session, [daily, finished], now=evening)
        later = await usage.current(session, [daily, finished], now=february)
    assert now[daily.id] is not None
    assert now[daily.id].window.start == date(2027, 1, 2)  # type: ignore[union-attr]
    assert now[finished.id] is not None
    assert now[finished.id].window.end == date(2027, 2, 1)  # type: ignore[union-attr]
    assert later[finished.id] is None  # past its last day


async def test_a_window_range_is_checked(client: AsyncClient, test_db: DbHandles, org: Org) -> None:
    b = await budget(test_db, org, period="day", starts_on=LATER, limit_minor=500)
    backwards = await client.get(
        f"{org.base}/budgets/{b.id}/windows?from=2027-02-01&to=2027-01-01", headers=auth(org.owner)
    )
    assert (backwards.status_code, backwards.json()["code"]) == (422, "invalid_period")
    long = await client.get(
        f"{org.base}/budgets/{b.id}/windows?from=2027-01-01&to=2028-03-01", headers=auth(org.owner)
    )
    assert (long.status_code, long.json()["code"]) == (422, "range_too_long")
    # By default: the 90 days up to today, or its first 90 days before it starts.
    default = await get(client, org, f"/budgets/{b.id}/windows")
    assert [w["start"] for w in default] == ["2090-01-01"]


async def test_usage_stays_in_its_organization_and_brands(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    b: Budget = await budget(test_db, org, starts_on=LATER)  # the whole organization's
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    assert second.status_code == 201, second.text
    await submit(test_db, org, ads(org, "i-1", spend(first=LATER, total=100)))
    sub, _ = await add_member(
        test_db, org.org_id, org.owner_id, "marketer", [UUID(second.json()["id"])]
    )
    # The marketer sees the organization's budget and how much is used, not whose request it
    # is when they cannot see that brand.
    seen = await get(client, org, f"/budgets/{b.id}/reservations", sub)
    assert [(x["amount_minor"], x["action_type"], x["brand_id"]) for x in seen] == [
        (100, None, None)
    ]
    assert (await get(client, org, f"/budgets/{b.id}", sub))["current"]["held_minor"] == 100

    other = new_sub()
    elsewhere = await new_org(client, other)
    for path in ("windows", "reservations"):
        r = await client.get(
            f"/api/v1/orgs/{elsewhere['id']}/budgets/{b.id}/{path}", headers=auth(other)
        )
        assert r.status_code == 404, r.text
        r = await client.get(f"{org.base}/budgets/{b.id}/{path}", headers=auth(other))
        assert r.status_code in (403, 404), r.text


async def test_money_set_aside_at_launch_is_not_forecast_as_a_daily_rate(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    today = usage.today("Asia/Kolkata", datetime.now(UTC))
    b = await budget(
        test_db,
        org,
        period="total",
        starts_on=today,
        ends_on=today + timedelta(days=29),
        limit_minor=100_000,
    )
    # A campaign launched today for all 30 days: the most it can spend is held at once.
    month = spend(first=today, days=30, total=60_000, per_day=2_000)
    await submit(test_db, org, ads(org, "launch", month))
    shown = await get(client, org, f"/budgets/{b.id}")
    assert shown["current"]["used_minor"] == 60_000
    pace = shown["pace"]
    assert (pace["status"], pace["days_elapsed"], pace["threshold"]) == ("on_track", 1, 50)
    # It used to say "spent by tomorrow": 60,000 read as one day's spending.
    assert (pace["daily_rate_minor"], pace["runs_out_on"]) == (None, None)
    assert pace["projected_used_minor"] == 60_000

    # Money held for a cost of today alone is not spending either: with nothing reported
    # spent it is counted once, not carried forward as 1,000 a day.
    one_day = spend(first=today, days=1, total=1_000)
    await submit(
        test_db, org, ads(org, "today", one_day, payload={"campaign_ref": "c-2", "spend": one_day})
    )
    pace = (await get(client, org, f"/budgets/{b.id}"))["pace"]
    assert (pace["status"], pace["daily_rate_minor"], pace["runs_out_on"]) == (
        "on_track",
        None,
        None,
    )
    assert pace["projected_used_minor"] == 60_000 + 1_000
    listed = await get(client, org, f"/budgets?brand_id={org.brand_id}")
    assert listed[0]["pace"] == pace
