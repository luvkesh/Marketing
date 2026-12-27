"""Spend in the ledger (backlog 7.1.3): what ad platforms report each campaign spent, one row
per account, campaign and day (a restated day changes the total once), estimated until the
platform no longer revises the day, then confirmed; and what a budget counts: for each
campaign the larger of its reservations and its spend, plus all spend nobody reserved."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.audit.models import AuditEvent
from mos.budget import ledger, periods
from mos.budget import spend as budget_spend
from mos.budget.models import SpendRecord
from mos.connectors import ads as ad_rules
from mos.connectors.sdk import AdSpendRead, ExecutionResult, SpendDay
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance import execution
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of
from tests.test_api_governance import Org, submit
from tests.test_budget_reservations import KEY, ads, budget, codes, spend
from tests.test_connector_sync import sync

ZONE = "Asia/Kolkata"
# Far ahead, so the twins' own campaigns (which end yesterday) never report these days.
LATER = date(2090, 1, 1)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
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


class AdAccount:
    """A connected simulated Meta Ads account and one sync run of it, to record reads on."""

    def __init__(self, raw: dict[str, Any], run_id: UUID) -> None:
        self.id, self.channel, self.run_id = UUID(raw["id"]), raw["channel"], run_id
        self.raw = raw


async def connect(
    client: AsyncClient, o: Org, platform: str = "simulated_meta_ads", brand_id: UUID | None = None
) -> AdAccount:
    brand = brand_id or o.brand_id
    r = await client.post(
        f"{o.base}/brands/{brand}/integrations",
        json={"platform": platform, "account_ref": f"ads-{uuid7()}", "display_name": "Ads"},
        headers=auth(o.owner),
    )
    assert r.status_code == 201, r.text
    raw = r.json()
    # A read of days nobody spent on, for a sync run the records can name.
    ran = await client.post(
        f"{o.base}/brands/{brand}/integrations/{raw['id']}/sync",
        json={"resource": ad_rules.SPEND, "window_start": "2090-06-01", "window_end": "2090-06-02"},
        headers=auth(o.owner),
    )
    assert ran.status_code == 201, ran.text
    return AdAccount(raw, UUID(ran.json()["sync_run_id"]))


def read(today: date, *days: tuple[str, date, int], currency: str = "INR") -> AdSpendRead:
    return AdSpendRead(
        currency, ZONE, today, tuple(SpendDay(ref, d, amount) for ref, d, amount in days)
    )


async def record(
    test_db: DbHandles, o: Org, acct: AdAccount, r: AdSpendRead, brand_id: UUID | None = None
) -> budget_spend.Recorded:
    ctx = o.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await budget_spend.record(
            session,
            ctx,
            brand_id=brand_id or o.brand_id,
            integration_account_id=acct.id,
            channel=acct.channel,
            realm="demo",
            sync_run_id=acct.run_id,
            settlement_days=3,
            read=r,
        )


async def rows(test_db: DbHandles, o: Org, acct: AdAccount) -> list[SpendRecord]:
    async with tenant_session(o.ctx(), test_db.app_maker) as session:
        found = await session.scalars(
            select(SpendRecord)
            .where(SpendRecord.integration_account_id == acct.id)
            .order_by(SpendRecord.campaign_ref, SpendRecord.day)
        )
        return list(found)


async def test_a_restated_day_changes_the_total_once(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    acct = await connect(client, org)
    d = date(2090, 1, 10)
    # Read the next day: an estimate.
    assert await record(test_db, org, acct, read(d + timedelta(1), ("x-1", d, 850))) == (
        budget_spend.Recorded(new=1)
    )
    # Restated upwards: the amount is replaced, not added.
    assert (await record(test_db, org, acct, read(d + timedelta(2), ("x-1", d, 950)))).changed == 1
    [row] = await rows(test_db, org, acct)
    assert (row.amount_minor, row.kind, row.revisions) == (950, "estimated", 1)
    # Older than the settlement days: final, and confirmed with its last amount.
    out = await record(test_db, org, acct, read(d + timedelta(4), ("x-1", d, 1_000)))
    assert (out.changed, out.confirmed) == (1, 1)
    # The same again changes nothing.
    assert await record(test_db, org, acct, read(d + timedelta(5), ("x-1", d, 1_000))) == (
        budget_spend.Recorded()
    )
    # A platform restating a confirmed day still wins, and is counted for reconciliation.
    out = await record(test_db, org, acct, read(d + timedelta(6), ("x-1", d, 1_100)))
    assert (out.changed, out.restated_after_confirmed) == (1, 1)
    # A read that leaves the day out leaves it as it was (missing is not zero).
    await record(test_db, org, acct, read(d + timedelta(7), ("x-1", d + timedelta(1), 50)))
    found = await rows(test_db, org, acct)
    assert [(r.day, r.amount_minor, r.kind, r.revisions) for r in found] == [
        (d, 1_100, "confirmed", 3),
        (d + timedelta(1), 50, "confirmed", 0),
    ]
    assert found[0].confirmed_at is not None
    assert found[0].sync_run_id == acct.run_id

    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "budget.spend_recorded")
                .order_by(AuditEvent.seq)
            )
        )
    # Five reads changed something; the one that did not wrote no event.
    assert [(e.data["new"], e.data["changed"], e.data["confirmed"]) for e in events] == [
        (1, 0, 0),
        (0, 1, 0),
        (0, 1, 1),
        (0, 1, 0),
        (1, 0, 1),
    ]
    assert {e.entity_id for e in events} == {acct.id}


async def test_a_budget_counts_each_campaign_s_larger_of_reserved_and_spent(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    b = await budget(test_db, org, brand_id=org.brand_id, starts_on=LATER, limit_minor=10_000)
    acct = await connect(client, org)
    # 3,000 is reserved for campaign c-1 (the test requests change campaign c-1's budget).
    held = await submit(test_db, org, ads(org, "s-1", spend(first=LATER, total=3_000)))
    assert held.request.decision == "allow"
    jan5 = date(2090, 1, 5)
    # Spending within what was reserved changes nothing.
    await record(test_db, org, acct, read(jan5 + timedelta(1), ("c-1", jan5, 2_000)))
    current = (await get(client, org, f"/budgets/{b.id}"))["current"]
    assert (current["estimated_minor"], current["used_minor"]) == (2_000, 3_000)
    # Past it, the spend counts.
    await record(test_db, org, acct, read(jan5 + timedelta(2), ("c-1", jan5, 3_500)))
    # A campaign made on the platform has no reservation: all it spent counts. Spend in
    # February, or in another currency, is not January's INR budget's.
    await record(
        test_db,
        org,
        acct,
        read(
            date(2090, 2, 20),
            ("o-1", date(2090, 1, 9), 1_000),
            ("o-1", date(2090, 2, 2), 4_000),
        ),
    )
    await record(test_db, org, acct, read(jan5, ("u-1", jan5, 9_999), currency="USD"))
    current = (await get(client, org, f"/budgets/{b.id}"))["current"]
    assert {k: current[k] for k in ("estimated_minor", "confirmed_minor", "used_minor")} == {
        "estimated_minor": 3_500,
        "confirmed_minor": 1_000,
        "used_minor": 4_500,
    }
    assert current["remaining_minor"] == 5_500

    # The gateway counts the same: 6,000 more is refused, 5,500 fits.
    refused = await submit(test_db, org, ads(org, "s-2", spend(first=LATER, total=6_000)))
    assert (refused.request.decision, codes(refused)) == ("deny", ["budget_exceeded"])
    assert "has ₹55.00 of ₹100.00 left" in refused.request.reasons[0]["message"]
    fits = await submit(test_db, org, ads(org, "s-3", spend(first=LATER, total=5_500)))
    assert fits.request.decision == "allow"

    # Campaign by campaign: c-1 holds 8,500 and spent 3,500; o-1 spent 1,000 unreserved.
    listed = await get(client, org, f"/budgets/{b.id}/spend?window_start=2090-01-01")
    assert [
        (c["campaign_ref"], c["reserved_minor"], c["estimated_minor"], c["confirmed_minor"])
        for c in listed
    ] == [("c-1", 8_500, 3_500, 0), ("o-1", 0, 0, 1_000)]
    assert [c["counted_minor"] for c in listed] == [8_500, 1_000]
    assert listed[1]["integration_account_id"] == str(acct.id)
    assert listed[1]["days"] == 1
    window = (await get(client, org, f"/budgets/{b.id}/windows"))[0]
    assert (window["used_minor"], window["remaining_minor"]) == (9_500, 500)
    february = await get(client, org, f"/budgets/{b.id}/spend?window_start=2090-02-01")
    assert [(c["campaign_ref"], c["counted_minor"]) for c in february] == [("o-1", 4_000)]
    bad = await client.get(
        f"{org.base}/budgets/{b.id}/spend?window_start=2090-01-02", headers=auth(org.owner)
    )
    assert bad.status_code == 422, bad.text


async def test_a_campaign_with_only_reservations_names_its_ad_account(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    # Launched on a simulated account and nothing read yet: the line still names the
    # account (so the page badges and counts it as demo), its brand and channel.
    b = await budget(test_db, org, brand_id=org.brand_id, starts_on=LATER, limit_minor=10_000)
    acct = await connect(client, org)
    money = spend(first=LATER, total=3_000)
    held = await submit(
        test_db,
        org,
        ads(
            org,
            "r-1",
            money,
            payload={"campaign_ref": "h-1", "spend": money},
            target_ref={"integration_account_id": str(acct.id)},
        ),
    )
    assert held.request.decision == "allow"
    # A request that names no account (or a broken one) leaves the line as it was.
    other = spend(first=LATER, total=1_000)
    await submit(
        test_db,
        org,
        ads(
            org,
            "r-2",
            other,
            payload={"campaign_ref": "h-2", "spend": other},
            target_ref={"integration_account_id": "not-an-id"},
        ),
    )
    listed = await get(client, org, f"/budgets/{b.id}/spend?window_start=2090-01-01")
    assert [
        (c["campaign_ref"], c["reserved_minor"], c["integration_account_id"], c["channel"])
        for c in listed
    ] == [("h-1", 3_000, str(acct.id), "meta_ads"), ("h-2", 1_000, None, None)]
    assert listed[0]["brand_id"] == str(org.brand_id)


async def test_a_new_campaign_s_reservations_name_it_once_made(
    test_db: DbHandles, org: Org, s3_store: S3ObjectStore
) -> None:
    await budget(test_db, org, starts_on=LATER)
    made = await submit(
        test_db,
        org,
        ads(org, "n-1", spend(first=LATER, total=500), payload={"spend": spend(first=LATER)}),
    )
    assert made.request.decision == "allow"
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert [r.campaign_ref for r in await ledger.of_request(session, made.request.id)] == [None]
        token = execution.issue(KEY, ctx, made.request, 300)
        redeemed = await execution.redeem(session, ctx, KEY, token)
        await execution.record(
            session, ctx, s3_store, redeemed, ExecutionResult("succeeded", "p-9", b"{}"), None
        )
    async with tenant_session(ctx, test_db.app_maker) as session:
        found = await ledger.of_request(session, made.request.id)
    assert [(r.status, r.campaign_ref) for r in found] == [("committed", "p-9")]
    # A change to a campaign names it from the start.
    change = await submit(test_db, org, ads(org, "n-2", spend(first=LATER, total=100)))
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert [r.campaign_ref for r in await ledger.of_request(session, change.request.id)] == [
            "c-1"
        ]


async def test_a_synced_twin_s_spend_uses_up_the_budget_once(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    acct = await connect(client, org, "simulated_google_ads")
    today = datetime.now(ZoneInfo(ZONE)).date()
    first, last = today - timedelta(days=30), today - timedelta(days=1)
    # The account's own campaign, run before it was connected: nobody reserved for it.
    b = await budget(
        test_db, org, period="total", starts_on=first, ends_on=last, limit_minor=10**12
    )
    for _ in range(2):
        r = await sync(
            client, org, acct.raw, first.isoformat(), last.isoformat(), resource="campaign_spend"
        )
        assert r.status_code in (200, 201), r.text
    found = await rows(test_db, org, acct)
    assert len(found) >= 25  # one per day it ran; read twice, recorded once
    assert len({(r.campaign_ref, r.day) for r in found}) == len(found)
    # The platform still revises the last three days; older ones are final.
    final_before = today - timedelta(days=3)
    assert all((r.kind == "confirmed") == (r.day < final_before) for r in found)
    total = sum(r.amount_minor for r in found)
    assert total > 0
    window = (await get(client, org, f"/budgets/{b.id}/windows"))[0]
    assert window["used_minor"] == window["estimated_minor"] + window["confirmed_minor"] == total
    listed = await get(client, org, f"/budgets/{b.id}/spend?window_start={first.isoformat()}")
    assert [(c["channel"], c["reserved_minor"], c["counted_minor"]) for c in listed] == [
        ("google_ads", 0, total)
    ]
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        events = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "budget.spend_recorded", AuditEvent.entity_id == acct.id)
        )
    assert events == 1  # the second read changed nothing


async def test_spend_stays_in_its_organization_and_brands(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    b = await budget(test_db, org, starts_on=LATER)  # the whole organization's
    acct = await connect(client, org)
    await record(test_db, org, acct, read(LATER, ("v-1", LATER, 700)))
    second = await client.post(
        f"{org.base}/brands", json={"name": "Second"}, headers=auth(org.owner)
    )
    assert second.status_code == 201, second.text
    sub, _ = await add_member(
        test_db, org.org_id, org.owner_id, "marketer", [UUID(second.json()["id"])]
    )
    # A marketer of another brand sees how much is spent, not which campaign or account.
    seen = await get(client, org, f"/budgets/{b.id}/spend?window_start=2090-01-01", sub)
    assert [
        (c["campaign_ref"], c["integration_account_id"], c["brand_id"], c["counted_minor"])
        for c in seen
    ] == [(None, None, None, 700)]
    assert (await get(client, org, f"/budgets/{b.id}", sub))["current"]["used_minor"] == 700

    # Another organization's budgets count none of it, and cannot read this one.
    other = new_sub()
    elsewhere = await new_org(client, other)
    r = await client.get(
        f"/api/v1/orgs/{elsewhere['id']}/budgets/{b.id}/spend?window_start=2090-01-01",
        headers=auth(other),
    )
    assert r.status_code == 404, r.text
    r = await client.get(
        f"{org.base}/budgets/{b.id}/spend?window_start=2090-01-01", headers=auth(other)
    )
    assert r.status_code in (403, 404), r.text
    async with tenant_session(
        Org(other, UUID(elsewhere["id"]), org.brand_id, org.owner_id).ctx(), test_db.app_maker
    ) as session:
        assert (await session.scalars(select(SpendRecord))).all() == []


async def test_a_window_knows_the_last_day_spend_is_reported_for(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    # tester-c #7: the forecast reads its daily rate over the days spend is reported for.
    b = await budget(test_db, org, brand_id=org.brand_id, starts_on=LATER, limit_minor=10_000)
    acct = await connect(client, org)
    await record(
        test_db,
        org,
        acct,
        read(
            date(2090, 2, 2),
            ("o-1", date(2090, 1, 3), 100),
            ("o-2", date(2090, 1, 9), 100),
            ("o-1", date(2090, 2, 1), 100),
        ),
    )
    jan, feb, mar = (periods.Window(date(2090, m, 1), date(2090, m + 1, 1)) for m in (1, 2, 3))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        uses = await ledger.use(session, b, [jan, feb, mar], datetime(2090, 2, 2, tzinfo=UTC))
    assert [uses[w.start].spent_through for w in (jan, feb, mar)] == [
        date(2090, 1, 9),
        date(2090, 2, 1),
        None,
    ]
