"""The Google Business Profile twin's listing upkeep: posts (offers and updates), opening
hours and photos. No network calls; demo accounts only (the twin itself checks that).

Built to the shapes of Google's APIs (read 2026-12-19; links in README.md), so the request a
live connector would send is what the twin keeps as its raw response:
- posts: ``accounts.locations.localPosts`` (My Business v4). ``topicType`` OFFER needs an
  ``event`` with a title and a schedule; ``callToAction`` is ignored on an offer; a Call
  button carries no link;
- hours: ``locations.patch`` (Business Information v1) with ``regularHours.periods`` or
  ``specialHours.specialHourPeriods``;
- photos: ``accounts.locations.media`` (My Business v4) with ``mediaFormat`` PHOTO and a
  ``locationAssociation.category``; other than COVER and PROFILE a photo has a short edge of
  at least 250 pixels and at least 10,240 bytes.
The same request always gives the same id, so asking again after a lost answer finds the
same post, hours or photo.
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from mos.connectors.sdk import ApprovedAction, ExecutionResult, PermanentError

POST = "content.listing_post"
HOURS = "content.listing_hours"
PHOTO = "content.listing_photo"
ACTIONS = (POST, HOURS, PHOTO)
BUTTONS = ("BOOK", "ORDER", "SHOP", "LEARN_MORE", "SIGN_UP", "CALL")
DAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
CATEGORIES = (
    "COVER",
    "PROFILE",
    "EXTERIOR",
    "INTERIOR",
    "PRODUCT",
    "AT_WORK",
    "FOOD_AND_DRINK",
    "MENU",
    "COMMON_AREA",
    "ROOMS",
    "TEAMS",
    "ADDITIONAL",
)
PHOTO_MIN_EDGE = 250
PHOTO_MIN_BYTES = 10_240
PREFIX = {POST: "localPosts/", HOURS: "hours/", PHOTO: "media/"}


def _date(value: object, what: str) -> dict[str, int]:
    try:
        d = date.fromisoformat(str(value))
    except ValueError:
        raise PermanentError(f"{what} is not a date") from None
    return {"year": d.year, "month": d.month, "day": d.day}


def _time(value: object, what: str) -> dict[str, int]:
    text = str(value)
    if len(text) != 5 or text[2] != ":" or not (text[:2] + text[3:]).isdigit():
        raise PermanentError(f"{what} is not a time")
    hours, minutes = int(text[:2]), int(text[3:])
    if hours > 24 or minutes > 59 or (hours == 24 and minutes):
        raise PermanentError(f"{what} is not a time")
    return {"hours": hours, "minutes": minutes}


def _after(open_at: dict[str, int], close_at: dict[str, int]) -> bool:
    return (close_at["hours"], close_at["minutes"]) > (open_at["hours"], open_at["minutes"])


def _post(p: Mapping[str, Any]) -> dict[str, Any]:
    summary = str(p.get("summary") or "").strip()
    if not summary:
        raise PermanentError("a post needs its text")
    body: dict[str, Any] = {"languageCode": str(p.get("language") or "en"), "summary": summary}
    if p.get("kind") == "offer":
        title = str(p.get("title") or "").strip()
        if not title or not p.get("starts_on") or not p.get("ends_on"):
            raise PermanentError("an offer needs a title, a first day and a last day")
        start, end = _date(p["starts_on"], "starts_on"), _date(p["ends_on"], "ends_on")
        if tuple(end.values()) < tuple(start.values()):
            raise PermanentError("an offer ends on or after its first day")
        body["topicType"] = "OFFER"
        body["event"] = {"title": title, "schedule": {"startDate": start, "endDate": end}}
        offer = {
            "couponCode": p.get("coupon_code"),
            "redeemOnlineUrl": p.get("redeem_url"),
            "termsConditions": p.get("terms"),
        }
        body["offer"] = {k: v for k, v in offer.items() if v}
        return body
    body["topicType"] = "STANDARD"
    button = p.get("button")
    if isinstance(button, Mapping):
        action = str(button.get("action"))
        if action not in BUTTONS:
            raise PermanentError(f"unknown button {action!r}")
        if (action == "CALL") != (not button.get("url")):
            raise PermanentError("a button needs a link, except Call")
        body["callToAction"] = {"actionType": action}
        if action != "CALL":
            body["callToAction"]["url"] = str(button["url"])
    return body


def _hours(p: Mapping[str, Any]) -> dict[str, Any]:
    if p.get("kind") == "special_hours":
        day = _date(p.get("starts_on"), "the day")
        period: dict[str, Any] = {"startDate": day}
        if p.get("closed"):
            period["closed"] = True
        else:
            period["openTime"] = _time(p.get("open"), "open")
            period["closeTime"] = _time(p.get("close"), "close")
            if period["openTime"] == period["closeTime"]:
                raise PermanentError("closing must not be at the opening time")
            if not _after(period["openTime"], period["closeTime"]):
                # Open past midnight: the period ends the next day (``endDate``).
                after = date.fromisoformat(str(p.get("starts_on"))) + timedelta(days=1)
                period["endDate"] = {"year": after.year, "month": after.month, "day": after.day}
        return {"updateMask": "specialHours", "specialHours": {"specialHourPeriods": [period]}}
    periods = []
    for raw in p.get("periods") or ():
        if not isinstance(raw, Mapping) or raw.get("day") not in DAYS:
            raise PermanentError("each opening period names a day of the week")
        opens, closes = _time(raw.get("open"), "open"), _time(raw.get("close"), "close")
        if opens == closes:
            raise PermanentError("closing must not be at the opening time")
        # Open past midnight: it closes on the next day (``closeDay``).
        close_day = raw["day"] if _after(opens, closes) else DAYS[(DAYS.index(raw["day"]) + 1) % 7]
        periods.append(
            {
                "openDay": raw["day"],
                "openTime": opens,
                "closeDay": close_day,
                "closeTime": closes,
            }
        )
    if not periods:
        raise PermanentError("regular hours need at least one opening period")
    return {"updateMask": "regularHours", "regularHours": {"periods": periods}}


def _photo(p: Mapping[str, Any]) -> dict[str, Any]:
    category = str(p.get("category"))
    if category not in CATEGORIES:
        raise PermanentError(f"unknown photo category {category!r}")
    if not p.get("sha256"):
        raise PermanentError("a photo needs its picture")
    edge = min(int(p.get("width") or 0), int(p.get("height") or 0))
    if category not in ("COVER", "PROFILE") and (
        edge < PHOTO_MIN_EDGE or int(p.get("size_bytes") or 0) < PHOTO_MIN_BYTES
    ):
        raise PermanentError("the photo is too small for Google")
    return {
        "mediaFormat": "PHOTO",
        "locationAssociation": {"category": category},
        "dataRef": {"resourceName": f"simulated/{p['sha256']}"},
    }


def request_body(action: ApprovedAction) -> dict[str, Any]:
    """The request Google's API takes for this action; refuses what Google would refuse."""
    match action.action_type:
        case "content.listing_post":
            return _post(action.payload)
        case "content.listing_hours":
            return _hours(action.payload)
        case "content.listing_photo":
            return _photo(action.payload)
    raise PermanentError(f"{action.action_type} is not supported")


def ref(account_ref: str, action: ApprovedAction) -> str:
    body = json.dumps(request_body(action), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(f"{account_ref}|{action.action_type}|{body}".encode()).hexdigest()
    return PREFIX[action.action_type] + digest[:16]


def execute(account_ref: str, action: ApprovedAction) -> ExecutionResult:
    body = request_body(action)
    simulate = action.payload.get("simulate")
    if simulate == "fail":
        raw = json.dumps({"error": {"status": "INVALID_ARGUMENT"}}).encode()
        return ExecutionResult("failed", None, raw, "simulated refusal")
    if simulate == "unknown":
        return ExecutionResult("unknown", None, b"", "simulated timeout after send")
    name = ref(account_ref, action)
    raw = json.dumps({"name": name, "request": body}, sort_keys=True).encode()
    return ExecutionResult("succeeded", name, raw)
