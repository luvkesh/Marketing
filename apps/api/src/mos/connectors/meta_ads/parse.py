"""Meta Marketing API payloads, read (backlog 7.2). The simulated Meta Ads platform answers
in the same shapes, so these run on both (README.md has the docs and the date read).

Amounts: budgets and spend caps are in the account currency's "minimum denomination"
(Meta's offset: 100 for most currencies, 1 for CLP, COP, CRC, HUF, IDR, ISK, JPY, KRW,
PYG, TWD and VND), while Insights report ``spend`` as a decimal string in currency units
("5339.5"). Both become ISO 4217 minor units here, without a float.
"""

import json
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any, Final

from mos.connectors import ads
from mos.connectors.meta_api import RETRY_CODES, SIGN_IN_CODES, THROTTLE_CODES
from mos.connectors.sdk import (
    AdAccountRead,
    AdAccountStatus,
    AdBudget,
    AdCampaignRead,
    AdCampaignStatus,
    AdGroupRead,
    AdRead,
    AuthExpiredError,
    ConnectorError,
    PermanentError,
    RateLimitedError,
    SpendDay,
    TransientError,
)
from mos.core import places

VERSION: Final = "v26.0"
# geo_locations limits (Basic Targeting, read 2026-12-20).
MAX_REGIONS: Final = 200
MAX_CITIES: Final = 250
ACCOUNT_FIELDS: Final = "id,name,currency,timezone_name,account_status,amount_spent,spend_cap"
CAMPAIGN_FIELDS: Final = (
    "id,name,objective,status,effective_status,daily_budget,lifetime_budget,spend_cap,"
    "start_time,stop_time"
)
INSIGHTS_FIELDS: Final = "campaign_id,spend,impressions,clicks"
AD_SET_FIELDS: Final = "id,name,campaign_id,status,targeting"
AD_FIELDS: Final = "id,name,adset_id,status,effective_status,creative{id,object_story_spec}"
# Genders in a targeting spec: "1 targets males and 2 targets females" (none: all).
GENDER_CODES: Final[Mapping[str, int]] = {"male": 1, "female": 2}
# What an ad set optimizes for and is billed by, per objective the product makes ads for;
# its campaign carries the budget ("a budget on the campaign or on its ad sets, not
# both"), so the ad set has none and bids LOWEST_COST_WITHOUT_CAP (no bid amount).
AD_SET_GOALS: Final[Mapping[str, str]] = {
    "OUTCOME_TRAFFIC": "LINK_CLICKS",
    "OUTCOME_AWARENESS": "REACH",
}
BILLING_EVENT: Final = "IMPRESSIONS"
BID_STRATEGY: Final = "LOWEST_COST_WITHOUT_CAP"
# Writing this spend cap takes the cap off.
NO_SPEND_CAP: Final = 922_337_203_685_478
# Currencies whose amounts are whole units (offset 1); every other has offset 100.
OFFSET_ONE: Final = frozenset(
    {"CLP", "COP", "CRC", "HUF", "IDR", "ISK", "JPY", "KRW", "PYG", "TWD", "VND"}
)
# Ad accounts: "too many calls to this ad account".
ADS_THROTTLE_CODES: Final = frozenset({80004})
DEFAULT_WAIT_SECONDS: Final = 60.0

CAMPAIGN_STATUSES: Final[Mapping[str, AdCampaignStatus]] = {
    "ACTIVE": "active",
    "PAUSED": "paused",
    "DELETED": "removed",
    "ARCHIVED": "removed",
}
ACCOUNT_STATUSES: Final[Mapping[int, AdAccountStatus]] = {
    1: "active",
    9: "active",  # in grace period
    7: "pending",  # pending risk review
    2: "disabled",
    3: "disabled",  # unsettled
    101: "closed",
}


def offset(currency: str) -> int:
    return 1 if currency.upper() in OFFSET_ONE else 100


def budget_minor(value: int | str, currency: str) -> int:
    return ads.from_units(value, currency, offset(currency))


def budget_value(minor: int, currency: str) -> int:
    """Minor units as Meta's amount, rounded down: a cap never allows more."""
    return ads.to_units(minor, currency, offset(currency))


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        raise PermanentError("Meta returned a body that is not JSON") from None


def error(raw: bytes, status: int, wait_seconds: float = DEFAULT_WAIT_SECONDS) -> ConnectorError:
    """Meta's error answer as a connector error, by its documented code (never its
    message, which may echo a token)."""
    try:
        code = int(_json(raw).get("error", {}).get("code"))
    except (ValueError, AttributeError, TypeError, PermanentError):
        code = 0
    if code in THROTTLE_CODES or code in ADS_THROTTLE_CODES:
        return RateLimitedError(wait_seconds)
    if status >= 500 or code in RETRY_CODES:
        return TransientError(f"Meta Ads is unavailable ({status}, code {code})")
    if code in SIGN_IN_CODES or 200 <= code <= 299:
        return AuthExpiredError(f"Meta refused this sign-in (code {code})")
    return PermanentError(f"Meta Ads refused the request ({status}, code {code})")


