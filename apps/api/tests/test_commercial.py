"""A brand's money in one window (backlog 7.7.1): ad spend, first-party sales, MER, ROAS per
attribution model, CAC and what is left after ad spend. Every number is a MetricValue that
names its model and window (the backlog's acceptance); missing or zero inputs are
unavailable with the reason; currencies are never mixed; demo and live never mix; another
organization's orders and spend are never counted."""

from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.budget import spend as budget_spend
from mos.commerce import commercial
from mos.core.db import tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.measurement.engine import InputRow, calculate
from mos.measurement.registry import registry
from mos.model_gateway.models import ModelUsage
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_governance import Org
from tests.test_budget_spend import AdAccount, connect, read
from tests.test_commerce_ingest import Shop, order, shop

LAST = "2026-12-12"
# Platform today far enough ahead that every day of the window is confirmed.
SETTLED = date(2026, 12, 20)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def as_org(client: AsyncClient, s: Shop) -> Org:
    from tests.helpers import user_id_of

    return Org(s.owner, UUID(s.org), UUID(s.brand), await user_id_of(client, s.owner))


async def spend(
    test_db: DbHandles,
    o: Org,
    acct: AdAccount,
    *days: tuple[str, date, int],
    today: date = SETTLED,
    realm: str = "live",
    currency: str = "INR",
) -> None:
    ctx = o.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await budget_spend.record(
            session,
            ctx,
            brand_id=o.brand_id,
            integration_account_id=acct.id,
            channel=acct.channel,
            realm=realm,
            sync_run_id=acct.run_id,
            settlement_days=3,
            read=read(today, *days, currency=currency),
        )


async def money(s: Shop, extra: str = "", who: str | None = None) -> Any:
    return await s.get(f"/commercial?days=7&last_day={LAST}{extra}", who)


def values(found: Any) -> list[dict[str, Any]]:
    out = [found["mer"], found["cac"], found["contribution"]]
    out += [line["value"] for line in found["spend"] + found["revenue"]]
    for r in found["roas"]:
        out += [r["value"], *(c["value"] for c in r["by_channel"])]
    return out


def assert_named(found: Any) -> None:
    """Every number names its model and window, and carries a classification."""
    for v in values(found):
        assert v["context"]["window"] == "2026-12-06..2026-12-12 (Asia/Kolkata)", v
        assert v["context"]["model"], v
        assert v["period"] == ["2026-12-06", "2026-12-12"], v
        assert v["classification"] in ("measured", "calculated", "unavailable"), v
        assert (v["status"] == "ok") == (v["value"] is not None), v
        if v["status"] != "ok":
            assert v["reason"], v


# --- the registry ------------------------------------------------------------------------------


def test_the_commercial_kpis_are_versioned_and_never_divide_by_zero() -> None:
    reg = registry()
    for ref in ("ad_spend", "ai_cost", "first_party_revenue", "mer", "cac", "first_party_roas"):
        assert reg.get(ref, 1) is not None, ref
    roas = reg.get("first_party_roas", 1)
    assert roas is not None
    assert set(roas.requires_context) == {"attribution_model", "attribution_window"}
    row = InputRow({"first_party_attributed_revenue": 500, "ad_spend": 0}, currency="INR")
    context = {"attribution_model": "last_touch", "attribution_window": "30 days"}
    assert calculate(roas, [row], context).status == "unavailable"
    # Without its model and window ROAS is not given at all.
    ok = InputRow({"first_party_attributed_revenue": 500, "ad_spend": 200}, currency="INR")
    assert calculate(roas, [ok], {}).reason == (
        "required context missing: attribution_model, attribution_window"
    )
    assert calculate(roas, [ok], context).value == "2.50"
    left = reg.get("contribution_after_ad_spend", 1)
    assert left is not None
    row = InputRow({"order_margin": 1000, "ad_spend": 1500}, currency="INR")
    assert calculate(left, [row]).value == "-5.00"


# --- over the API ------------------------------------------------------------------------------


