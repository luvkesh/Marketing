"""A practice ad account counts its days in the brand's own time zone (D07)."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from mos.connectors import ads
from mos.connectors.sdk import Account, AdBudget, PermanentError, SyncWindow
from mos.connectors.simulated.ads import SimulatedGoogleAds, SimulatedMetaAds, _SimulatedAds
from tests.connector_conformance import ad_campaign, approved

TWINS: list[Callable[[], _SimulatedAds]] = [SimulatedMetaAds, SimulatedGoogleAds]
NEW_YORK = "America/New_York"
# 1 January 2027, 23:00 in New York: already 2 January in Kolkata.
LATE = datetime(2027, 1, 2, 4, 0, tzinfo=UTC)


def us_account() -> Account:
    return Account(uuid4(), uuid4(), "ads-us", "demo", currency="USD", time_zone=NEW_YORK)


@pytest.mark.parametrize("make", TWINS)
async def test_the_account_reads_and_counts_days_in_the_brands_zone(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin = make()
    twin.clock = lambda: LATE
    acct = us_account()
    read = await twin.ad_account(acct)
    assert read.time_zone == NEW_YORK
    today = date(2027, 1, 1)
    result = await twin.sync(acct, ads.SPEND, SyncWindow(today - timedelta(days=40), today))
    assert result.ad_spend is not None
    assert result.ad_spend.time_zone == NEW_YORK
    assert result.ad_spend.today == today

    budget = AdBudget("daily", 50_00)
    first, last = today + timedelta(days=1), today + timedelta(days=10)
    payload = ad_campaign(twin.rules, "k-us", budget, first, last, NEW_YORK, "USD")
    made = await twin.execute(acct, approved(ads.CREATE, key="k-us", **payload))
    assert made.status == "succeeded"

    # A campaign planned in Kolkata days is refused by a New York account.
    other = ad_campaign(twin.rules, "k-in", budget, first, last, "Asia/Kolkata", "USD")
    with pytest.raises(PermanentError, match=NEW_YORK):
        await twin.execute(acct, approved(ads.CREATE, key="k-in", **other))


@pytest.mark.parametrize("make", TWINS)
async def test_without_a_zone_the_account_keeps_kolkata(make: Callable[[], _SimulatedAds]) -> None:
    twin = make()
    twin.clock = lambda: LATE
    acct = Account(uuid4(), uuid4(), "ads-in", "demo", currency="INR")
    assert (await twin.ad_account(acct)).time_zone == "Asia/Kolkata"
