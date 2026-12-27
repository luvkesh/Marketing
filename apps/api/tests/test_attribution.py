"""Touchpoints and attribution of first-party orders (backlog 7.6.2), and P7 exit 4: no
cross-platform conversion sum (a registry rule every KPI version obeys, and the per-platform
report with no total)."""

import dataclasses
import random
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from hypothesis import given
from hypothesis import strategies as st

from mos.commerce import attribution, utm
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.measurement.engine import InputRow, calculate
from mos.measurement.registry import PLATFORM_REPORTED, registry
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_api_measurement import inr, obs, source, upload
from tests.test_commerce_ingest import Shop, order, shop

WINDOW = "start=2026-12-01T00:00:00Z&end=2026-12-31T00:00:00Z"


# --- links and shares (unit) -----------------------------------------------------------------


def test_our_links_are_tagged_the_same_way_every_time() -> None:
    campaign, content = uuid4(), uuid4()
    url = "https://fares.example/goa?ref=home&utm_source=old&utm_campaign=x"
    tagged = utm.tag(
        url, source="instagram", medium="social", campaign_id=campaign, content_id=content
    )
    assert tagged == utm.tag(
        url, source="instagram", medium="social", campaign_id=campaign, content_id=content
    )
    assert tagged == (
        "https://fares.example/goa?ref=home&utm_source=instagram&utm_medium=social"
        f"&utm_campaign=mos-{campaign}&utm_content=mos-{content}"
    )
    touch = utm.read({}, tagged)
    assert (touch.channel, touch.campaign_ref, touch.content_ref) == (
        "instagram",
        campaign,
        content,
    )
    with pytest.raises(ValueError, match="http"):
        utm.tag("javascript:alert(1)", source="x", medium="y", campaign_id=campaign)


def test_a_click_id_names_its_platform_and_others_links_are_not_ours() -> None:
    touch = utm.read({"utm_source": "Newsletter"}, "https://x.example/?gclid=abc&utm_campaign=sale")
    assert (touch.channel, touch.click_id_kind, touch.click_id) == ("google_ads", "gclid", "abc")
    assert touch.campaign_ref is None
    assert utm.read({"fbclid": "f1"}).channel == "meta_ads"
    assert utm.read({"utm_source": "News Letter!"}).channel == "news_letter"
    assert utm.read({}).channel == "untagged"
    assert utm.ours("mos-not-a-uuid") is None


def test_shares_follow_the_model() -> None:
    assert attribution.shares("first_touch", 3) == [(0, 1, 1)]
    assert attribution.shares("last_touch", 3) == [(2, 1, 1)]
    assert attribution.shares("linear", 3) == [(0, 1, 3), (1, 1, 3), (2, 1, 3)]
    assert attribution.shares("linear", 0) == []


@given(st.integers(min_value=0, max_value=10**12), st.integers(min_value=1, max_value=20))
def test_an_order_split_in_whole_units_adds_up_exactly(amount: int, parts: int) -> None:
    split = attribution.split(amount, [(1, parts)] * parts)
    assert sum(split) == amount
    assert max(split) - min(split) <= 1


# --- P7 exit 4: the registry rule --------------------------------------------------------------


def test_no_kpi_version_adds_platform_reported_conversions_across_platforms() -> None:
    checked = []
    for kpi in registry().versions():
        if not set(kpi.inputs) & PLATFORM_REPORTED:
            continue
        rows = [
            InputRow(
                {name: (100 if unit == "currency" else 5) for name, unit in kpi.inputs.items()},
                channel=channel,
                currency="INR",
            )
            for channel in ("meta_ads", "google_ads")
        ]
        context = dict.fromkeys(kpi.requires_context, "x")
        result = calculate(kpi, rows, context)
        assert result.status == "unavailable", kpi.ref
        assert "never added across platforms" in (result.reason or ""), kpi.ref
        assert calculate(kpi, rows[:1], context).status == "ok", kpi.ref
        checked.append(kpi.key)
    assert {
        "platform_conversions",
        "platform_attributed_revenue",
        "roas",
        "conversion_rate",
    } <= set(checked)


# --- attribution over the API ------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def report(s: Shop, model: str, extra: str = "") -> Any:
    return await s.get(f"/attribution?model={model}&{WINDOW}{extra}")


