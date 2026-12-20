"""The results overview (Reach and Results review, idea 1): a brand's key numbers for the last
full days against the same number of days before, with the change in percent. Objective
KPIs come first and are always shown; common ones only with data; money KPIs are left to
the Money page; missing is never zero; another organization's readings are never counted."""

from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient

from mos.core.storage import S3ObjectStore
from mos.measurement import comparison
from mos.measurement.values import MetricValue
from tests.conftest import DbHandles
from tests.helpers import auth, first_brand, make_client, new_org, new_sub
from tests.test_api_measurement import obs, source, upload

LAST = date(2026, 11, 14)  # now: 8 to 14 Nov; before: 1 to 7 Nov


def mv(value: str | None, *, kpi: str = "impressions", currency: str | None = None) -> MetricValue:
    return MetricValue(
        kpi=kpi,
        version=1,
        status="ok" if value is not None else "unavailable",
        value=value,
        unit="currency" if currency else "count",
        currency=currency,
        classification="measured" if value is not None else "unavailable",
        reason=None if value is not None else "no data",
        period=(LAST - timedelta(days=6), LAST),
    )


def test_the_change_is_in_percent_and_never_from_a_missing_or_zero_period() -> None:
    up = comparison.change(mv("150"), mv("100"), "higher_is_better")
    assert (up.value.value, up.value.classification, up.movement, up.better) == (
        "50.0",
        "calculated",
        "up",
        True,
    )
    assert up.value.kpi == "impressions_change"
    assert up.value.context["method"] == "compare@1"
    # A cost that rose is worse.
    worse = comparison.change(mv("12.50"), mv("10.00"), "lower_is_better")
    assert (worse.value.value, worse.better) == ("25.0", False)
    # A range KPI (and money spent) is not judged.
    assert comparison.change(mv("1"), mv("2"), "target_range").better is None
    # From a negative number (a loss) to less of a loss is up.
    assert comparison.change(mv("-50"), mv("-100"), "higher_is_better").value.value == "50.0"
    flat = comparison.change(mv("100"), mv("100"), "higher_is_better")
    assert (flat.value.value, flat.movement, flat.better) == ("0.0", "flat", None)
    for now, before, why in (
        (mv(None), mv("10"), "This period has no value"),
        (mv("10"), mv(None), "The period before has no value"),
        (mv("10"), mv("0"), "The period before was zero"),
        (mv("10", currency="INR"), mv("10", currency="USD"), "different currencies"),
    ):
        out = comparison.change(now, before, "higher_is_better")
        assert (out.value.status, out.value.value, out.movement) == ("unavailable", None, "unknown")
        assert out.value.reason
        assert why in out.value.reason
    assert Decimal(comparison.change(mv("1"), mv("3"), "higher_is_better").value.value or 0) == (
        Decimal("-66.7")
    )


def test_two_periods_are_the_same_length_and_touch() -> None:
    p = comparison.periods(30, date(2026, 12, 19))
    assert (p.first, p.last) == (date(2026, 11, 20), date(2026, 12, 19))
    assert (p.before_first, p.before_last) == (date(2026, 10, 21), date(2026, 11, 19))
    with pytest.raises(ValueError, match="at least 1"):
        comparison.periods(0, date(2026, 12, 19))


# --- over the API ------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def brand(client: AsyncClient) -> tuple[str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand_id = await first_brand(client, owner, org["id"])
    return owner, f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


def day(n: int) -> date:
    """Day ``n`` of November 2026."""
    return date(2026, 11, n)


async def overview(client: AsyncClient, base: str, sub: str, **params: Any) -> Any:
    query = {"days": 7, "last_day": LAST.isoformat(), **params}
    r = await client.get(f"{base}/measurement/overview", params=query, headers=auth(sub))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.integration
async def test_the_overview_compares_each_number_with_the_days_before(
    client: AsyncClient,
) -> None:
    owner, base = await brand(client)
    empty = await overview(client, base, owner)
    assert (empty["items"], empty["on_money_page"]) == ([], [])
    assert (empty["first_day"], empty["last_day"]) == ("2026-11-08", "2026-11-14")
    assert (empty["before_first_day"], empty["before_last_day"]) == ("2026-11-01", "2026-11-07")

    src = await source(client, base, owner)
    readings = [
        obs("impressions", 400, day(2)),
        obs("clicks", 0, day(2)),
        obs("impressions", 600, day(6)),
        obs("clicks", 20, day(6)),
        obs("impressions", 1500, day(10)),
        obs("clicks", 30, day(10)),
        # Sessions only in the days before: this period is unavailable, not zero.
        obs("sessions", 80, day(3)),
        # Outside both periods: never counted.
        obs("impressions", 99_999, day(15)),
    ]
    assert (await upload(client, base, owner, src["id"], readings)).status_code == 201

    # An active objective targets qualified leads (no data) and MER (a money KPI).
    goal = await client.post(
        f"{base}/objectives",
        json={
            "name": "Leads",
            "category": "sales",
            "priority": 1,
            "timeframe_start": "2026-01-01",
            "timeframe_end": "2026-12-31",
        },
        headers=auth(owner),
    )
    assert goal.status_code == 201, goal.text
    for key in ("qualified_leads", "mer"):
        r = await client.put(
            f"{base}/objectives/{goal.json()['id']}/targets",
            json={"kpi_key": key, "target_value": "10", "baseline_unavailable_reason": "new"},
            headers=auth(owner),
        )
        assert r.status_code == 200, r.text

    found = await overview(client, base, owner)
    assert found["method"] == "overview@1"
    assert found["on_money_page"] == ["mer"]
    by_key = {i["kpi"]: i for i in found["items"]}
    # The objective's KPI first, then common ones with data, in their order.
    assert [i["kpi"] for i in found["items"]] == [
        "qualified_leads",
        "impressions",
        "ctr",
        "sessions",
    ]
    leads = by_key["qualified_leads"]
    assert (leads["targeted"], leads["now"]["status"], leads["change"]["status"]) == (
        True,
        "unavailable",
        "unavailable",
    )
    imp = by_key["impressions"]
    assert (imp["now"]["value"], imp["before"]["value"]) == ("1500", "1000")
    assert (imp["change"]["value"], imp["movement"], imp["better"]) == ("50.0", "up", True)
    assert imp["change"]["classification"] == "calculated"
    assert imp["now"]["period"] == ["2026-11-08", "2026-11-14"]
    assert imp["before"]["period"] == ["2026-11-01", "2026-11-07"]
    assert imp["days_with_data"] == 1
    ctr = by_key["ctr"]
    assert (ctr["now"]["value"], ctr["before"]["value"], ctr["movement"]) == (
        "2.00",
        "2.00",
        "flat",
    )
    sessions = by_key["sessions"]
    assert sessions["now"]["status"] == "unavailable"
    assert sessions["change"]["reason"].startswith("This period has no value")

    # Demo readings are their own: the live overview's numbers are not in them.
    demo = await overview(client, base, owner, realm="demo")
    assert [i["kpi"] for i in demo["items"]] == ["qualified_leads"]

    r = await client.get(f"{base}/measurement/overview", params={"days": 14}, headers=auth(owner))
    assert r.status_code == 422, r.text

    # Another organization sees neither the brand nor its numbers.
    stranger, other = await brand(client)
    r = await client.get(f"{base}/measurement/overview", headers=auth(stranger))
    assert r.status_code in (403, 404), r.text
    assert (await overview(client, other, stranger))["items"] == []