def ad_account(raw: bytes) -> AdAccountRead:
    item = _json(raw)
    try:
        code = int(item["account_status"])
        return AdAccountRead(
            account_ref=str(item["id"]),
            name=str(item.get("name") or item["id"]),
            currency=str(item["currency"]).upper(),
            time_zone=str(item["timezone_name"]),
            status=ACCOUNT_STATUSES.get(code, "disabled"),
            detail=f"account_status {code}",
        )
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Meta returned an ad account without its fields") from None


def _moment(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        # "2027-01-01T00:00:00+0530", in the ad account's time zone.
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        raise PermanentError(f"Meta returned an unreadable time: {value!r}") from None


def _first_day(value: Any) -> date | None:
    moment = _moment(value)
    return None if moment is None else moment.date()


def _last_day(value: Any) -> date | None:
    """A stop time is the moment it ends: midnight ends the day before."""
    moment = _moment(value)
    return None if moment is None else (moment - timedelta(seconds=1)).date()


def _amount(value: Any) -> int:
    return 0 if value in (None, "") else int(value)


def campaign(item: Mapping[str, Any], currency: str) -> AdCampaignRead:
    try:
        daily, lifetime = _amount(item.get("daily_budget")), _amount(item.get("lifetime_budget"))
        cap = _amount(item.get("spend_cap"))
        name = str(item["name"])
        budget = (
            AdBudget("daily", budget_minor(daily, currency))
            if daily > 0
            else AdBudget("lifetime", budget_minor(lifetime, currency))
            if lifetime > 0
            else None
        )
        return AdCampaignRead(
            ref=str(item["id"]),
            name=ads.untagged(name),
            status=CAMPAIGN_STATUSES.get(str(item["status"]).upper(), "paused"),
            budget=budget,
            spend_cap_minor=budget_minor(cap, currency) if 0 < cap < NO_SPEND_CAP else None,
            first_day=_first_day(item.get("start_time")),
            last_day=_last_day(item.get("stop_time")),
            tag=ads.tag_of(name),
        )
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Meta returned a campaign without its fields") from None


def campaigns(raw: bytes, currency: str) -> tuple[AdCampaignRead, ...]:
    body = _json(raw)
    if not isinstance(body, Mapping) or not isinstance(body.get("data"), list):
        raise PermanentError("Meta returned campaigns without data")
    return tuple(campaign(item, currency) for item in body["data"])


def _count(value: Any) -> int | None:
    if value in (None, ""):
        return None
    number = int(str(value))
    if number < 0:
        raise ValueError("a negative count")
    return number


def insights(raw: bytes, currency: str) -> tuple[SpendDay, ...]:
    """Daily rows of ``/act_{id}/insights?level=campaign&time_increment=1``."""
    body = _json(raw)
    if not isinstance(body, Mapping) or not isinstance(body.get("data"), list):
        raise PermanentError("Meta returned insights without data")
    out = []
    for row in body["data"]:
        try:
            first, last = (
                date.fromisoformat(row["date_start"]),
                date.fromisoformat(row["date_stop"]),
            )
            if first != last:
                raise ValueError("not one day")
            spend = ads.decimal_minor(str(row.get("spend") or "0"), currency)
            if spend < 0:
                raise ValueError("negative spend")
            out.append(
                SpendDay(
                    campaign_ref=str(row["campaign_id"]),
                    day=first,
                    spend_minor=spend,
                    impressions=_count(row.get("impressions")),
                    clicks=_count(row.get("clicks")),
                )
            )
        except (KeyError, TypeError, ValueError, ArithmeticError):
            raise PermanentError("Meta returned an insights row that is not one day") from None
    return tuple(out)


# Ad sets, ads and their creative (backlog 7.4.2 part 2).


def targeting(
    audience: ads.Audience, locales: Mapping[str, int], keys: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """The product's audience as a Meta targeting spec. ``locales`` maps a language code to
    Meta's locale id (Targeting Search, ``type=adlocale``) and ``keys`` a state or city
    (``mos.core.places``) to Meta's location key (Targeting Search, ``type=adgeolocation``,
    ``location_types`` region or city: "key is a fixed number unique per category"); a
    language or place without one is refused, never dropped. Countries go in
    ``geo_locations.countries``, states in ``regions`` (at most 200) and cities in
    ``cities`` (at most 250), each as ``{"key": …}``, so the city's own area is used."""
    keys = keys or {}
    geo: dict[str, Any] = {}
    kinds = {code: places.parse(code).kind for code in audience.locations}
    missing = [c for c, k in kinds.items() if k != "country" and c not in keys]
    if missing:
        raise PermanentError(f"Meta found no location for {', '.join(missing)}")
    countries = [c for c, k in kinds.items() if k == "country"]
    regions = [{"key": keys[c]} for c, k in kinds.items() if k == "region"]
    cities = [{"key": keys[c]} for c, k in kinds.items() if k == "city"]
    if len(regions) > MAX_REGIONS or len(cities) > MAX_CITIES:
        raise PermanentError(f"Meta takes at most {MAX_REGIONS} states and {MAX_CITIES} cities")
    if countries:
        geo["countries"] = countries
    if regions:
        geo["regions"] = regions
    if cities:
        geo["cities"] = cities
    spec: dict[str, Any] = {
        "geo_locations": geo,
        "age_min": audience.age_min,
        "age_max": audience.age_max,
    }
    if audience.genders:
        spec["genders"] = sorted(GENDER_CODES[g] for g in audience.genders)
    if audience.languages:
        missing = [x for x in audience.languages if x not in locales]
        if missing:
            raise PermanentError(f"Meta has no locale for {', '.join(missing)}")
        spec["locales"] = sorted(locales[x] for x in audience.languages)
    if audience.interests:
        spec["interests"] = [{"id": i.id, "name": i.name} for i in audience.interests]
    return spec


def audience_of(
    spec: Mapping[str, Any], locales: Mapping[str, int], keys: Mapping[str, str] | None = None
) -> ads.Audience:
    """A targeting spec read back as the product's audience (what it does not know, such as
    zip codes, a radius or behaviors, makes it unreadable rather than wider than it reads).
    ``keys`` maps the product's places to Meta's location keys, as for ``targeting``."""
    known = {"geo_locations", "age_min", "age_max", "genders", "locales", "interests"}
    extra = sorted(set(spec) - known)
    if extra:
        raise PermanentError(f"the ad set targets more than the product reads: {extra}")
    geo = spec.get("geo_locations") or {}
    if set(geo) - {"countries", "regions", "cities"}:
        raise PermanentError("the ad set targets places other than countries, states and cities")
    place_of = {str(v): k for k, v in (keys or {}).items()}
    codes = {v: k for k, v in GENDER_CODES.items()}
    by_id = {v: k for k, v in locales.items()}
    try:
        located = list(geo.get("countries") or [])
        for kind in ("regions", "cities"):
            for item in geo.get(kind) or []:
                if set(item) - {"key", "name", "country", "region", "region_id"}:
                    raise PermanentError("the ad set targets a place by more than its key")
                located.append(place_of[str(item["key"])])
        return ads.read_audience(
            {
                "locations": located,
                "age_min": int(spec.get("age_min", 18)),
                "age_max": int(spec.get("age_max", 65)),
                "genders": [codes[int(g)] for g in spec.get("genders") or []],
                "languages": [by_id[int(x)] for x in spec.get("locales") or []],
                "interests": list(spec.get("interests") or []),
            }
        )
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Meta returned targeting the product cannot read") from None


def image_hashes(raw: bytes) -> tuple[str, ...]:
    """The hashes in an ``/act_{id}/adimages`` answer: a map of names to {hash, url, …}."""
    body = _json(raw)
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            if isinstance(node.get("hash"), str):
                found.append(node["hash"])
                return
            for v in node.values():
                walk(v)

    walk(body)
    if not found:
        raise PermanentError("Meta returned no image hash")
    return tuple(found)


AD_STATUSES: Final = CAMPAIGN_STATUSES


def _ad(item: Mapping[str, Any]) -> tuple[str, AdRead]:
    creative = item.get("creative") or {}
    story = creative.get("object_story_spec") or {}
    link = story.get("link_data") or {}
    hashes = tuple(str(h) for h in [link.get("image_hash")] if h)
    name = str(item["name"])
    read = AdRead(
        ref=str(item["id"]),
        name=ads.untagged(name),
        status=AD_STATUSES.get(str(item["status"]).upper(), "paused"),
        creative_ref=str(creative["id"]) if creative.get("id") else None,
        image_refs=hashes,
        tag=ads.tag_of(name),
        detail=str(item.get("effective_status") or ""),
    )
    return str(item["adset_id"]), read


def ad_sets(
    sets_raw: bytes,
    ads_raw: bytes,
    locales: Mapping[str, int],
    keys: Mapping[str, str] | None = None,
) -> tuple[AdGroupRead, ...]:
    """``/{campaign_id}/adsets`` and ``/{campaign_id}/ads`` read together."""
    sets, listed = _json(sets_raw), _json(ads_raw)
    for body in (sets, listed):
        if not isinstance(body, Mapping) or not isinstance(body.get("data"), list):
            raise PermanentError("Meta returned ad sets or ads without data")
    try:
        by_set: dict[str, list[AdRead]] = {}
        for item in listed["data"]:
            set_ref, read = _ad(item)
            by_set.setdefault(set_ref, []).append(read)
        out = []
        for item in sets["data"]:
            name = str(item["name"])
            out.append(
                AdGroupRead(
                    ref=str(item["id"]),
                    campaign_ref=str(item["campaign_id"]),
                    name=ads.untagged(name),
                    status=AD_STATUSES.get(str(item["status"]).upper(), "paused"),
                    audience=audience_of(item.get("targeting") or {}, locales, keys).stored(),
                    ads=tuple(by_set.get(str(item["id"]), [])),
                    tag=ads.tag_of(name),
                )
            )
        return tuple(out)
    except (KeyError, TypeError, ValueError):
        raise PermanentError("Meta returned an ad set or ad without its fields") from None
