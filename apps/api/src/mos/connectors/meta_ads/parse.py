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
    AuthExpiredError,
    ConnectorError,
    PermanentError,
    RateLimitedError,
    SpendDay,
    TransientError,
)

VERSION: Final = "v26.0"
ACCOUNT_FIELDS: Final = "id,name,currency,timezone_name,account_status,amount_spent,spend_cap"
CAMPAIGN_FIELDS: Final = (
    "id,name,objective,status,effective_status,daily_budget,lifetime_budget,spend_cap,"
    "start_time,stop_time"
)
INSIGHTS_FIELDS: Final = "campaign_id,spend,impressions,clicks"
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
