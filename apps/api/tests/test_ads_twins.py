"""Simulated Meta Ads and Google Ads (backlog 7.2.1): the conformance kit runs on both (see
tests/test_connectors.py); here, spend on a simulated clock never passes each platform's
documented limits, recent days are restated, and lost answers, rate limits, expired
sign-ins and discrepancies are injected; the real readers convert every amount without a
float."""

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient

from mos.budget import exposure as budget_exposure
from mos.budget import periods
from mos.connectors import ads
from mos.connectors.google_ads import parse as google
from mos.connectors.meta_ads import parse as meta
from mos.connectors.sdk import (
    Account,
    AdBudget,
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    SyncWindow,
    TransientError,
)
from mos.connectors.simulated.ads import SimulatedGoogleAds, SimulatedMetaAds, _SimulatedAds
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.connector_conformance import ad_campaign, approved
from tests.helpers import auth, make_client
from tests.test_connector_sync import calc, make_org, sync

TWINS: list[Callable[[], _SimulatedAds]] = [SimulatedMetaAds, SimulatedGoogleAds]
ZONE = "Asia/Kolkata"
# Noon in Kolkata on 1 January 2027.
START = datetime(2027, 1, 1, 6, 30, tzinfo=UTC)


def account(ref: str = "ads-1", currency: str = "INR") -> Account:
    return Account(uuid4(), uuid4(), ref, "demo", currency=currency)


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at

    def days(self, n: int) -> None:
        self.at += timedelta(days=n)


def twin_at(make: Callable[[], _SimulatedAds], at: datetime = START) -> tuple[_SimulatedAds, Clock]:
    twin = make()
    clock = Clock(at)
    twin.clock = clock
    return twin, clock


async def make_campaign(
    twin: _SimulatedAds, acct: Account, budget: AdBudget, first: date, last: date, key: str
) -> str:
    payload = ad_campaign(twin.rules, key, budget, first, last, ZONE, acct.currency)
    made = await twin.execute(acct, approved(ads.CREATE, key=key, **payload))
    assert made.status == "succeeded"
    assert made.platform_ref is not None
    return made.platform_ref


# --- the most a budget can spend ------------------------------------------------------------


def test_exposure_follows_each_platforms_rules() -> None:
    jan, feb_end = date(2027, 1, 1), date(2027, 2, 28)
    daily = AdBudget("daily", 1_000)
    g = ads.exposure(SimulatedGoogleAds.rules, daily, jan, feb_end, ZONE, "INR")
    # Up to twice a day, and no more than 30.4 times in a month: 30,400 in each month.
    assert (g["per_day_minor"], g["per_month_minor"], g["total_minor"]) == (2_000, 30_400, 60_800)
    m = ads.exposure(SimulatedMetaAds.rules, daily, jan, feb_end, ZONE, "INR")
    assert (m["per_day_minor"], m["total_minor"]) == (1_250, 1_250 * 59)
    assert "per_month_minor" not in m
    lifetime = ads.exposure(
        SimulatedMetaAds.rules, AdBudget("lifetime", 9_999), jan, jan, ZONE, "INR"
    )
    assert lifetime == {
        "currency": "INR",
        "first_day": "2027-01-01",
        "last_day": "2027-01-01",
        "time_zone": ZONE,
        "total_minor": 9_999,
    }
    # The gateway reads what this writes, and holds the same most in each window.
    held = budget_exposure.parse({"spend": g})
    assert held.most_in(periods.Window(jan, date(2027, 2, 1)), ZONE) == 30_400
    assert held.most_in(periods.Window(jan, date(2027, 1, 2)), ZONE) == 2_000
    # An odd budget rounds the most up, never down.
    odd = ads.exposure(
        SimulatedMetaAds.rules, AdBudget("daily", 1_001), jan, jan + timedelta(1), ZONE, "INR"
    )
    assert odd["per_day_minor"] == 1_252


