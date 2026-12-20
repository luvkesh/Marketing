"""Drops in key numbers and suggested fixes (owner's video note 10, ``dips@1``): a number that
moved its worse way by ten percent or more is a drop; one drop opens with the channel it fell
on, data checks, its unusual days and fixes from a fixed playbook. Missing is never zero,
demo stays apart, and other organizations see nothing."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient

from mos.measurement import comparison
from mos.measurement.registry import registry
from mos.reports import dips
from tests.helpers import auth, first_brand, new_org, new_sub
from tests.test_api_measurement import client, obs, source, upload  # noqa: F401
from tests.test_results_overview import mv

LAST = date(2026, 11, 30)  # now: 24 to 30 Nov; before: 17 to 23 Nov


def kpi(key: str) -> Any:
    found = registry().get(key)
    assert found is not None
    return found


def test_a_drop_is_ten_percent_the_worse_way() -> None:
    fell = comparison.change(mv("85"), mv("100"), "higher_is_better")
    assert (dips.worse_by(fell), dips.severity(fell)) == (Decimal("15.0"), "drop")
    big = comparison.change(mv("70"), mv("100"), "higher_is_better")
    assert dips.severity(big) == "big"
    # Under ten percent, a move the better way, or a cost that fell is no drop.
    assert dips.severity(comparison.change(mv("95"), mv("100"), "higher_is_better")) is None
    assert dips.severity(comparison.change(mv("150"), mv("100"), "higher_is_better")) is None
    assert dips.severity(comparison.change(mv("80"), mv("100"), "lower_is_better")) is None
    # A cost that rose is a drop in how well money works.
    assert dips.severity(comparison.change(mv("130"), mv("100"), "lower_is_better")) == "big"
    # No value in either period: nothing to judge, never a drop from zero.
    assert dips.severity(comparison.change(mv(None), mv("100"), "higher_is_better")) is None


def test_fixes_come_from_the_playbook_by_kpi_channel_and_data() -> None:
    reach = [f.key for f in dips.fixes_for(kpi("impressions"), None, data_suspect=False)]
    assert reach == ["plan_posts", "new_post", "best_time", "photo_post"]
    # The channel that fell most puts its own place to act first; a KPI's own list wins
    # over its category's.
    ads = [f.key for f in dips.fixes_for(kpi("ctr"), "meta_ads", data_suspect=False)]
    assert ads == ["refresh_ads", "check_budget", "repeat_winner", "new_post"]
    # Readings that look thin put checking the accounts first.
    data = dips.fixes_for(kpi("sessions"), "website", data_suspect=True)
    assert [f.key for f in data][:2] == ["check_data", "page_test"]
    assert len(data) == dips.MAX_FIXES
    # Every KPI gets at least one fix, and every fix names a page.
    for k in registry().latest():
        fixes = dips.fixes_for(k, None, data_suspect=False)
        assert fixes, k.key
        assert all(f.page and not f.page.startswith("/") for f in fixes)


# --- over the API ------------------------------------------------------------------------------


async def brand(c: AsyncClient) -> tuple[str, str]:
    owner = new_sub()
    org = await new_org(c, owner)
    brand_id = await first_brand(c, owner, org["id"])
    return owner, f"/api/v1/orgs/{org['id']}/brands/{brand_id}"


def day(n: int) -> date:
    return date(2026, 11, n)


async def get(c: AsyncClient, url: str, sub: str, **params: Any) -> Any:
    query = {"days": 7, "last_day": LAST.isoformat(), **params}
    r = await c.get(url, params=query, headers=auth(sub))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.integration
async def test_drops_are_listed_and_one_opens_with_where_it_fell(
    client: AsyncClient,  # noqa: F811
) -> None:
    owner, base = await brand(client)
    assert (await get(client, f"{base}/measurement/drops", owner))["drops"] == []

    insta = await source(client, base, owner, name="Instagram export", channel="instagram")
    site = await source(client, base, owner, name="Website export", channel="website")
    # Instagram impressions fell from 1000 to 400; the website's held at 500.
    # Clicks stayed level, so the click-through rate rose: no drop there.
    readings = [
        obs("impressions", 1000, day(20)),
        obs("clicks", 10, day(20)),
        obs("impressions", 400, day(27)),
        obs("clicks", 10, day(27)),
    ]
    assert (await upload(client, base, owner, insta["id"], readings)).status_code == 201
    level = [obs("impressions", 500, day(20)), obs("impressions", 500, day(27))]
    assert (await upload(client, base, owner, site["id"], level)).status_code == 201

    found = await get(client, f"{base}/measurement/drops", owner)
    assert found["method"] == "dips@1"
    assert (found["first_day"], found["before_last_day"]) == ("2026-11-24", "2026-11-23")
    assert [(d["kpi"], d["severity"], d["change"]["value"]) for d in found["drops"]] == [
        ("impressions", "big", "-40.0")
    ]
    drop = found["drops"][0]
    assert (drop["now"]["value"], drop["before"]["value"]) == ("900", "1500")
    assert drop["change"]["classification"] == "calculated"

    opened = await get(client, f"{base}/measurement/drops/impressions", owner)
    assert (opened["severity"], opened["better"], opened["worst_channel"]) == (
        "big",
        False,
        "instagram",
    )
    # Worst first: Instagram fell 60%; the website did not move.
    assert [(m["channel"], m["change"]["value"]) for m in opened["channels"]] == [
        ("instagram", "-60.0"),
        ("website", "0.0"),
    ]
    # Upload sources have no freshness promise, so no source is late.
    assert opened["late_sources"] == []
    assert [f["key"] for f in opened["fixes"]] == [
        "repeat_winner",
        "plan_posts",
        "new_post",
        "best_time",
    ]
    assert all(f["title"] and f["why"] and f["page"] for f in opened["fixes"])

    # One channel asked for: its own numbers, and no breakdown.
    one = await get(client, f"{base}/measurement/drops/impressions", owner, channel="website")
    assert (one["channel"], one["now"]["value"], one["severity"], one["channels"]) == (
        "website",
        "500",
        None,
        [],
    )

    # Demo numbers are their own.
    demo = await get(client, f"{base}/measurement/drops", owner, realm="demo")
    assert demo["drops"] == []

    for bad in ({"days": 14}, {"days": "x"}):
        r = await client.get(f"{base}/measurement/drops", params=bad, headers=auth(owner))
        assert r.status_code == 422, r.text
    r = await client.get(f"{base}/measurement/drops/no_such_kpi", headers=auth(owner))
    assert r.status_code == 404, r.text
    r = await client.get(f"{base}/measurement/drops/Bad-Key", headers=auth(owner))
    assert r.status_code == 422, r.text


@pytest.mark.integration
async def test_thin_readings_and_late_sources_put_checking_the_data_first(
    client: AsyncClient,  # noqa: F811
) -> None:
    owner, base = await brand(client)
    src = await source(client, base, owner, channel="website", freshness_sla_hours=1)
    readings = [obs("sessions", 100, day(n)) for n in range(17, 24)]
    readings += [obs("sessions", 100, day(n)) for n in (24, 25)]
    assert (await upload(client, base, owner, src["id"], readings)).status_code == 201
    # A source no sync has reached yet is late too.
    await source(client, base, owner, name="Never synced", channel="website")

    opened = await get(client, f"{base}/measurement/drops/sessions", owner)
    # 200 against 700: missing days are not zeros, but fewer days with readings is said.
    assert (opened["days_with_data"], opened["days_with_data_before"]) == (2, 7)
    assert opened["severity"] == "big"
    assert any("2 of 7 days" in n for n in opened["notes"])
    assert [s["name"] for s in opened["late_sources"]] == ["Never synced"]
    assert opened["fixes"][0]["key"] == "check_data"
    assert opened["fixes"][0]["page"] == "integrations"


def history(end: date) -> list[Any]:
    """Sessions around 100 for the 40 days before ``end``."""
    return [obs("sessions", 95 + (k * 7) % 11, end - timedelta(days=k)) for k in range(40, 0, -1)]


@pytest.mark.integration
async def test_an_unusual_low_day_is_a_drop_to_look_at(
    client: AsyncClient,  # noqa: F811
) -> None:
    owner, base = await brand(client)
    src = await source(client, base, owner, channel="website")
    assert (await upload(client, base, owner, src["id"], history(LAST))).status_code == 201
    low = await upload(client, base, owner, src["id"], [obs("sessions", 5, LAST)])
    assert low.status_code == 201, low.text

    found = await get(client, f"{base}/measurement/drops", owner)
    [unusual] = found["unusual_days"]
    assert (unusual["kpi"], unusual["channel"], unusual["day"], unusual["direction"]) == (
        "sessions",
        "website",
        LAST.isoformat(),
        "down",
    )
    assert unusual["value"] == "5"
    # Shown with the KPI's own decimals (sessions: whole numbers).
    assert "." not in unusual["expected_low"] + unusual["expected_high"]
    opened = await get(client, f"{base}/measurement/drops/sessions", owner, channel="website")
    assert [u["anomaly_id"] for u in opened["unusual_days"]] == [unusual["anomaly_id"]]

    # Once a person has looked at it, it is no longer listed.
    r = await client.post(
        f"{base}/anomalies/{unusual['anomaly_id']}/acknowledge", json={}, headers=auth(owner)
    )
    assert r.status_code == 200, r.text
    assert (await get(client, f"{base}/measurement/drops", owner))["unusual_days"] == []


@pytest.mark.integration
async def test_other_organizations_see_no_drops(client: AsyncClient) -> None:  # noqa: F811
    owner, base = await brand(client)
    src = await source(client, base, owner, channel="instagram")
    readings = [obs("impressions", 1000, day(20)), obs("impressions", 100, day(27))]
    assert (await upload(client, base, owner, src["id"], readings)).status_code == 201
    assert (await get(client, f"{base}/measurement/drops", owner))["drops"]

    stranger, other = await brand(client)
    for path in ("measurement/drops", "measurement/drops/impressions"):
        r = await client.get(f"{base}/{path}", headers=auth(stranger))
        assert r.status_code in (403, 404), r.text
    assert (await get(client, f"{other}/measurement/drops", stranger))["drops"] == []
    theirs = await get(client, f"{other}/measurement/drops/impressions", stranger)
    assert (theirs["now"]["status"], theirs["channels"]) == ("unavailable", [])
