"""Money comparisons (Reach and Results review, idea 8): the money summary against the window
just before it, figure by figure, and money per campaign (ad spend, sales credited, return
on ad spend, profit after ad spend). Every number is a MetricValue; a figure missing in a
window is unavailable there, never zero; spend is not judged good or bad; another
organization's orders and spend are never counted."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from mos.ads import money as campaign_money
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.test_ad_campaigns import body as ad_body
from tests.test_ad_campaigns import draft
from tests.test_api_governance import Org
from tests.test_budget_spend import connect
from tests.test_calendar import team
from tests.test_commerce_ingest import Shop, order, shop
from tests.test_commercial import LAST, as_org, spend
from tests.test_publications import approved_adaptation

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def rows(found: Any) -> dict[str, Any]:
    return {r["key"]: r for r in found["rows"]}


async def test_each_figure_is_compared_with_the_window_before(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    o = await as_org(client, s)
    key = await s.issue()
    orders = [
        # The window before: 29 Nov to 5 Dec.
        order("B-1", ordered_at="2026-12-01T10:00:00Z", value_minor=50_000, margin_minor=10_000),
        # This window: 6 to 12 Dec.
        order("N-1", ordered_at="2026-12-10T10:00:00Z", value_minor=60_000, margin_minor=12_000),
        order("N-2", ordered_at="2026-12-11T10:00:00Z", value_minor=40_000, margin_minor=8_000),
    ]
    assert (await s.send(key, "orders", {"orders": orders})).json()["created"] == 3
    meta = await connect(client, o, "simulated_meta_ads")
    await spend(test_db, o, meta, ("m1", date(2026, 12, 10), 20_000))

    found = await s.get(f"/commercial/compare?days=7&last_day={LAST}")
    assert (found["first_day"], found["last_day"]) == ("2026-12-06", LAST)
    assert (found["before_first_day"], found["before_last_day"]) == ("2026-11-29", "2026-12-05")
    by = rows(found)
    assert list(by)[:3] == ["sales:INR", "orders:INR", "spend:INR"]
    sales = by["sales:INR"]
    assert (sales["now"]["value"], sales["before"]["value"]) == ("1000.00", "500.00")
    assert (sales["change"]["value"], sales["movement"], sales["better"]) == ("100.0", "up", True)
    assert sales["change"]["classification"] == "calculated"
    assert sales["before"]["period"] == ["2026-11-29", "2026-12-05"]
    count = by["orders:INR"]
    assert (count["now"]["value"], count["before"]["value"], count["change"]["value"]) == (
        "2",
        "1",
        "100.0",
    )
    # No spend in the window before: unavailable there, never zero, and no change.
    spent = by["spend:INR"]
    assert (spent["now"]["value"], spent["before"]["status"]) == ("200.00", "unavailable")
    assert spent["before"]["reason"] == "No ad spend was recorded for these days."
    assert (spent["change"]["status"], spent["better"]) == ("unavailable", None)
    assert by["mer"]["now"]["value"] == "5.00"
    assert by["mer"]["before"]["status"] == "unavailable"
    assert {"cac", "contribution", "roas:first_touch", "roas:last_touch", "roas:linear"} <= set(by)
    for r in found["rows"]:
        for v in (r["now"], r["before"], r["change"]):
            assert (v["status"] == "ok") == (v["value"] is not None), r
            assert v["status"] == "ok" or v["reason"], r

    # Sample numbers never mix with real ones.
    demo = rows(await s.get(f"/commercial/compare?days=7&last_day={LAST}&data_realm=demo"))
    assert "sales:INR" not in demo
    assert demo["mer"]["now"]["status"] == "unavailable"

    r = await client.get(f"{s.base}/commercial/compare?days=14", headers=auth(s.owner))
    assert r.status_code == 422, r.text
    stranger = await shop(client, test_db)
    r = await client.get(f"{s.base}/commercial/compare", headers=auth(stranger.owner))
    assert r.status_code in (403, 404), r.text


async def test_money_per_campaign_has_spend_credited_sales_and_profit(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    owner = t.subs["owner"]
    o = Org(owner, UUID(t.org), UUID(t.brand), await user_id_of(client, owner))
    s = Shop(client, t.org, t.brand, owner, t.subs["marketer"])
    campaign = await t.made(
        "marketer",
        "POST",
        "/campaigns",
        {"name": "Monsoon", "campaign_type": "seasonal", "start_date": "2026-12-01"},
    )
    acct = await connect(client, o, "simulated_meta_ads")
    adaptation = await approved_adaptation(t, test_db)
    r = await draft(t, ad_body({"id": str(acct.id)}, adaptation, campaign_id=campaign["id"]))
    assert r.status_code == 201, r.text
    ad = r.json()["campaign"]
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE ad_campaign SET platform_ref = 'm-camp' WHERE id = :id"), {"id": ad["id"]}
        )
    await spend(
        test_db,
        o,
        acct,
        ("m-camp", date(2026, 12, 10), 30_000),
        # A platform campaign that is none of ours.
        ("m-other", date(2026, 12, 10), 5_000),
    )
    key = await s.issue()
    tagged = {
        "occurred_at": "2026-12-10T09:00:00Z",
        "utm_source": "facebook",
        "utm_medium": "paid_social",
        "utm_campaign": f"mos-{campaign['id']}",
    }
    orders = [
        order(
            "C-1",
            ordered_at="2026-12-10T10:00:00Z",
            value_minor=60_000,
            margin_minor=12_000,
            touchpoints=[tagged],
        ),
        order(
            "C-2",
            ordered_at="2026-12-11T10:00:00Z",
            value_minor=40_000,
            margin_minor=8_000,
            touchpoints=[{"occurred_at": "2026-12-11T09:00:00Z", "utm_source": "newsletter"}],
        ),
    ]
    assert (await s.send(key, "orders", {"orders": orders})).json()["created"] == 2

    found = await s.get(f"/commercial/campaigns?days=7&last_day={LAST}")
    assert (found["method"], found["model"], found["lookback_days"]) == (
        "campaign_money@1",
        "last_touch",
        30,
    )
    ours, loose = found["lines"]
    assert (ours["campaign_id"], ours["name"], ours["currency"], ours["orders"]) == (
        campaign["id"],
        "Monsoon",
        "INR",
        1,
    )
    assert ours["channels"] == ["meta_ads"]
    assert (ours["spend"]["kpi"], ours["spend"]["value"]) == ("ad_spend", "300.00")
    assert (ours["sales"]["kpi"], ours["sales"]["value"]) == (
        "first_party_attributed_revenue",
        "600.00",
    )
    assert ours["sales"]["context"]["attribution_model"] == "last_touch"
    assert (ours["roas"]["kpi"], ours["roas"]["value"]) == ("first_party_roas", "2.00")
    # 120.00 of margin credited, less 300.00 of ads.
    assert (ours["profit"]["kpi"], ours["profit"]["value"]) == (
        "contribution_after_ad_spend",
        "-180.00",
    )
    assert ours["spend"]["period"] == ["2026-12-06", LAST]
    # Ads that belong to no campaign: their spend, but no sale can be credited to them here
    # (that needs a campaign's tag), so the rest is unavailable with why, never zero.
    assert (loose["campaign_id"], loose["spend"]["value"]) == (None, "50.00")
    for v in (loose["sales"], loose["roas"], loose["profit"]):
        assert (v["status"], v["reason"]) == ("unavailable", campaign_money.NOT_IN_A_CAMPAIGN)

    # First touch credits the same single touch: the same answer.
    first = await s.get(f"/commercial/campaigns?days=7&last_day={LAST}&model=first_touch")
    assert first["lines"][0]["sales"]["value"] == "600.00"
    # No orders at all: credited sales are unavailable with why, never zero.
    empty = await s.get("/commercial/campaigns?days=7&last_day=2026-11-01")
    assert empty["lines"] == []
    early = await s.get("/commercial/campaigns?days=7&last_day=2026-12-10")
    [line] = [x for x in early["lines"] if x["campaign_id"] == campaign["id"]]
    assert line["sales"]["status"] == "ok"

    # Another organization sees nothing of it.
    stranger = await shop(client, test_db)
    r = await client.get(f"{s.base}/commercial/campaigns", headers=auth(stranger.owner))
    assert r.status_code in (403, 404), r.text
    other = await stranger.get(f"/commercial/campaigns?days=7&last_day={LAST}")
    assert other["lines"] == []


async def test_a_campaign_s_profit_needs_its_ad_spend_and_a_blocked_model_says_why(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """Missing spend is not zero: a campaign whose launched ads sent no spend has no profit
    after ads; one that has no ads spent nothing on them. A model that cannot credit sales
    says why, so an empty list does not read as no sales (tester-d 3, tester-b 4)."""
    t = await team(client, test_db)
    owner = t.subs["owner"]
    o = Org(owner, UUID(t.org), UUID(t.brand), await user_id_of(client, owner))
    s = Shop(client, t.org, t.brand, owner, t.subs["marketer"])
    made = {
        name: await t.made(
            "marketer",
            "POST",
            "/campaigns",
            {"name": name, "campaign_type": "seasonal", "start_date": "2026-12-01"},
        )
        for name in ("Advertised", "Organic")
    }
    acct = await connect(client, o, "simulated_meta_ads")
    adaptation = await approved_adaptation(t, test_db)
    r = await draft(
        t, ad_body({"id": str(acct.id)}, adaptation, campaign_id=made["Advertised"]["id"])
    )
    assert r.status_code == 201, r.text
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE ad_campaign SET platform_ref = 'm-silent' WHERE id = :id"),
            {"id": r.json()["campaign"]["id"]},
        )
    key = await s.issue()

    def tagged(name: str) -> dict[str, Any]:
        return {
            "occurred_at": "2026-12-10T09:00:00Z",
            "utm_source": "facebook",
            "utm_campaign": f"mos-{made[name]['id']}",
        }

    orders = [
        order(
            "A-1",
            ordered_at="2026-12-10T10:00:00Z",
            value_minor=60_000,
            margin_minor=12_000,
            touchpoints=[tagged("Advertised")],
        ),
        order(
            "O-1",
            ordered_at="2026-12-10T11:00:00Z",
            value_minor=40_000,
            margin_minor=8_000,
            touchpoints=[tagged("Organic")],
        ),
        # Three orders with no visit: 40% of orders have one, below the 60% shared equally
        # needs.
        *(
            order(f"X-{i}", ordered_at="2026-12-11T10:00:00Z", value_minor=1_000, margin_minor=100)
            for i in range(3)
        ),
    ]
    assert (await s.send(key, "orders", {"orders": orders})).json()["created"] == 5

    found = await s.get(f"/commercial/campaigns?days=7&last_day={LAST}")
    by = {line["name"]: line for line in found["lines"]}
    advertised, organic = by["Advertised"], by["Organic"]
    # Its ads were launched but sent no spend: the spend is unknown, so is the profit.
    assert advertised["sales"]["value"] == "600.00"
    assert (advertised["spend"]["status"], advertised["spend"]["reason"]) == (
        "unavailable",
        campaign_money.NO_SPEND,
    )
    assert (advertised["profit"]["status"], advertised["profit"]["reason"]) == (
        "unavailable",
        campaign_money.NO_SPEND,
    )
    # No launched ads: nothing spent on ads, so the profit is its credited margin.
    assert organic["spend"]["reason"] == campaign_money.NO_ADS
    assert (organic["profit"]["status"], organic["profit"]["value"]) == ("ok", "80.00")
    assert campaign_money.NO_ADS_NOTE in organic["profit"]["notes"]
    assert not any(n.startswith(campaign_money.CREDIT_BLOCKED) for n in found["notes"])

    linear = await s.get(f"/commercial/campaigns?days=7&last_day={LAST}&model=linear")
    assert linear["lines"] == []
    assert linear["notes"][0].startswith(campaign_money.CREDIT_BLOCKED), linear["notes"]
    assert "40" in linear["notes"][0]
