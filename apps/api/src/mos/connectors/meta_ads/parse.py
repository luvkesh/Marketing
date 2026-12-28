"""Meta Marketing API payloads, read (backlog 7.2). The simulated Meta Ads platform answers
in the same shapes, so these run on both (README.md has the docs and the date read).

Amounts: budgets and spend caps are in the account currency's "minimum denomination"
(Meta's offset: 100 for most currencies, 1 for CLP, COP, CRC, HUF, IDR, ISK, JPY, KRW,
PYG, TWD and VND), while Insights report ``spend`` as a decimal string in currency units
("5339.5"). Both become ISO 4217 minor units here, without a float.
"""

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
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
    LeadRead,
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
# Click-to-WhatsApp ads (Ads that click to WhatsApp, read 2026-12-28): objectives
# OUTCOME_ENGAGEMENT, OUTCOME_LEADS, OUTCOME_SALES or OUTCOME_TRAFFIC; the ad set's
# ``destination_type`` WHATSAPP, ``optimization_goal`` CONVERSATIONS (offered for all
# four), billed by IMPRESSIONS, ``promoted_object.page_id``; the creative's call to action
# WHATSAPP_MESSAGE with ``value.app_destination`` WHATSAPP and link
# https://api.whatsapp.com/send, the greeting in ``page_welcome_message``.
CHAT_OBJECTIVES: Final = frozenset(
    {"OUTCOME_ENGAGEMENT", "OUTCOME_LEADS", "OUTCOME_SALES", "OUTCOME_TRAFFIC"}
)
CHAT_GOAL: Final = "CONVERSATIONS"
CHAT_LINK: Final = "https://api.whatsapp.com/send"
CHAT_CTA: Final = "WHATSAPP_MESSAGE"
# Lead ads (Lead Forms for Ads, read 2026-12-28): OUTCOME_LEADS, the ad set's
# ``destination_type`` ON_AD and ``optimization_goal`` LEAD_GENERATION, billed by
# IMPRESSIONS, ``promoted_object`` the Page; the creative's call to action one of
# APPLY_NOW, DOWNLOAD, GET_QUOTE, LEARN_MORE, SIGN_UP or SUBSCRIBE with
# ``value.lead_gen_form_id``, link http://fb.me/ (as the page's own example writes it).
FORM_OBJECTIVES: Final = frozenset({"OUTCOME_LEADS"})
FORM_GOAL: Final = "LEAD_GENERATION"
FORM_LINK: Final = "http://fb.me/"
DESTINATION_TYPES: Final[Mapping[str, str]] = {ads.CHAT: "WHATSAPP", ads.FORM: "ON_AD"}
# Questions filled in from the person's profile (leadgen_forms ``questions.type``).
FORM_QUESTION_TYPES: Final[Mapping[str, str]] = {
    "full_name": "FULL_NAME",
    "email": "EMAIL",
    "phone": "PHONE",
    "city": "CITY",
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


def ad_set_goal(objective: str, destination: str = ads.WEBSITE) -> str:
    """The ad set's ``optimization_goal`` for where its ads send people."""
    if destination == ads.CHAT:
        return CHAT_GOAL
    if destination == ads.FORM:
        return FORM_GOAL
    return AD_SET_GOALS.get(objective, "LINK_CLICKS")


def ad_set_fields(page_id: str, destination: str) -> dict[str, Any]:
    """What an ad set for chat or form ads adds: its ``destination_type`` and the Page it
    promotes (nothing for website ads)."""
    if destination not in DESTINATION_TYPES:
        return {}
    return {
        "destination_type": DESTINATION_TYPES[destination],
        "promoted_object": {"page_id": page_id},
    }


def link_data(
    creative: ads.Creative, image_hash: str, form_ref: str | None = None
) -> dict[str, Any]:
    """The creative's ``object_story_spec.link_data`` for where it sends people."""
    d = creative.destination
    out: dict[str, Any] = {"message": creative.text, "image_hash": image_hash}
    if d.kind == ads.CHAT:
        out["link"] = CHAT_LINK
        out["call_to_action"] = {"type": CHAT_CTA, "value": {"app_destination": "WHATSAPP"}}
        if d.greeting or d.ice_breakers or d.prefill:
            out["page_welcome_message"] = welcome_message(d)
    elif d.kind == ads.FORM:
        if form_ref is None:
            raise PermanentError("a form ad is made after its form")
        out["link"] = FORM_LINK
        out["call_to_action"] = {"type": d.button, "value": {"lead_gen_form_id": form_ref}}
    else:
        out["link"] = creative.link
    return out


def welcome_message(d: ads.Destination) -> dict[str, Any]:
    """``page_welcome_message`` as the click-to-WhatsApp page's examples write it: the
    brand's greeting (``message.text``) and either up to three ice breakers the person taps
    (``customer_action_type`` ice_breakers) or the words filled in for them to send
    (autofill_message ``content``)."""
    message: dict[str, Any] = {"text": d.greeting or ""}
    if d.ice_breakers:
        action = "ice_breakers"
        message["ice_breakers"] = [{"title": x} for x in d.ice_breakers]
    else:
        action = "autofill_message"
        message["autofill_message"] = {"content": d.prefill or ads.DEFAULT_PREFILL}
    return {
        "type": "VISUAL_EDITOR",
        "version": 2,
        "landing_screen_type": "welcome_message",
        "media_type": "text",
        "text_format": {"customer_action_type": action, "message": message},
    }


def lead_form_body(form: ads.LeadForm) -> dict[str, Any]:
    """``POST /{page_id}/leadgen_forms`` (Page leadgen_forms reference, read 2026-12-28):
    ``name``, ``questions`` (profile fields by ``type``, the brand's own as CUSTOM with a
    ``key`` and ``label``), ``privacy_policy`` {url, link_text}, ``thank_you_page.title``
    and, when the person may agree to marketing, ``custom_disclaimer`` with one checkbox
    that is not ticked for them. ``block_display_for_non_targeted_viewer`` keeps the form
    to people who saw the ad."""
    questions: list[dict[str, Any]] = [{"type": FORM_QUESTION_TYPES[f]} for f in form.fields]
    questions += [{"type": "CUSTOM", "key": q.key, "label": q.label} for q in form.questions]
    body: dict[str, Any] = {
        "name": ads.tagged(form.name, form.key),
        "questions": questions,
        "privacy_policy": {"url": form.privacy_url, "link_text": form.privacy_text},
        "thank_you_page": {"title": form.thank_you[:60], "body": form.thank_you},
        "block_display_for_non_targeted_viewer": True,
    }
    if form.consent:
        body["custom_disclaimer"] = {
            "title": "Before you send",
            "body": {"text": form.consent},
            "checkboxes": [
                {
                    "key": CONSENT_BOX,
                    "text": form.consent,
                    "is_required": False,
                    "is_checked_by_default": False,
                }
            ],
        }
    return body


# The key of the form's marketing consent box (``custom_disclaimer_responses``).
CONSENT_BOX: Final = "marketing"


def _destination(link: Mapping[str, Any]) -> tuple[str, str | None]:
    cta = link.get("call_to_action") or {}
    value = cta.get("value") or {}
    if cta.get("type") == CHAT_CTA or value.get("app_destination") == "WHATSAPP":
        return ads.CHAT, None
    if value.get("lead_gen_form_id"):
        return ads.FORM, str(value["lead_gen_form_id"])
    return ads.WEBSITE, None


def _ad(item: Mapping[str, Any]) -> tuple[str, AdRead]:
    creative = item.get("creative") or {}
    story = creative.get("object_story_spec") or {}
    link = story.get("link_data") or {}
    hashes = tuple(str(h) for h in [link.get("image_hash")] if h)
    name = str(item["name"])
    destination, form_ref = _destination(link)
    read = AdRead(
        ref=str(item["id"]),
        name=ads.untagged(name),
        status=AD_STATUSES.get(str(item["status"]).upper(), "paused"),
        creative_ref=str(creative["id"]) if creative.get("id") else None,
        image_refs=hashes,
        tag=ads.tag_of(name),
        detail=str(item.get("effective_status") or ""),
        destination=destination,
        form_ref=form_ref,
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


# Leads from forms in ads (Retrieving Leads and Webhooks for Lead Ads, read 2026-12-28).

# Profile questions as the lead's ``field_data`` names them; a form's own questions keep
# their key.
LEAD_FIELDS: Final[Mapping[str, str]] = {
    "full_name": "full_name",
    "email": "email",
    "phone_number": "phone",
    "phone": "phone",
    "city": "city",
}
LEAD_FIELDS_ASKED: Final = "created_time,id,ad_id,form_id,field_data,custom_disclaimer_responses"


def _lead_time(value: Any) -> datetime:
    """``created_time`` is "2026-12-28T07:12:09+0000" when read, a Unix time in webhooks."""
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return datetime.fromtimestamp(int(value), UTC)
    moment = _moment(value)
    if moment is None:
        raise ValueError("a lead without its time")
    return moment.astimezone(UTC)


def lead(item: Mapping[str, Any], form_ref: str | None = None) -> LeadRead:
    """One lead (``GET /{lead_id}`` or an item of ``/{form_id}/leads``): ``field_data`` as
    ``{name, values}``, and ``custom_disclaimer_responses`` as ``{checkbox_key,
    is_checked}`` (asked for by its own field)."""
    try:
        answers: dict[str, str] = {}
        for field in item.get("field_data") or []:
            name = str(field["name"])
            values = [str(v) for v in field.get("values") or [] if str(v).strip()]
            if values:
                answers[LEAD_FIELDS.get(name, name)] = ", ".join(values)[:1000]
        boxes = item.get("custom_disclaimer_responses")
        consented = None
        if isinstance(boxes, list):
            consented = any(
                str(b.get("checkbox_key")) == CONSENT_BOX and _ticked(b.get("is_checked"))
                for b in boxes
            )
        return LeadRead(
            platform_lead_id=str(item["id"]),
            form_ref=str(item.get("form_id") or form_ref or ""),
            ad_ref=str(item["ad_id"]) if item.get("ad_id") else None,
            created_at=_lead_time(item["created_time"]),
            answers=answers,
            consented=consented,
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise PermanentError("Meta returned a lead without its fields") from None


def _ticked(value: Any) -> bool:
    return value is True or str(value).lower() in ("true", "1")


def leads(raw: bytes, form_ref: str) -> tuple[LeadRead, ...]:
    """``GET /{form_id}/leads`` (``filtering`` by ``time_created`` GREATER_THAN the window's
    start); a lead whose form is not this one is refused."""
    body = _json(raw)
    if not isinstance(body, Mapping) or not isinstance(body.get("data"), list):
        raise PermanentError("Meta returned leads without data")
    out = tuple(lead(item, form_ref) for item in body["data"])
    if any(x.form_ref != form_ref for x in out):
        raise PermanentError("Meta returned a lead of another form")
    return out


def leadgen_ids(raw: bytes) -> tuple[tuple[str, str, str], ...]:
    """A ``leadgen`` webhook body (``object`` page): each change's (``leadgen_id``,
    ``page_id``, ``form_id``), to read the lead by its id."""
    body = _json(raw)
    try:
        if body.get("object") != "page":
            return ()
        out = []
        for entry in body.get("entry") or []:
            for change in entry.get("changes") or []:
                if change.get("field") != "leadgen":
                    continue
                value = change["value"]
                out.append((str(value["leadgen_id"]), str(value["page_id"]), str(value["form_id"])))
        return tuple(out)
    except (KeyError, TypeError, AttributeError):
        raise PermanentError("the leadgen webhook body is not readable") from None
