"""Google Ads API payloads (REST, JSON), read (backlog 7.2). The simulated Google Ads platform
answers in the same shapes, so these run on both (README.md has the docs and the date read).

Fields come back in lowerCamelCase; 64-bit numbers (ids, micros, counts) are decimal
strings, as the protocol buffers JSON mapping writes them. Amounts are micros: a millionth
of the currency unit, so for every currency with an exponent up to 3 a minor unit is a
whole number of micros, and micros become minor units exactly when they divide (a
remainder below one minor unit is rounded half up and kept in the raw payload).
"""

import json
import re
from collections.abc import Iterator, Mapping
from datetime import date
from typing import Any, Final

from mos.connectors import ads
from mos.connectors.sdk import (
    AdAccountRead,
    AdAccountStatus,
    AdBudget,
    AdCampaignRead,
    AdCampaignStatus,
    AdGroupRead,
    AuthExpiredError,
    ConnectorError,
    PermanentError,
    RateLimitedError,
    SpendDay,
    TransientError,
)

VERSION: Final = "v26"
MICROS: Final = 1_000_000
CUSTOMER_QUERY: Final = (
    "SELECT customer.id, customer.descriptive_name, customer.currency_code, "
    "customer.time_zone, customer.status FROM customer"
)
CAMPAIGN_QUERY: Final = (
    "SELECT campaign.resource_name, campaign.id, campaign.name, campaign.status, "
    "campaign.start_date_time, campaign.end_date_time, campaign_budget.resource_name, "
    "campaign_budget.amount_micros, campaign_budget.total_amount_micros, "
    "campaign_budget.period FROM campaign WHERE campaign.status != 'REMOVED'"
)
SPEND_QUERY: Final = (
    "SELECT campaign.resource_name, segments.date, metrics.cost_micros, "
    "metrics.impressions, metrics.clicks FROM campaign "
    "WHERE segments.date BETWEEN '{start}' AND '{end}'"
)
RESOURCE: Final = re.compile(r"^customers/\d+/(campaigns|campaignBudgets)/\d+$")
RETRY_STATUSES: Final = frozenset(
    {"UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "UNKNOWN", "ABORTED"}
)
DEFAULT_WAIT_SECONDS: Final = 60.0

CAMPAIGN_STATUSES: Final[Mapping[str, AdCampaignStatus]] = {
    "ENABLED": "active",
    "PAUSED": "paused",
    "REMOVED": "removed",
}
CUSTOMER_STATUSES: Final[Mapping[str, AdAccountStatus]] = {
    "ENABLED": "active",
    "SUSPENDED": "disabled",
    "CANCELED": "closed",
    "CLOSED": "closed",
}


def micros_minor(value: int | str, currency: str) -> int:
    return ads.from_units(value, currency, MICROS)


def minor_micros(minor: int, currency: str) -> int:
    return ads.to_units(minor, currency, MICROS)


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        raise PermanentError("Google Ads returned a body that is not JSON") from None


def _wait(details: list[Any]) -> float:
    """``quotaErrorDetails.retryDelay`` ("30s"), when Google sends one."""
    for d in details:
        for e in d.get("errors", []) if isinstance(d, Mapping) else []:
            delay = ((e.get("details") or {}).get("quotaErrorDetails") or {}).get("retryDelay")
            if isinstance(delay, str) and delay.endswith("s"):
                try:
                    return max(1.0, float(delay[:-1]))
                except ValueError:
                    pass
    return DEFAULT_WAIT_SECONDS


def error(raw: bytes, status: int) -> ConnectorError:
    """Google's error answer (a Status with GoogleAdsFailure details) as a connector error,
    by its status and error codes (never its message)."""
    try:
        body = _json(raw)
        err = body.get("error", body)
        grpc = str(err.get("status") or "")
        details = list(err.get("details") or [])
    except (AttributeError, TypeError, PermanentError):
        grpc, details = "", []
    codes = {
        kind
        for d in details
        if isinstance(d, Mapping)
        for e in d.get("errors", [])
        for kind in (e.get("errorCode") or {})
    }
    if grpc == "RESOURCE_EXHAUSTED" or "quotaError" in codes or status == 429:
        return RateLimitedError(_wait(details))
    if grpc == "UNAUTHENTICATED" or "authenticationError" in codes or status == 401:
        return AuthExpiredError("Google refused this sign-in")
    if grpc in RETRY_STATUSES or status >= 500:
        return TransientError(f"Google Ads is unavailable ({status}, {grpc or 'no status'})")
    kinds = ", ".join(sorted(codes)) or grpc or str(status)
    return PermanentError(f"Google Ads refused the request ({kinds})")


def rows(raw: bytes) -> Iterator[Mapping[str, Any]]:
    """The rows of a ``googleAds:searchStream`` answer: a JSON array of result batches."""
    body = _json(raw)
    if not isinstance(body, list):
        raise PermanentError("Google Ads returned a stream that is not an array")
    for batch in body:
        results = batch.get("results", []) if isinstance(batch, Mapping) else None
        if not isinstance(results, list):
            raise PermanentError("Google Ads returned a batch without results")
        yield from results


def mutated(raw: bytes) -> tuple[str, ...]:
    """The resource names a ``…:mutate`` answer made (``results[].resourceName``)."""
    body = _json(raw)
    try:
        return tuple(str(r["resourceName"]) for r in body["results"])
    except (KeyError, TypeError):
        raise PermanentError("Google Ads returned a mutate answer without results") from None


def customer(raw: bytes) -> AdAccountRead:
    found = list(rows(raw))
    try:
        c = found[0]["customer"]
        state = str(c["status"])
        return AdAccountRead(
            account_ref=str(c["id"]),
            name=str(c.get("descriptiveName") or c["id"]),
            currency=str(c["currencyCode"]).upper(),
            time_zone=str(c["timeZone"]),
            status=CUSTOMER_STATUSES.get(state, "disabled"),
            detail=f"status {state}",
        )
    except (IndexError, KeyError, TypeError):
        raise PermanentError("Google Ads returned no customer") from None


def _day(value: Any) -> date | None:
    # "2027-01-01 00:00:00" in the account's time zone.
    return date.fromisoformat(str(value)[:10]) if value else None


def campaign(row: Mapping[str, Any], currency: str) -> AdCampaignRead:
    try:
        c, b = row["campaign"], row.get("campaignBudget") or {}
        name = str(c["name"])
        period = b.get("period")
        budget = (
            AdBudget("daily", micros_minor(b["amountMicros"], currency))
            if period == "DAILY" and b.get("amountMicros")
            else AdBudget("lifetime", micros_minor(b["totalAmountMicros"], currency))
            if period == "CUSTOM_PERIOD" and b.get("totalAmountMicros")
            else None
        )
        ref = str(c["resourceName"])
        if not RESOURCE.match(ref):
            raise ValueError(ref)
        return AdCampaignRead(
            ref=ref,
            name=ads.untagged(name),
            status=CAMPAIGN_STATUSES.get(str(c["status"]), "paused"),
            budget=budget,
            first_day=_day(c.get("startDateTime")),
            last_day=_day(c.get("endDateTime")),
            tag=ads.tag_of(name),
        )
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Google Ads returned a campaign without its fields") from None


def campaigns(raw: bytes, currency: str) -> tuple[AdCampaignRead, ...]:
    return tuple(campaign(r, currency) for r in rows(raw))


def _count(value: Any) -> int | None:
    if value in (None, ""):
        return None
    number = int(str(value))
    if number < 0:
        raise ValueError("a negative count")
    return number


def spend(raw: bytes, currency: str) -> tuple[SpendDay, ...]:
    out = []
    for r in rows(raw):
        try:
            cost = micros_minor(str((r.get("metrics") or {}).get("costMicros") or "0"), currency)
            if cost < 0:
                raise ValueError("negative cost")
            out.append(
                SpendDay(
                    campaign_ref=str(r["campaign"]["resourceName"]),
                    day=date.fromisoformat(r["segments"]["date"]),
                    spend_minor=cost,
                    impressions=_count((r.get("metrics") or {}).get("impressions")),
                    clicks=_count((r.get("metrics") or {}).get("clicks")),
                )
            )
        except (KeyError, TypeError, ValueError):
            raise PermanentError("Google Ads returned a cost row that is not one day") from None
    return tuple(out)


# Ad groups and their audience (backlog 7.4.2 part 2). Ages are criteria of the ad group
# (``AgeRangeInfo``), the ranges left out being negative criteria as Google's
# demographic sample writes them; genders are positive ``GenderInfo`` criteria (none: all);
# places (countries, states, cities: ``mos.core.places``) are campaign criteria
# (``LocationInfo.geo_target_constant``), each place's geo target constant found by the
# connector by name and country (``GeoTargetConstantService.SuggestGeoTargetConstants``,
# ``location_names`` and ``country_code``; read 2026-12-20), only an ENABLED one taken.
AD_GROUP_QUERY: Final = (
    "SELECT ad_group.resource_name, ad_group.id, ad_group.name, ad_group.status, "
    "ad_group.type, ad_group.campaign FROM ad_group WHERE ad_group.campaign = '{campaign}'"
)
AD_GROUP_CRITERIA_QUERY: Final = (
    "SELECT ad_group_criterion.resource_name, ad_group_criterion.ad_group, "
    "ad_group_criterion.negative, ad_group_criterion.age_range.type, "
    "ad_group_criterion.gender.type FROM ad_group_criterion "
    "WHERE campaign.resource_name = '{campaign}'"
)
LOCATION_QUERY: Final = (
    "SELECT campaign_criterion.resource_name, campaign_criterion.location.geo_target_constant "
    "FROM campaign_criterion WHERE campaign.resource_name = '{campaign}' "
    "AND campaign_criterion.type = 'LOCATION'"
)
AD_GROUP_TYPE: Final = "SEARCH_STANDARD"
AGE_RANGES: Final[tuple[tuple[int, str], ...]] = (
    (18, "AGE_RANGE_18_24"),
    (25, "AGE_RANGE_25_34"),
    (35, "AGE_RANGE_35_44"),
    (45, "AGE_RANGE_45_54"),
    (55, "AGE_RANGE_55_64"),
    (65, "AGE_RANGE_65_UP"),
)
AGE_STEPS: Final = tuple(a for a, _ in AGE_RANGES)
GENDERS: Final[Mapping[str, str]] = {"female": "FEMALE", "male": "MALE"}
AD_GROUP_STATUSES: Final = CAMPAIGN_STATUSES


def excluded_ages(age_min: int, age_max: int) -> tuple[str, ...]:
    """The age ranges outside ``age_min``..``age_max`` (both on Google's ranges)."""
    return tuple(t for start, t in AGE_RANGES if start < age_min or start > age_max)


def _ages(excluded: set[str]) -> tuple[int, int]:
    kept = [i for i, (_, t) in enumerate(AGE_RANGES) if t not in excluded]
    if not kept or kept != list(range(kept[0], kept[-1] + 1)):
        raise PermanentError("the ad group's ages are not one range")
    last = kept[-1] + 1
    return AGE_STEPS[kept[0]], (AGE_STEPS[last] - 1 if last < len(AGE_STEPS) else 65)


def ad_groups(
    groups_raw: bytes,
    criteria_raw: bytes,
    locations_raw: bytes,
    places: Mapping[str, str],
) -> tuple[AdGroupRead, ...]:
    """A campaign's ad groups, their criteria and the campaign's locations read together.
    ``places`` maps a geo target constant's resource name to the product's place."""
    try:
        located = []
        for r in rows(locations_raw):
            constant = str(r["campaignCriterion"]["location"]["geoTargetConstant"])
            if constant not in places:
                raise PermanentError("the campaign targets a place the product does not read")
            located.append(places[constant])
        excluded: dict[str, set[str]] = {}
        genders: dict[str, set[str]] = {}
        names = {v: k for k, v in GENDERS.items()}
        for r in rows(criteria_raw):
            c = r["adGroupCriterion"]
            group = str(c["adGroup"])
            if c.get("ageRange") and c.get("negative"):
                excluded.setdefault(group, set()).add(str(c["ageRange"]["type"]))
            elif c.get("gender") and not c.get("negative"):
                genders.setdefault(group, set()).add(names[str(c["gender"]["type"])])
            else:
                raise PermanentError("the ad group has criteria the product does not read")
        out = []
        for r in rows(groups_raw):
            g = r["adGroup"]
            ref, name = str(g["resourceName"]), str(g["name"])
            age_min, age_max = _ages(excluded.get(ref, set()))
            audience = ads.read_audience(
                {
                    "locations": located,
                    "age_min": age_min,
                    "age_max": age_max,
                    "genders": sorted(genders.get(ref, set())),
                }
            )
            out.append(
                AdGroupRead(
                    ref=ref,
                    campaign_ref=str(g["campaign"]),
                    name=ads.untagged(name),
                    status=AD_GROUP_STATUSES.get(str(g["status"]), "paused"),
                    audience=audience.stored(),
                    tag=ads.tag_of(name),
                )
            )
        return tuple(out)
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Google Ads returned an ad group without its fields") from None