# --- spend on the clock ---------------------------------------------------------------------


@pytest.mark.parametrize("make", TWINS)
async def test_spend_stays_within_the_platforms_limits_and_settles(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, clock = twin_at(make)
    acct = account()
    rules = twin.rules
    daily = AdBudget("daily", 200_000)
    first, last = date(2027, 1, 1), date(2027, 2, 28)
    ref = await make_campaign(twin, acct, daily, first, last, "camp-daily")
    lifetime_ref = await make_campaign(
        twin, acct, AdBudget("lifetime", 1_000_000), first, date(2027, 1, 20), "camp-total"
    )
    reads: dict[date, list[int]] = {}
    for _ in range(62):
        clock.days(1)
        window = SyncWindow(first, twin.today())
        for d in await twin.spend(acct, window):
            if d.campaign_ref == ref:
                reads.setdefault(d.day, []).append(d.spend_minor)
    final = {day: values[-1] for day, values in reads.items()}
    assert set(final) == {first + timedelta(days=n) for n in range(59)}
    num, den = rules.day_most
    assert all(0 <= v <= daily.amount_minor * num // den for v in final.values())
    assert sum(v > 0 for v in final.values()) >= 50
    for month in (1, 2):
        total = sum(v for day, v in final.items() if day.month == month)
        if rules.month_most is not None:
            m_num, m_den = rules.month_most
            assert total <= daily.amount_minor * m_num // m_den
    if rules.spend_cap:
        cap = {c.ref: c for c in await twin.campaigns(acct)}[ref].spend_cap_minor
        assert cap is not None
        assert sum(final.values()) <= cap
    # Each day read low at first and was restated upwards until it settled.
    for values in reads.values():
        assert values == sorted(values)
        assert len(set(values[rules_settled(twin) :])) <= 1
    # A lifetime budget never passes its total.
    spent_total = twin.spent(acct.account_ref, lifetime_ref)
    assert 0 < spent_total <= 1_000_000


def rules_settled(twin: _SimulatedAds) -> int:
    return twin.profile.settlement_days


@pytest.mark.parametrize("make", TWINS)
async def test_only_days_it_was_on_spend(make: Callable[[], _SimulatedAds]) -> None:
    twin, clock = twin_at(make)
    acct = account()
    first, last = date(2027, 1, 2), date(2027, 1, 31)
    ref = await make_campaign(twin, acct, AdBudget("daily", 100_000), first, last, "camp-on")
    clock.days(5)  # 6 January: it ran 2 to 6 January
    pause = approved(ads.PAUSE, key="p-1", campaign_ref=ref)
    assert (await twin.execute(acct, pause)).status == "succeeded"
    clock.days(10)
    days = {d.day: d.spend_minor for d in await twin.spend(acct, SyncWindow(first, twin.today()))
            if d.campaign_ref == ref}  # fmt: skip
    assert sorted(days) == [date(2027, 1, n) for n in range(2, 7)]
    listed = {c.ref: c for c in await twin.campaigns(acct)}
    assert listed[ref].status == "paused"


@pytest.mark.parametrize("make", TWINS)
async def test_each_account_has_a_campaign_from_before_it_connected(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, _ = twin_at(make)
    acct = account()
    (sample,) = await twin.campaigns(acct)
    assert (sample.status, sample.tag) == ("paused", None)
    assert sample.last_day == date(2026, 12, 31)
    window = SyncWindow(date(2026, 12, 1), date(2027, 1, 1))
    days = [d for d in await twin.spend(acct, window) if d.campaign_ref == sample.ref]
    assert len(days) == 30
    assert sum(d.spend_minor > 0 for d in days) >= 25
    synced = await twin.sync(acct, ads.SPEND, window)
    spend = [o for o in synced.observations if o.metric_key == "spend"]
    assert {(o.channel, o.entity_type, o.currency) for o in spend} == {
        (twin.channel, "ad_campaign", "INR")
    }
    assert sum(int(o.value or 0) for o in spend) == sum(d.spend_minor for d in days)


@pytest.mark.parametrize("make", TWINS)
async def test_a_budget_change_applies_from_its_first_day_and_meta_raises_its_cap(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, clock = twin_at(make)
    acct = account()
    first, last = date(2027, 1, 2), date(2027, 1, 31)
    ref = await make_campaign(twin, acct, AdBudget("daily", 100_000), first, last, "camp-b")
    clock.days(10)  # 11 January
    spent = twin.spent(acct.account_ref, ref)
    higher = AdBudget("daily", 150_000)
    today = twin.today()
    money = ads.exposure(twin.rules, higher, today, last, ZONE, "INR")
    change = approved(
        ads.BUDGET,
        key="b-1",
        campaign_ref=ref,
        budget={"kind": "daily", "amount_minor": 150_000},
        first_day=today.isoformat(),
        last_day=last.isoformat(),
        time_zone=ZONE,
        spend=money,
    )
    assert (await twin.execute(acct, change)).status == "succeeded"
    read = {c.ref: c for c in await twin.campaigns(acct)}[ref]
    assert read.budget == higher
    if twin.rules.spend_cap:
        # What it spent before today, and the new budget from today on.
        before = twin.spent(acct.account_ref, ref, before=today)
        assert before < spent
        assert read.spend_cap_minor == before + money["total_minor"]
    # Not from yesterday, not another kind, not more than was reserved.
    for bad in (
        {"first_day": (today - timedelta(days=1)).isoformat()},
        {"budget": {"kind": "lifetime", "amount_minor": 150_000}},
        {"spend": {**money, "total_minor": money["total_minor"] - 1}},
    ):
        with pytest.raises(PermanentError):
            await twin.execute(acct, approved(ads.BUDGET, key="b-bad", **{**change.payload, **bad}))


# --- what goes wrong ------------------------------------------------------------------------


@pytest.mark.parametrize("make", TWINS)
async def test_a_lost_answer_is_found_before_anything_is_made_again(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, _ = twin_at(make)
    acct = account("ads-2:lost")
    payload = ad_campaign(
        twin.rules,
        "camp-lost",
        AdBudget("daily", 50_000),
        date(2027, 1, 2),
        date(2027, 1, 9),
        ZONE,
        "INR",
    )
    first = approved(ads.CREATE, key="camp-lost:1", **payload)
    with pytest.raises(TransientError):
        await twin.execute(acct, first)
    # The retry is its own gateway request; the campaign key finds what the first made.
    again = approved(ads.CREATE, key="camp-lost:2", **payload)
    found = await twin.find_made(acct, again)
    assert found is not None
    assert found.platform_ref is not None
    assert (await twin.verify_execution(acct, again, found)).verified
    with pytest.raises(PermanentError):
        await twin.execute(acct, again)
    assert twin.made(acct.account_ref) == 1


@pytest.mark.parametrize("make", TWINS)
async def test_rate_limits_and_expired_sign_ins_come_as_the_platform_sends_them(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, _ = twin_at(make)
    with pytest.raises(RateLimitedError):
        await twin.campaigns(account("ads-3:rate_limited"))
    with pytest.raises(AuthExpiredError):
        await twin.spend(
            account("ads-3:auth_expired"), SyncWindow(date(2027, 1, 1), date(2027, 1, 1))
        )
    assert not (await twin.verify_connection(account("ads-3:auth_expired"))).ok
    with pytest.raises(PermanentError):
        await twin.campaigns(Account(uuid4(), uuid4(), "ads-3", "live"))


@pytest.mark.parametrize("make", TWINS)
async def test_a_discrepancy_shows_in_what_the_platform_reports(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, clock = twin_at(make)
    acct = account()
    ref = await make_campaign(
        twin, acct, AdBudget("daily", 100_000), date(2027, 1, 2), date(2027, 1, 9), "camp-d"
    )
    clock.days(5)
    window = SyncWindow(date(2027, 1, 2), date(2027, 1, 2))
    before = {d.campaign_ref: d.spend_minor for d in await twin.spend(acct, window)}
    twin.discrepancy(acct.account_ref, ref, date(2027, 1, 2), 25_000)
    after = {d.campaign_ref: d.spend_minor for d in await twin.spend(acct, window)}
    assert after[ref] == before[ref] + 25_000


@pytest.mark.parametrize("make", TWINS)
async def test_campaigns_are_refused_outside_the_platforms_rules(
    make: Callable[[], _SimulatedAds],
) -> None:
    twin, _ = twin_at(make)
    acct = account()
    good = ad_campaign(
        twin.rules,
        "camp-r",
        AdBudget("daily", 50_000),
        date(2027, 1, 2),
        date(2027, 1, 9),
        ZONE,
        "INR",
    )
    for bad in (
        {"objective": "MAKE_MONEY"},
        {"time_zone": "UTC"},
        {"first_day": "2026-12-31", "spend": {**good["spend"], "first_day": "2026-12-31"}},
        {"spend": {**good["spend"], "last_day": "2027-01-10"}},
        {"name": ""},
        {"budget": {"kind": "weekly", "amount_minor": 1}},
    ):
        with pytest.raises(PermanentError):
            await twin.execute(acct, approved(ads.CREATE, key="r", **{**good, **bad}))
    assert twin.made(acct.account_ref) == 0


async def test_meta_daily_budgets_need_two_days_and_google_totals_some_types() -> None:
    meta_twin, _ = twin_at(SimulatedMetaAds)
    one_day = ad_campaign(
        meta_twin.rules,
        "m-1",
        AdBudget("daily", 50_000),
        date(2027, 1, 2),
        date(2027, 1, 2),
        ZONE,
        "INR",
    )
    with pytest.raises(PermanentError):
        await meta_twin.execute(account(), approved(ads.CREATE, key="m-1", **one_day))
    google_twin, _ = twin_at(SimulatedGoogleAds)
    display = ad_campaign(
        google_twin.rules,
        "g-1",
        AdBudget("lifetime", 50_000),
        date(2027, 1, 2),
        date(2027, 1, 9),
        ZONE,
        "INR",
    ) | {"objective": "DISPLAY"}
    with pytest.raises(PermanentError):
        await google_twin.execute(account(), approved(ads.CREATE, key="g-1", **display))


# --- the real readers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("currency", "meta_value", "minor"),
    [
        ("INR", 250_050, 250_050),  # offset 100: paise
        ("USD", 1_999, 1_999),
        ("JPY", 5_000, 5_000),  # offset 1, exponent 0
        ("HUF", 5_000, 500_000),  # offset 1, exponent 2
        ("IDR", 75_000, 7_500_000),
        ("BHD", 1_234, 12_340),  # offset 100, exponent 3
    ],
)
def test_meta_amounts_follow_its_offsets(currency: str, meta_value: int, minor: int) -> None:
    assert meta.budget_minor(meta_value, currency) == minor
    assert meta.budget_value(minor, currency) == meta_value


def test_meta_rounds_a_cap_down_and_reads_spend_as_currency_units() -> None:
    assert meta.budget_value(12_345, "BHD") == 1_234  # never allows more than reserved
    raw = json.dumps(
        {
            "data": [
                {"campaign_id": "1", "date_start": "2027-01-01", "date_stop": "2027-01-01",
                 "spend": "5339.5", "impressions": "1000", "clicks": "12"},
                {"campaign_id": "1", "date_start": "2027-01-02", "date_stop": "2027-01-02",
                 "spend": "0.005"},
            ],
            "paging": {},
        }
    ).encode()  # fmt: skip
    first, second = meta.insights(raw, "INR")
    assert (first.spend_minor, first.impressions, first.clicks) == (533_950, 1_000, 12)
    assert (second.spend_minor, second.impressions) == (1, None)  # half a paisa rounds up
    week = raw.replace(b'"date_stop": "2027-01-01"', b'"date_stop": "2027-01-07"')
    with pytest.raises(PermanentError):
        meta.insights(week, "INR")


def test_meta_campaign_days_and_errors() -> None:
    item = {
        "id": "120200000000000001",
        "name": "Monsoon [mos 0123456789]",
        "status": "ACTIVE",
        "daily_budget": "200000",
        "lifetime_budget": "0",
        "spend_cap": str(meta.NO_SPEND_CAP),
        "start_time": "2027-01-01T00:00:00+0530",
        "stop_time": "2027-02-01T00:00:00+0530",
    }
    read = meta.campaign(item, "INR")
    assert (read.name, read.tag, read.budget, read.spend_cap_minor) == (
        "Monsoon",
        "0123456789",
        AdBudget("daily", 200_000),
        None,
    )
    assert (read.first_day, read.last_day) == (date(2027, 1, 1), date(2027, 1, 31))
    assert meta.campaign(item | {"status": "ARCHIVED"}, "INR").status == "removed"

    def body(code: int) -> bytes:
        return json.dumps({"error": {"code": code, "message": "secret token here"}}).encode()

    assert isinstance(meta.error(body(80004), 400), RateLimitedError)
    assert isinstance(meta.error(body(613), 400), RateLimitedError)
    assert isinstance(meta.error(body(190), 400), AuthExpiredError)
    assert isinstance(meta.error(body(2), 500), TransientError)
    refused = meta.error(body(100), 400)
    assert isinstance(refused, PermanentError)
    assert "secret" not in str(refused)


@pytest.mark.parametrize(
    ("currency", "micros", "minor"),
    [("INR", "2500000000", 250_000), ("JPY", "5000000000", 5_000), ("BHD", "1234000", 1_234)],
)
def test_google_micros_convert_exactly(currency: str, micros: str, minor: int) -> None:
    assert google.micros_minor(micros, currency) == minor
    assert google.minor_micros(minor, currency) == int(micros)


def test_google_rows_and_errors() -> None:
    stream: list[dict[str, Any]] = [
        {"results": [
            {"campaign": {"resourceName": "customers/1/campaigns/2"},
             "segments": {"date": "2027-01-01"},
             "metrics": {"costMicros": "1234565000", "impressions": "900", "clicks": "9"}},
        ]},
        {"results": []},
    ]  # fmt: skip
    (row,) = google.spend(json.dumps(stream).encode(), "INR")
    # 123,456.5 paise: a remainder below one paisa rounds half up.
    assert (row.spend_minor, row.day, row.clicks) == (123_457, date(2027, 1, 1), 9)
    assert Decimal("1234565000") / 10_000 == Decimal("123456.5")
    with pytest.raises(PermanentError):
        google.spend(b'{"results": []}', "INR")

    def failure(status: int, grpc: str, code: dict[str, str], **details: Any) -> bytes:
        error = {"errorCode": code, "message": "m", **details}
        return json.dumps(
            {"error": {"code": status, "status": grpc, "details": [{"errors": [error]}]}}
        ).encode()

    limited = google.error(
        failure(429, "RESOURCE_EXHAUSTED", {"quotaError": "RESOURCE_EXHAUSTED"},
                details={"quotaErrorDetails": {"retryDelay": "30s"}}),
        429,
    )  # fmt: skip
    assert isinstance(limited, RateLimitedError)
    assert limited.retry_after_seconds == 30
    expired = failure(401, "UNAUTHENTICATED", {"authenticationError": "OAUTH_TOKEN_EXPIRED"})
    assert isinstance(google.error(expired, 401), AuthExpiredError)
    assert isinstance(google.error(failure(500, "INTERNAL", {}), 500), TransientError)
    bad = google.error(
        failure(400, "INVALID_ARGUMENT", {"campaignError": "DUPLICATE_CAMPAIGN_NAME"}), 400
    )
    assert isinstance(bad, PermanentError)
    assert "campaignError" in str(bad)


# --- into measurement -----------------------------------------------------------------------


# --- ad groups, ads and audiences (backlog 7.4.2 part 2) -------------------------------------

SHA = "ab" * 32


def with_groups(payload: dict[str, Any], key: str, audience: dict[str, Any], ad: bool) -> None:
    payload["ad_group"] = {"key": f"{key}:g1", "name": "Hills", "audience": audience}
    if ad:
        payload["ad"] = {
            "key": f"{key}:g1:a1",
            "name": "Hills",
            "creative": {
                "adaptation_id": str(uuid4()),
                "text": "Cool hills",
                "link": "https://example.com/hills",
                "images": [{"asset_version_id": str(uuid4()), "sha256": SHA, "mime": "image/jpeg"}],
            },
        }


def test_audiences_are_read_in_one_shape_and_refused_where_not_offered() -> None:
    same = ads.read_audience(
        {"locations": ["in", "AE", "IN"], "genders": ["male", "female"], "languages": ["EN"]}
    )
    assert same == ads.Audience(("AE", "IN"), 18, 65, (), ("en",))
    bad_ones: list[dict[str, Any]] = [
        {"locations": []},
        {"locations": ["IND"]},
        {"locations": ["IN"], "age_min": 40, "age_max": 30},
        {"locations": ["IN"], "genders": ["other"]},
        {"locations": ["IN"], "interests": [{"id": "travel"}]},
    ]
    for bad in bad_ones:
        with pytest.raises(PermanentError):
            ads.read_audience(bad)
    google_rules = SimulatedGoogleAds.rules
    assert ads.audience_refusals(google_rules, ads.Audience(("IN",), 25, 44)) == []
    assert ads.audience_refusals(google_rules, ads.Audience(("IN",), 65, 65)) == []
    assert len(ads.audience_refusals(google_rules, ads.Audience(("IN",), 21, 44))) == 1
    interest = (ads.Interest("6003139266461", "Travel"),)
    refused = ads.audience_refusals(
        google_rules, ads.Audience(("IN",), 18, 65, (), ("hi",), interest)
    )
    assert refused == [
        "Simulated Google Ads ad groups take no languages here",
        "Simulated Google Ads ad groups take no interests here",
    ]
    assert ads.audience_refusals(SimulatedMetaAds.rules, ads.Audience(("IN",), 13, 65)) == []


def test_meta_targeting_round_trips_and_refuses_what_it_cannot_read() -> None:
    audience = ads.Audience(
        ("IN",), 25, 44, ("female",), ("en",), (ads.Interest("6003139266461", "Travel"),)
    )
    spec = meta.targeting(audience, {"en": 6})
    assert spec == {
        "geo_locations": {"countries": ["IN"]},
        "age_min": 25,
        "age_max": 44,
        "genders": [2],
        "locales": [6],
        "interests": [{"id": "6003139266461", "name": "Travel"}],
    }
    assert meta.audience_of(spec, {"en": 6}) == audience
    with pytest.raises(PermanentError):
        meta.targeting(audience, {})
    with pytest.raises(PermanentError):
        meta.audience_of({**spec, "behaviors": [{"id": "1"}]}, {"en": 6})
    with pytest.raises(PermanentError):
        meta.audience_of({"geo_locations": {"countries": ["IN"], "cities": [{"key": "1"}]}}, {})
    body = json.dumps({"images": {"hills.jpg": {"hash": "abc123", "url": "https://x"}}})
    assert meta.image_hashes(body.encode()) == ("abc123",)


def test_places_are_countries_states_and_cities_without_overlaps() -> None:
    read = ads.read_audience({"locations": ["in-tn", "IN-MH / pune", "ae", "IN-MH/Pune"]})
    assert read.locations == ("AE", "IN-MH/pune", "IN-TN")
    for bad in (["IN", "IN-TN"], ["IN-MH", "IN-MH/Pune"], ["IN-ZZ"], ["Pune"], ["IN-MH/"]):
        with pytest.raises(PermanentError):
            ads.read_audience({"locations": bad})
    countries_only = replace(SimulatedGoogleAds.rules, audience_fields=frozenset({"locations"}))
    assert ads.audience_refusals(countries_only, ads.Audience(("IN-TN",), 18, 65)) == [
        "Simulated Google Ads ad groups take no states or cities here"
    ]
    assert ads.audience_refusals(countries_only, ads.Audience(("IN",), 18, 65)) == []


def test_meta_targets_states_and_cities_by_its_location_keys() -> None:
    audience = ads.Audience(("AE", "IN-MH/Pune", "IN-TN"), 18, 65)
    keys = {"IN-TN": "1728", "IN-MH/Pune": "2299470"}
    spec = meta.targeting(audience, {}, keys)
    assert spec["geo_locations"] == {
        "countries": ["AE"],
        "regions": [{"key": "1728"}],
        "cities": [{"key": "2299470"}],
    }
    assert meta.audience_of(spec, {}, keys) == audience
    # Meta's read-back names its places; a radius is more than the product reads.
    named = {"countries": ["AE"], "regions": [{"key": "1728", "name": "Tamil Nadu"}]}
    named["cities"] = [{"key": "2299470", "name": "Pune", "region_id": 1735}]
    assert meta.audience_of({"geo_locations": named}, {}, keys) == audience
    radius = {"countries": ["AE"], "cities": [{"key": "2299470", "radius": 25}]}
    with pytest.raises(PermanentError):
        meta.audience_of({"geo_locations": radius}, {}, keys)
    with pytest.raises(PermanentError, match="no location for IN-TN"):
        meta.targeting(audience, {}, {"IN-MH/Pune": "2299470"})


def test_google_ages_are_its_ranges() -> None:
    assert google.excluded_ages(25, 44) == (
        "AGE_RANGE_18_24",
        "AGE_RANGE_45_54",
        "AGE_RANGE_55_64",
        "AGE_RANGE_65_UP",
    )
    assert google.excluded_ages(18, 65) == ()
    assert google._ages({"AGE_RANGE_18_24", "AGE_RANGE_65_UP"}) == (25, 64)
    with pytest.raises(PermanentError):
        google._ages({"AGE_RANGE_25_34"})


@pytest.mark.parametrize("local", [False, True], ids=["countries", "states-and-cities"])
@pytest.mark.parametrize("make", TWINS)
async def test_ad_groups_are_made_paused_and_turned_on_with_the_campaign(
    make: Callable[[], _SimulatedAds], local: bool
) -> None:
    twin, _ = twin_at(make)
    acct = account(f"ads-{uuid7()}")
    first = START.astimezone(ZoneInfo(ZONE)).date() + timedelta(days=1)
    budget = AdBudget("daily", 100_000)
    objective = "OUTCOME_TRAFFIC" if make is SimulatedMetaAds else "SEARCH"
    with_ad = make is SimulatedMetaAds
    payload = ad_campaign(twin.rules, "k1", budget, first, first + timedelta(days=9), ZONE, "INR")
    payload["objective"] = objective
    audience = {"locations": ["IN"], "age_min": 25, "age_max": 44, "genders": ["female"]}
    if local:
        audience["locations"] = ["AE", "IN-TN", "IN-MH/Pune", "IN-KA/Bengaluru"]
    with_groups(payload, "k1", audience, with_ad)
    made = await twin.execute(acct, approved(ads.CREATE, key="k1", **payload))
    assert made.status == "succeeded", made.error
    assert made.platform_ref is not None
    [group] = await twin.ad_groups(acct, made.platform_ref)
    assert (group.status, group.tag, ads.read_audience(group.audience)) == (
        "active",
        ads.tag("k1:g1"),
        ads.read_audience(audience),
    )
    if with_ad:
        [ad] = group.ads
        assert (ad.status, ad.tag, len(ad.image_refs)) == ("active", ads.tag("k1:g1:a1"), 1)
    verified = await twin.verify_execution(acct, approved(ads.CREATE, key="k1", **payload), made)
    assert verified.verified
    # The same image is uploaded once per account.
    payload2 = ad_campaign(twin.rules, "k2", budget, first, first + timedelta(days=9), ZONE, "INR")
    payload2["objective"] = objective
    with_groups(payload2, "k2", audience, with_ad)
    made2 = await twin.execute(acct, approved(ads.CREATE, key="k2", **payload2))
    assert made2.platform_ref is not None
    if with_ad:
        [g2] = await twin.ad_groups(acct, made2.platform_ref)
        assert g2.ads[0].image_refs == group.ads[0].image_refs


async def test_the_twins_refuse_ad_groups_and_ads_they_do_not_make() -> None:
    first = START.astimezone(ZoneInfo(ZONE)).date() + timedelta(days=1)
    budget = AdBudget("daily", 100_000)
    cases: list[tuple[Callable[[], _SimulatedAds], str, dict[str, Any], bool, str]] = [
        (SimulatedMetaAds, "OUTCOME_SALES", {"locations": ["IN"]}, False, "no ad groups"),
        (SimulatedGoogleAds, "DISPLAY", {"locations": ["IN"]}, False, "no ad groups"),
        (SimulatedGoogleAds, "SEARCH", {"locations": ["IN"]}, True, "no ads"),
        (SimulatedGoogleAds, "SEARCH", {"locations": ["IN"], "age_min": 21}, False, "ranges"),
        (
            SimulatedGoogleAds,
            "SEARCH",
            {"locations": ["IN"], "languages": ["hi"]},
            False,
            "no languages",
        ),
    ]
    for make, objective, audience, ad, says in cases:
        twin, _ = twin_at(make)
        acct = account(f"ads-{uuid7()}")
        payload = ad_campaign(
            twin.rules, "k", budget, first, first + timedelta(days=9), ZONE, "INR"
        )
        payload["objective"] = objective
        with_groups(payload, "k", audience, ad)
        with pytest.raises(PermanentError) as refused:
            await twin.execute(acct, approved(ads.CREATE, key="k", **payload))
        assert says in str(refused.value), (objective, audience)
        assert twin.made(acct.account_ref) == 0


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.mark.parametrize("platform", ["simulated_meta_ads", "simulated_google_ads"])
async def test_a_connected_twin_fills_measurement_with_spend_per_campaign(
    client: AsyncClient, platform: str
) -> None:
    org = await make_org(client)
    r = await client.post(
        f"{org.base}/brands/{org.brand_id}/integrations",
        json={"platform": platform, "account_ref": f"ads-{uuid7()}", "display_name": "Ads"},
        headers=auth(org.owner),
    )
    assert r.status_code == 201, r.text
    account_out = r.json()
    assert (account_out["channel"], account_out["data_realm"]) == (
        platform.removeprefix("simulated_"),
        "demo",
    )
    yesterday = datetime.now(ZoneInfo(ZONE)).date() - timedelta(days=1)
    start, end = (yesterday - timedelta(days=29)).isoformat(), yesterday.isoformat()
    run = await sync(client, org, account_out, start, end, resource=ads.SPEND)
    assert run.status_code == 201, run.text
    assert run.json()["written"] >= 60  # spend, impressions and clicks on most of 30 days
    cpc = await calc(client, org, "cpc", period_start=start, period_end=end)
    assert (cpc["status"], cpc["data_realm"], cpc["classification"]) == ("ok", "demo", "calculated")