@pytest.mark.integration
async def test_every_number_names_its_model_and_window(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    o = await as_org(client, s)
    key = await s.issue()
    refund = {"external_id": "R-1", "amount_minor": 10_000, "refunded_at": "2026-12-11T10:00:00Z"}
    body = {
        "orders": [
            order(
                "M-1",
                ordered_at="2026-12-10T10:00:00Z",
                value_minor=60_000,
                margin_minor=12_000,
                customer={"id": "c-1"},
                refunds=[refund],
                touchpoints=[
                    {"occurred_at": "2026-12-01T10:00:00Z", "gclid": "g-1"},
                    {"occurred_at": "2026-12-10T09:00:00Z", "fbclid": "f-1"},
                ],
            ),
            order(
                "M-2",
                ordered_at="2026-12-11T10:00:00Z",
                value_minor=40_000,
                margin_minor=8_000,
                customer={"id": "c-2"},
                touchpoints=[{"occurred_at": "2026-12-11T09:00:00Z", "fbclid": "f-2"}],
            ),
            # An earlier order makes c-2 a returning customer.
            order(
                "M-0", ordered_at="2026-11-01T10:00:00Z", value_minor=100, customer={"id": "c-2"}
            ),
            # Outside the window: not counted.
            order("M-9", ordered_at="2026-12-13T10:00:00Z", value_minor=99_999),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 4
    meta = await connect(client, o, "simulated_meta_ads")
    google = await connect(client, o, "simulated_google_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 20_000), ("m1", date(2026, 12, 5), 7))
    await spend(test_db, o, google, ("g1", date(2026, 12, 9), 10_000))
    # The last day is still the platform's estimate.
    await spend(test_db, o, meta, ("m1", date(2026, 12, 12), 10_000), today=date(2026, 12, 13))

    found = await money(s)
    assert_named(found)
    assert (found["first_day"], found["last_day"], found["days"]) == ("2026-12-06", LAST, 7)
    assert (found["data_realm"], found["cost_scope"], found["currencies"]) == (
        "live",
        "ad_spend",
        ["INR"],
    )
    [spent] = found["spend"]
    assert (spent["confirmed_minor"], spent["estimated_minor"]) == (30_000, 10_000)
    assert spent["value"] | {"notes": None} == spent["value"] | {
        "kpi": "ad_spend",
        "version": 1,
        "value": "400.00",
        "currency": "INR",
        "classification": "measured",
        "provisional": True,
        "data_realm": "live",
        "notes": None,
    }
    assert [
        (c["channel"], c["confirmed_minor"], c["estimated_minor"]) for c in spent["by_channel"]
    ] == [
        ("google_ads", 10_000, 0),
        ("meta_ads", 20_000, 10_000),
    ]
    [sales] = found["revenue"]
    # M-1's margin after its refund: 12,000 of 60,000 less a sixth refunded is 10,000.
    assert (sales["orders"], sales["net_minor"], sales["margin_minor"]) == (2, 90_000, 18_000)
    assert (sales["value"]["kpi"], sales["value"]["value"]) == ("first_party_revenue", "900.00")
    assert sales["value"]["context"]["model"] == "none (all first-party sales)"

    assert (found["mer"]["kpi"], found["mer"]["value"]) == ("mer", "2.25")
    assert found["mer"]["context"]["cost_scope"] == "ad_spend"
    assert found["mer"]["provisional"] is True
    assert found["customers"] == {"new": 1, "returning": 1, "orders_without_customer": 0}
    assert (found["cac"]["kpi"], found["cac"]["value"]) == ("cac", "400.00")
    assert found["contribution"]["value"] == "-220.00"

    roas = {r["model"]: r for r in found["roas"]}
    assert list(roas) == ["first_touch", "last_touch", "linear"]
    last = roas["last_touch"]
    assert last["value"]["context"]["attribution_model"] == "last_touch"
    assert last["value"]["context"]["attribution_window"] == "30 days before each order"
    assert last["value"]["context"]["method"] == "attribution@1"
    # Last touch: both orders (net 900) go to Meta, which spent 300; Google spent 100.
    assert (last["value"]["kpi"], last["value"]["value"]) == ("first_party_roas", "2.25")
    assert {c["channel"]: c["value"]["value"] for c in last["by_channel"]} == {
        "google_ads": "0.00",
        "meta_ads": "3.00",
    }
    first = roas["first_touch"]
    assert {c["channel"]: c["value"]["value"] for c in first["by_channel"]} == {
        "google_ads": "5.00",
        "meta_ads": "1.33",
    }
    assert roas["linear"]["value"]["value"] == "2.25"
    assert any("ad spend only" in line for line in found["limitations"])

    # Demo never mixes in: the same window in the demo realm has nothing.
    demo = await money(s, "&data_realm=demo")
    assert (demo["spend"], demo["revenue"]) == ([], [])
    assert demo["mer"]["status"] == "unavailable"


@pytest.mark.integration
async def test_missing_or_zero_inputs_are_unavailable_with_the_reason(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    o = await as_org(client, s)
    empty = await money(s)
    assert_named(empty)
    assert (empty["spend"], empty["revenue"]) == ([], [])
    for v in (empty["mer"], empty["cac"], empty["contribution"]):
        assert (v["status"], v["reason"]) == (
            "unavailable",
            "No ad spend was recorded for these days.",
        )
    assert all(r["value"]["status"] == "unavailable" for r in empty["roas"])

    # Spend of nothing is not a denominator.
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 0))
    zero = await money(s)
    assert zero["spend"][0]["value"]["value"] == "0.00"
    assert zero["mer"]["reason"] == (
        "The ads spent nothing on these days, so there is nothing to divide by."
    )

    # Orders without customers or margins: CAC and contribution say why.
    await spend(test_db, o, meta, ("m1", date(2026, 12, 11), 5_000))
    key = await s.issue()
    body = {"orders": [order("U-1", ordered_at="2026-12-10T10:00:00Z", value_minor=20_000)]}
    assert (await s.send(key, "orders", body)).json()["created"] == 1
    found = await money(s)
    assert_named(found)
    assert found["mer"]["value"] == "4.00"
    assert found["cac"]["reason"] == (
        "No order in these days names its customer, so new customers cannot be counted."
    )
    assert (
        found["contribution"]["reason"]
        == "A margin is not given for every order (0 of 1 have one)."
    )
    roas = {r["model"]: r["value"] for r in found["roas"]}
    assert roas["last_touch"]["reason"] == "No order in these days came with a visit we can trace."

    # A second currency: amounts side by side, and no ratio across them.
    google = await connect(client, o, "simulated_google_ads")
    await spend(test_db, o, google, ("g1", date(2026, 12, 10), 900), currency="USD")
    mixed = await money(s)
    assert mixed["currencies"] == ["INR", "USD"]
    assert [line["currency"] for line in mixed["spend"]] == ["INR", "USD"]
    assert "more than one currency (INR, USD)" in (mixed["mer"]["reason"] or "")
    assert "more than one currency" in (mixed["roas"][0]["value"]["reason"] or "")


@pytest.mark.integration
async def test_no_spend_is_the_reason_before_more_than_one_currency(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    body = {
        "orders": [
            order("C-1", ordered_at="2026-12-10T10:00:00Z", value_minor=20_000),
            order("C-2", ordered_at="2026-12-10T11:00:00Z", currency="JPY", value_minor=1_500),
            order("C-3", ordered_at="2026-12-10T12:00:00Z", currency="KWD", value_minor=1_234),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 3
    found = await money(s)
    assert found["currencies"] == ["INR", "JPY", "KWD"]
    # Each currency in its own decimals: no yen cents, no fils rounded away.
    assert {r["currency"]: r["value"]["value"] for r in found["revenue"]} == {
        "INR": "200.00",
        "JPY": "1500",
        "KWD": "1.234",
    }
    for v in (found["mer"], found["cac"], found["contribution"], found["roas"][0]["value"]):
        assert v["reason"] == "No ad spend was recorded for these days."


@pytest.mark.integration
async def test_another_organization_s_orders_and_spend_are_never_counted(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    other = await shop(client, test_db)
    theirs = await as_org(client, other)
    key = await other.issue()
    body = {"orders": [order("X-1", ordered_at="2026-12-10T10:00:00Z", customer={"id": "c"})]}
    assert (await other.send(key, "orders", body)).json()["created"] == 1
    acct = await connect(client, theirs, "simulated_meta_ads")
    await spend(test_db, theirs, acct, ("m1", date(2026, 12, 10), 5_000))
    assert (await money(other))["mer"]["status"] == "ok"

    mine = await money(s)
    assert (mine["spend"], mine["revenue"]) == ([], [])
    r = await client.get(f"{other.base}/commercial?days=7&last_day={LAST}", headers=auth(s.owner))
    assert r.status_code in (403, 404)
    r = await client.get(f"{s.base}/commercial?days=14", headers=auth(s.owner))
    assert r.status_code == 422


async def ai_call(
    test_db: DbHandles,
    o: Org,
    nanos: int,
    at: str = "2026-12-10T10:00:00Z",
    brand_id: UUID | Literal["brand"] | None = "brand",
) -> None:
    """One AI call in the model gateway's ledger, as the gateway records it."""
    async with tenant_session(o.ctx(), test_db.app_maker) as session:
        session.add(
            ModelUsage(
                id=uuid7(),
                organization_id=o.org_id,
                brand_id=o.brand_id if brand_id == "brand" else brand_id,
                generation_id=uuid7(),
                attempt=1,
                task_type="copywriting",
                provider="anthropic",
                model="claude-sonnet-5-5",
                effort="medium",
                routing_version=1,
                status="succeeded",
                cost_nanos=nanos,
                currency="USD",
                price_version=2,
                latency_ms=1,
                requested_by_type="system",
                created_at=datetime.fromisoformat(at),
            )
        )


@pytest.mark.integration
async def test_the_cost_of_winning_a_customer_counts_ad_spend_and_ai_use(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """OD-11 (owner, 2026-12-18): ad spend plus AI token use. AI is billed in US dollars:
    beside rupee ad spend it is its own value, never converted; in one currency, one total."""
    s = await shop(client, test_db)
    o = await as_org(client, s)
    key = await s.issue()
    body = {
        "orders": [
            order("A-1", ordered_at="2026-12-10T10:00:00Z", customer={"id": "c-1"}),
            order("A-2", ordered_at="2026-12-11T10:00:00Z", customer={"id": "c-2"}),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 2
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 20_000))
    await ai_call(test_db, o, 2_000_000_000)
    await ai_call(test_db, o, 500_000_004)  # rounds half up to cents once, on the total
    await ai_call(test_db, o, 9_000_000_000, brand_id=None)  # the whole organization's: not here
    await ai_call(test_db, o, 9_000_000_000, at="2026-12-13T10:00:00Z")  # after the window
    theirs = await as_org(client, await shop(client, test_db))
    await ai_call(test_db, theirs, 9_000_000_000)  # another organization's

    found = await money(s)
    assert_named(found)
    assert found["cac_cost_scope"] == "ad_spend_and_ai"
    [ai] = found["ai_cost"]
    assert (ai["currency"], ai["cost_nanos"], ai["cost_minor"], ai["calls"]) == (
        "USD",
        2_500_000_004,
        250,
        2,
    )
    assert (ai["value"]["kpi"], ai["value"]["value"], ai["value"]["classification"]) == (
        "ai_cost",
        "2.50",
        "calculated",
    )
    # Ad spend per new customer in rupees, the AI part in dollars beside it.
    cac, part = found["cac"], found["cac_ai"]
    assert (cac["value"], cac["currency"], cac["context"]["cost_scope"]) == (
        "100.00",
        "INR",
        "ad_spend",
    )
    assert any("AI is billed in USD" in n for n in cac["notes"])
    assert (part["kpi"], part["value"], part["currency"], part["context"]["cost_scope"]) == (
        "cac",
        "1.25",
        "USD",
        "ai",
    )
    assert found["mer"]["context"]["cost_scope"] == "ad_spend"

    # Sample numbers count no AI: the calls are real money, the customers are not.
    demo = await money(s, "&data_realm=demo")
    assert (demo["ai_cost"], demo["cac_ai"]) == ([], None)

    # In one currency the cost is one total: ads in dollars and AI in dollars.
    u = await shop(client, test_db)
    uo = await as_org(client, u)
    key = await u.issue()
    body = {
        "orders": [
            order("U-1", ordered_at="2026-12-10T10:00:00Z", currency="USD", customer={"id": "a"}),
            order("U-2", ordered_at="2026-12-11T10:00:00Z", currency="USD", customer={"id": "b"}),
        ]
    }
    assert (await u.send(key, "orders", body)).json()["created"] == 2
    google = await connect(client, uo, "simulated_google_ads")
    await spend(test_db, uo, google, ("g1", date(2026, 12, 10), 1_000), currency="USD")
    await ai_call(test_db, uo, 3_000_000_000)
    one = await money(u)
    assert_named(one)
    assert (one["cac"]["value"], one["cac"]["currency"]) == ("6.50", "USD")
    assert one["cac"]["context"]["cost_scope"] == "ad_spend_and_ai"
    assert one["cac_ai"] is None
    assert one["mer"]["value"] == "2500.00"  # MER stays sales over ad spend

    # The brand's AI alone, with no ad spend, still costs something per new customer.
    n = await shop(client, test_db)
    no = await as_org(client, n)
    key = await n.issue()
    body = {
        "orders": [
            order("N-1", ordered_at="2026-12-10T10:00:00Z", currency="USD", customer={"id": "z"})
        ]
    }
    assert (await n.send(key, "orders", body)).json()["created"] == 1
    await ai_call(test_db, no, 1_000_000_000)
    alone = await money(n)
    assert (alone["cac"]["value"], alone["cac"]["currency"]) == ("1.00", "USD")
    assert alone["mer"]["reason"] == "No ad spend was recorded for these days."


@pytest.mark.integration
async def test_sample_numbers_say_they_leave_ai_out_of_the_cost_to_win_a_customer(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Sample numbers count no AI use (it is real money): the cost to win a customer says
    so, and does not claim that no AI was used."""
    s = await shop(client, test_db)
    o = await as_org(client, s)
    r = await client.post(
        f"{s.base}/orders/demo", json={"days": 30}, headers=auth(s.owner, mfa=True)
    )
    assert r.status_code == 200, r.text
    meta = await connect(client, o, "simulated_meta_ads")
    found = await s.get("/commercial?days=30&data_realm=demo")
    yesterday = date.fromisoformat(found["last_day"])
    await spend(
        test_db,
        o,
        meta,
        ("m1", yesterday, 50_000),
        today=yesterday + timedelta(days=9),
        realm="demo",
    )
    found = await s.get("/commercial?days=30&data_realm=demo")
    cac = found["cac"]
    assert cac["status"] == "ok", cac
    assert "Sample numbers count no AI use: it is real money." in cac["notes"]
    assert not any("No AI use was recorded" in n for n in cac["notes"])


def test_a_last_day_of_today_or_later_is_yesterday() -> None:
    """Full days only (tester-b 7): today is not over, and the future has not happened."""
    now = datetime(2026, 12, 24, 6, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    yesterday = date(2026, 12, 23)
    for last in (date(2026, 12, 24), date(2026, 12, 31), None):
        win = commercial.window(7, "Asia/Kolkata", now, last)
        assert (win.first, win.last) == (date(2026, 12, 17), yesterday), last
    assert commercial.window(7, "Asia/Kolkata", now, date(2026, 12, 12)).last == date(2026, 12, 12)


@pytest.mark.integration
async def test_spend_read_for_only_some_days_says_so_on_every_figure_divided_by_it(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Days the ad accounts sent nothing for are unknown, not zero (rule 6): the spend and
    every ratio over it say how many days it covers (tester-b 2, tester-e 2)."""
    s = await shop(client, test_db)
    o = await as_org(client, s)
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(
        test_db, o, meta, ("m1", date(2026, 12, 10), 10_000), ("m1", date(2026, 12, 11), 10_000)
    )
    key = await s.issue()
    body = {
        "orders": [
            order(
                "P-1",
                ordered_at="2026-12-10T10:00:00Z",
                value_minor=100_000,
                margin_minor=30_000,
                customer={"id": "c-1"},
                touchpoints=[{"occurred_at": "2026-12-10T09:00:00Z", "fbclid": "f-1"}],
            )
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 1
    note = commercial.spend_coverage(7, 2)
    assert note is not None
    assert note.startswith("Ad spend covers 2 of 7 days only")
    found = await money(s)
    assert found["mer"]["value"] == "5.00"
    roas = {r["model"]: r["value"] for r in found["roas"]}
    for v in (
        found["spend"][0]["value"],
        found["mer"],
        found["cac"],
        found["contribution"],
        roas["last_touch"],
    ):
        assert v["status"] == "ok", v
        assert note in v["notes"], v

    # Every day read: nothing to say.
    days = [("m1", date(2026, 12, d), 1_000) for d in (6, 7, 8, 9, 12)]
    await spend(test_db, o, meta, *days)
    whole = await money(s)
    assert not any("Ad spend covers" in n for n in whole["mer"]["notes"])
    assert commercial.spend_coverage(7, 7) is None
    assert commercial.spend_coverage(7, 0) is None


@pytest.mark.integration
async def test_refunds_made_today_wait_like_today_s_orders(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """A full-days total does not move with a refund made today (tester-e 6), while a later
    refund of an older order still counts against that order's window. Sales, margin and
    the sales credited to channels all agree."""
    s = await shop(client, test_db)
    key = await s.issue()
    now = datetime.now(ZoneInfo("UTC")).replace(microsecond=0)
    refunds = [
        {"external_id": "R-in", "amount_minor": 10_000, "refunded_at": "2026-12-11T10:00:00Z"},
        # After the window's last day (12 Dec, Asia/Kolkata), before today: it counts.
        {"external_id": "R-out", "amount_minor": 20_000, "refunded_at": "2026-12-12T19:00:00Z"},
        # Today: not in yet.
        {"external_id": "R-now", "amount_minor": 5_000, "refunded_at": now.isoformat()},
    ]
    body = {
        "orders": [
            order(
                "F-1",
                ordered_at="2026-12-10T10:00:00Z",
                value_minor=100_000,
                margin_minor=40_000,
                refunds=refunds,
                touchpoints=[{"occurred_at": "2026-12-10T09:00:00Z", "fbclid": "f-1"}],
            )
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 1
    found = await money(s)
    [line] = found["revenue"]
    assert (line["refunded_minor"], line["net_minor"]) == (30_000, 70_000)
    # The margin keeps its share of 700.00 of 1000.00.
    assert line["margin_minor"] == 28_000
    report = await s.get(
        "/attribution?model=last_touch&start=2026-12-05T18:30:00Z&end=2026-12-12T18:30:00Z"
    )
    assert sum(c["credited_minor"] for c in report["by_channel"]) == 70_000, report
    sales = await s.get("/revenue?start=2026-12-05T18:30:00Z&end=2026-12-12T18:30:00Z")
    assert sales["by_currency"][0]["refunded_minor"] == 30_000


@pytest.mark.integration
async def test_a_missing_margin_names_the_payment_link_payments(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """A payment-link payment never carries a margin: "Left after costs" says that is why
    (tester-b 8)."""
    s = await shop(client, test_db)
    o = await as_org(client, s)
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 10_000))
    key = await s.issue()
    body = {
        "orders": [
            order(
                "S-1", ordered_at="2026-12-10T10:00:00Z", value_minor=50_000, margin_minor=10_000
            ),
            order("L-1", ordered_at="2026-12-10T11:00:00Z", value_minor=49_900),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 2
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE customer_order SET source = 'paylink' WHERE external_id = 'L-1'")
        )
    found = await money(s)
    assert found["contribution"]["reason"] == (
        "A margin is not given for every order (1 of 2 have one). 1 of the orders without "
        "one is a payment through a payment link, which never carries a margin."
    )


@pytest.mark.integration
async def test_ad_spend_uploaded_by_hand_counts_where_no_account_reported(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Spend uploaded to a manual source counts on Money as on Results; a day a connected
    account reported for the same channel keeps the account's number, never both."""
    from tests.test_api_measurement import inr, source, upload

    s = await shop(client, test_db)
    o = await as_org(client, s)
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 10_000))
    sheet = await source(client, s.base, s.owner, name="Agency sheet", channel="meta_ads")
    r = await upload(
        client,
        s.base,
        s.owner,
        sheet["id"],
        [
            # The account reported 10 Dec: this one is left out.
            inr("spend", 50_000, date(2026, 12, 10), channel="meta_ads"),
            inr("spend", 20_000, date(2026, 12, 11), channel="meta_ads"),
            inr("spend", 30_000, date(2026, 12, 9), channel="google_ads"),
            # Outside the window (6..12 Dec).
            inr("spend", 99_000, date(2026, 12, 1), channel="google_ads"),
        ],
    )
    assert r.status_code == 201, r.text
    found = await money(s)
    [spent] = found["spend"]
    assert (spent["confirmed_minor"], spent["estimated_minor"]) == (60_000, 0)
    assert [(c["channel"], c["confirmed_minor"]) for c in spent["by_channel"]] == [
        ("google_ads", 30_000),
        ("meta_ads", 30_000),
    ]
    assert any("uploaded by hand" in n for n in spent["value"]["notes"])
    # Three days of seven have spend (9, 10 and 11 Dec), and the page says so.
    assert any("covers 3 of 7 days" in n for n in spent["value"]["notes"])
