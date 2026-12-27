"""ad_spend@1 reads what the ad accounts reported spending. Ad connectors store it as
``spend``, so an "Ad spend" goal is computed from those readings, never shown as having no
data while Money shows the spend. KPIs built on it say where their order side is."""

import pytest
from httpx import AsyncClient

from mos.measurement import service
from tests.test_api_measurement import D1, D2, brand, calc, client, inr, source, upload

__all__ = ["brand", "client"]

pytestmark = pytest.mark.integration


async def test_ad_spend_is_read_from_the_platforms_spend(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    meta = await source(client, base, owner, channel="meta_ads")
    google = await source(client, base, owner, name="Google export", channel="google_ads")
    for src, rows in (
        (meta, [inr("spend", 150_000), inr("spend", 50_000, D2)]),
        (google, [inr("spend", 25_000)]),
    ):
        r = await upload(client, base, owner, src["id"], rows)
        assert r.status_code == 201, r.text

    value = await calc(client, base, owner, kpi="ad_spend")
    assert (value["status"], value["value"], value["currency"]) == ("ok", "2250.00", "INR")
    assert value["classification"] == "measured"
    assert value["inputs"] == {"ad_spend": "225000"}

    one = await calc(client, base, owner, kpi="ad_spend", channel="google_ads")
    assert one["value"] == "250.00"

    # Order margins are not stored here: it says where they are, not "missing input".
    built = await calc(client, base, owner, kpi="contribution_after_ad_spend")
    assert built["status"] == "unavailable"
    assert built["reason"] == service.NOT_STORED_FROM_ORDERS
    # Credited sales are read from the daily order readings (mos.measurement.orders), which
    # need a model and a window first: still unavailable, now for that reason.
    built = await calc(client, base, owner, kpi="first_party_roas")
    assert built["status"] == "unavailable"
    assert "required context missing" in built["reason"]


async def test_ad_spend_uploaded_beside_the_platforms_spend_is_not_added_twice(
    client: AsyncClient, brand: tuple[str, str, str]
) -> None:
    owner, _, base = brand
    platform = await source(client, base, owner, channel="meta_ads")
    sheet = await source(client, base, owner, name="Spend sheet", channel="meta_ads")
    assert (await upload(client, base, owner, platform["id"], [inr("spend", 1_000)])).is_success
    assert (await upload(client, base, owner, sheet["id"], [inr("ad_spend", 1_000)])).is_success
    value = await calc(client, base, owner, kpi="ad_spend", period_end=str(D1))
    assert value["status"] == "unavailable"
    assert "reported twice" in value["reason"]