@pytest.mark.integration
async def test_each_model_credits_an_order_once_and_names_its_window(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    key = await s.issue()
    campaign = uuid4()
    ours = utm.tag(
        "https://fares.example/goa", source="instagram", medium="social", campaign_id=campaign
    )
    body = {
        "orders": [
            order(
                "T-1",
                ordered_at="2026-12-10T10:00:00Z",
                value_minor=900,
                touchpoints=[
                    {"occurred_at": "2026-12-09T10:00:00Z", "url": ours},
                    {"occurred_at": "2026-12-01T10:00:00Z", "gclid": "g-1"},
                    {"occurred_at": "2026-12-10T09:00:00Z", "fbclid": "f-1"},
                    # Older than the 30-day window: kept, never credited.
                    {"occurred_at": "2026-10-01T10:00:00Z", "utm_source": "newsletter"},
                ],
            ),
            order("T-2", ordered_at="2026-12-11T10:00:00Z", value_minor=500),
        ]
    }
    assert (await s.send(key, "orders", body)).json()["created"] == 2

    first = await report(s, "first_touch")
    assert (first["status"], first["method"], first["lookback_days"]) == ("ok", "attribution@1", 30)
    assert (first["orders"], first["orders_with_touchpoints"], first["coverage_percent"]) == (
        2,
        1,
        "50.0",
    )
    assert [(c["key"], c["credited_minor"]) for c in first["by_channel"]] == [("google_ads", 900)]
    assert [(c["currency"], c["credited_minor"], c["orders"]) for c in first["unattributed"]] == [
        ("INR", 500, 1)
    ]
    assert any("not incremental" in line for line in first["limitations"])
    last = await report(s, "last_touch")
    assert [(c["key"], c["credited_minor"]) for c in last["by_channel"]] == [("meta_ads", 900)]

    # An even split needs 60% of orders with a touchpoint by default; here it is 50%.
    linear = await report(s, "linear")
    assert (linear["status"], linear["classification"]) == ("unavailable", "unavailable")
    assert linear["reason"] == (
        "Only 50.0% of orders came with a visit we can trace; shared equally is shown from 60%."
    )
    assert linear["by_channel"] == []
    r = await client.put(
        f"{s.base}/attribution-settings",
        json={"linear_min_coverage_percent": 50},
        headers=auth(s.admin),
    )
    assert r.status_code == 200, r.text
    linear = await report(s, "linear")
    assert linear["status"] == "ok"
    assert sorted((c["key"], c["credited_minor"]) for c in linear["by_channel"]) == [
        ("google_ads", 300),
        ("instagram", 300),
        ("meta_ads", 300),
    ]
    assert [(c["key"], c["credited_minor"]) for c in linear["by_campaign"]] == [
        (str(campaign), 300)
    ]

    # A refund lowers what is credited with no recalculation; touchpoints sent again are ignored.
    refund = {"external_id": "R-1", "amount_minor": 301, "refunded_at": "2026-12-12T10:00:00Z"}
    again = order("T-1", ordered_at="2026-12-10T10:00:00Z", value_minor=900, refunds=[refund])
    again["touchpoints"] = [{"occurred_at": "2026-12-09T10:00:00Z", "utm_source": "other"}]
    assert (await s.send(key, "orders", {"orders": [again]})).json()["updated"] == 1
    linear = await report(s, "linear")
    assert sorted(c["credited_minor"] for c in linear["by_channel"]) == [199, 200, 200]
    assert sum(c["credited_minor"] for c in linear["by_channel"]) == 599
    assert {c["key"] for c in linear["by_channel"]} == {"google_ads", "instagram", "meta_ads"}

    # Demo orders are reported only in the demo realm; another organization sees none.
    assert (await report(s, "last_touch", "&data_realm=demo"))["orders"] == 0
    other = await shop(client, test_db)
    r = await client.get(f"{other.base}/attribution?{WINDOW}", headers=auth(s.owner))
    assert r.status_code in (403, 404)
    r = await client.put(
        f"{s.base}/attribution-settings",
        json={"linear_min_coverage_percent": 10},
        headers=auth((await shop(client, test_db)).owner),
    )
    assert r.status_code in (403, 404)


@pytest.mark.integration
async def test_platform_reported_conversions_stay_per_platform(
    client: AsyncClient, test_db: DbHandles
) -> None:
    s = await shop(client, test_db)
    for channel, conversions, revenue in (("meta_ads", 7, 70_000), ("google_ads", 5, 40_000)):
        src = await source(client, s.base, s.owner, name=f"{channel} export", channel=channel)
        r = await upload(
            client,
            s.base,
            s.owner,
            src["id"],
            [
                obs("conversions", conversions, date(2026, 12, 5)),
                inr("attributed_revenue", revenue, date(2026, 12, 5)),
            ],
        )
        assert r.status_code == 201, r.text
    found = await s.get("/attribution/platform-reported?start=2026-12-01&end=2026-12-31")
    assert "never added together" in found["note"]
    assert [
        (p["channel"], p["label"], p["conversions"]["value"], p["revenue"]["value"])
        for p in found["platforms"]
    ] == [
        ("google_ads", "platform_reported", "5", "400.00"),
        ("meta_ads", "platform_reported", "7", "700.00"),
    ]
    assert "total" not in found
    # Asked for across channels, the registry KPI refuses: no cross-platform sum.
    r = await client.post(
        f"{s.base}/measurement/calculations",
        json={
            "kpi": "platform_conversions",
            "period_start": "2026-12-01",
            "period_end": "2026-12-31",
        },
        headers=auth(s.owner),
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "unavailable"
    assert "never added across platforms" in r.json()["reason"]
    # The first-party report never includes them.
    assert (await report(s, "last_touch"))["orders"] == 0


@pytest.mark.integration
async def test_with_no_dates_every_sales_section_counts_the_same_days_as_revenue(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """The Sales page asks without dates: credits and platform counts cover the same 30
    full days in the brand's zone as the totals above them, not a rolling 30 x 24 hours."""
    s = await shop(client, test_db)
    revenue = await s.get("/revenue")
    credit = await s.get("/attribution")
    assert (credit["start"], credit["end"]) == (revenue["start"], revenue["end"])
    platforms = await s.get("/attribution/platform-reported")
    assert platforms["start"] == revenue["start"][:10]
    last = date.fromisoformat(revenue["end"][:10]) - timedelta(days=1)
    assert platforms["end"] == last.isoformat()
    assert (
        date.fromisoformat(platforms["end"]) - date.fromisoformat(platforms["start"])
    ).days == 29


@given(
    st.integers(min_value=-(10**12), max_value=10**12),
    st.integers(min_value=1, max_value=7),
    st.integers(min_value=1, max_value=7),
)
def test_a_one_part_split_is_the_same_in_whole_numbers(amount: int, num: int, den: int) -> None:
    """``split`` takes a short cut for one part (first and last touch): the same result as
    the decimal rule."""
    exact = Decimal(amount) * num / den
    whole = int(exact.to_integral_value(rounding="ROUND_FLOOR"))
    expected = whole + 1 if amount - whole > 0 else whole
    assert attribution.split(amount, [(num, den)]) == [expected]


@pytest.mark.integration
async def test_all_models_read_together_credit_what_each_order_came_with(
    client: AsyncClient, test_db: DbHandles
) -> None:
    """``reports`` (all models, one read of the window) and ``report_and_campaigns`` give
    what each order's eligible touchpoints say, worked out here order by order, and the
    same as one model at a time."""
    s = await shop(client, test_db)
    key = await s.issue()
    rng = random.Random(3)  # noqa: S311 (test data, not a secret)
    campaigns = [uuid4(), uuid4()]
    # Orders over a few days either side of the window (none in the future).
    start = datetime(2026, 11, 15, tzinfo=UTC)
    end = datetime(2026, 12, 15, tzinfo=UTC)
    # (currency, net, margin or None, eligible channels and campaigns, oldest first)
    sent: list[tuple[str, int, int | None, list[tuple[str, UUID | None]]]] = []
    orders: list[dict[str, Any]] = []
    for i in range(40):
        at = start + timedelta(hours=rng.randrange(-24 * 5, 24 * 35))
        value = rng.randrange(0, 90_000)
        refunded = rng.choice((0, 0, value // 3, value))
        margin = rng.choice((None, rng.randrange(-5_000, 20_000)))
        currency = rng.choice(("INR", "INR", "USD"))
        touches: list[tuple[datetime, dict[str, str], tuple[str, UUID | None]]] = []
        for j in range(rng.randrange(0, 4)):
            when = at - timedelta(hours=rng.randrange(0, 24 * 40))
            kind = rng.randrange(3)
            if kind == 0:
                touches.append((when, {"gclid": f"g-{i}-{j}"}, ("google_ads", None)))
            elif kind == 1:
                touches.append((when, {"fbclid": f"f-{i}-{j}"}, ("meta_ads", None)))
            else:
                c = rng.choice(campaigns)
                url = utm.tag(
                    "https://fares.example/goa", source="instagram", medium="social", campaign_id=c
                )
                touches.append((when, {"url": url}, ("instagram", c)))
        body = order(
            f"R-{i}",
            ordered_at=at.isoformat(),
            value_minor=value,
            currency=currency,
            touchpoints=[{"occurred_at": w.isoformat(), **t} for w, t, _ in touches],
        )
        if margin is not None:
            body["margin_minor"] = margin
        if refunded:
            body["refunds"] = [
                {"external_id": f"X-{i}", "amount_minor": refunded, "refunded_at": at.isoformat()}
            ]
        orders.append(body)
        if start <= at < end:
            in_lookback = sorted(
                ((w, who) for w, _, who in touches if at - attribution.LOOKBACK <= w <= at),
                key=lambda x: x[0],
            )
            kept = (
                None
                if margin is None
                else margin
                if value == 0
                else int(
                    (Decimal(margin) * (value - refunded) / value).to_integral_value(
                        rounding=ROUND_HALF_EVEN
                    )
                )
            )
            sent.append((currency, value - refunded, kept, [who for _, who in in_lookback]))
    r = await s.send(key, "orders", {"orders": orders})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 40, r.text

    brand = UUID(s.brand)
    async with tenant_session(OrgContext(UUID(s.org), "system", None), test_db.app_maker) as db:
        found = await attribution.reports(db, brand, start, end)
        for model in attribution.MODELS:
            got = found[model]
            alone = await attribution.report(db, brand, start, end, model)
            assert dataclasses.asdict(got) == dataclasses.asdict(alone)
            assert got.orders == len(sent)
            assert got.orders_with_touchpoints == sum(1 for *_, w in sent if w)
            channels: dict[tuple[str, str], int] = {}
            per_campaign: dict[tuple[UUID, str], list[int]] = {}
            loose: dict[str, int] = {}
            for currency, net, margin, eligible in sent:
                if not eligible:
                    loose[currency] = loose.get(currency, 0) + net
                    continue
                parts = [(n, d) for _, n, d in attribution.shares(model, len(eligible))]
                picked = [eligible[i] for i, _, _ in attribution.shares(model, len(eligible))]
                amounts = attribution.split(net, parts)
                margins = attribution.split(margin, parts) if margin is not None else None
                for k, (amount, (channel, ref)) in enumerate(zip(amounts, picked, strict=True)):
                    channels[(channel, currency)] = channels.get((channel, currency), 0) + amount
                    if ref is not None:
                        line = per_campaign.setdefault((ref, currency), [0, 0])
                        line[0] += amount
                        line[1] += margins[k] if margins is not None else 0
            if got.status == "ok":
                assert {(c.key, c.currency): c.credited_minor for c in got.by_channel} == channels
                assert {c.currency: c.credited_minor for c in got.unattributed} == loose
            else:
                assert model == "linear"
                assert got.reason is not None
            report, credits = await attribution.report_and_campaigns(db, brand, start, end, model)
            assert dataclasses.asdict(report) == dataclasses.asdict(got)
            alone_credits = await attribution.by_campaign(db, brand, start, end, model)
            if got.status == "ok":
                assert credits == alone_credits
                assert {
                    (c.campaign_ref, c.currency): [c.credited_minor, c.margin_minor]
                    for c in credits
                } == per_campaign
            else:
                assert credits == []
        assert found["first_touch"].status == "ok"
        assert found["first_touch"].by_campaign
        assert found["first_touch"].unattributed
        # Another realm and a window with no orders: unavailable, not zero.
        demo = await attribution.reports(db, brand, start, end, realm="demo")
        assert {m: r.status for m, r in demo.items()} == dict.fromkeys(
            attribution.MODELS, "unavailable"
        )
        assert all(r.coverage_percent is None for r in demo.values())
