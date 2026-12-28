"""The product's own ad action payloads, the same on every platform (backlog 7.2.1).

``ads.create_campaign``::

    {"campaign_key": "camp-0193…", "name": "Monsoon fares", "objective": "OUTCOME_TRAFFIC",
     "budget": {"kind": "daily", "amount_minor": 200000},
     "first_day": "2027-01-01", "last_day": "2027-01-31", "time_zone": "Asia/Kolkata",
     "spend": {…}, "activate": true}

``campaign_key`` stays the same over every attempt of one creation (each attempt after an
unknown answer is its own gateway request with its own idempotency key), so the campaign
is found again by its tag in its name (``tag``). ``objective`` is the platform's own value
(Meta's ``OUTCOME_*``, Google's advertising channel type). ``spend`` is what the gateway
held (``mos.budget.exposure``): ``exposure`` writes it from the platform's rules, and a
connector refuses a campaign whose most-it-can-spend is above it.

``ads.budget_change``: ``{"campaign_ref", "budget", "first_day", "last_day", "time_zone",
"spend"}`` for the days left (``first_day`` is the first day the new budget applies); its
``spend.replaces_from`` says from which day the campaign's earlier reservations stop
counting (``mos.budget.ledger``).
``ads.pause`` and ``ads.resume`` (turn a paused campaign on again, within its days and
what its launch reserved): ``{"campaign_ref"}``.

Ad groups and ads (backlog 7.4.2 part 2). ``ads.create_campaign`` may carry the campaign's
ad group (Meta: ad set; Google: ad group) and its ad::

    "ad_group": {"key": "ad-0193…:g1", "name": "Monsoon fares",
                 "audience": {"locations": ["IN"], "age_min": 25, "age_max": 44,
                              "genders": [], "languages": [], "interests": []}},
    "ad": {"key": "ad-0193…:g1:a1", "name": "Monsoon fares",
           "creative": {"adaptation_id": "…", "text": "…", "link": "https://…",
                        "images": [{"asset_version_id": "…", "sha256": "…",
                                    "mime": "image/jpeg"}]}}

The audience is the product's own (``Audience``), mapped per platform by the connector; a
field the platform's docs do not offer is refused (``audience_refusals``), never dropped.
Keys stay the same over every attempt, so ad groups and ads are found again by the tag in
their names like campaigns. A connector uploads the creative's images first (Meta: ad
images, by hash; Google: image assets), makes everything paused, reads it back and only
then turns it on.

``ads.creative_swap``: ``{"campaign_ref", "ad_group_ref", "replaces_ref", "ad"}``: a new
ad with approved creative in the ad group, made paused, read back and turned on, then the
ad it replaces paused (Meta's ad creatives take no new content once made). It spends
nothing new: the campaign's budget and its cap stay as the launch reserved them.
``ads.audience_change``: ``{"campaign_ref", "ad_group_ref", "audience"}``: the ad group's
whole audience replaced, read back as asked; it spends nothing new either.

Where an ad sends people (Chat-Click Ads and Form Funnel). A creative carries a
``destination``; without one it is ``{"kind": "website"}`` and needs its ``link``::

    "destination": {"kind": "whatsapp", "greeting": "Hi! Ask us about Goa trips.",
                    "ice_breakers": ["Prices?", "Best dates?"], "prefill": null}
    "destination": {"kind": "lead_form", "button": "SIGN_UP",
                    "form": {"key": "ad-0193…:f1", "name": "Goa winter", "fields":
                             ["full_name", "phone"], "questions": [{"key": "dates",
                             "label": "When do you want to travel?"}],
                             "privacy_url": "https://…", "privacy_text": "Privacy policy",
                             "thank_you": "Thanks! We will call you today.",
                             "consent": "Send me offers on WhatsApp"}}

A chat ad opens the brand's WhatsApp number (the one linked to the Page the ads run as)
with the greeting filled in; a form ad opens a form inside the ad. Neither needs a link.
The form is made by the connector with the ad (its key finds it again), so it keeps the
launch's gateway key like the ad itself.
"""

import hashlib
import itertools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Final

from mos.connectors.sdk import AdBudget, Ads, PermanentError
from mos.core import places
from mos.core.money import exponent, format_minor

GENDERS: Final = ("female", "male")
MAX_LOCATIONS: Final = 50
MAX_LANGUAGES: Final = 20
MAX_INTERESTS: Final = 25
MAX_IMAGES: Final = 10
_LANGUAGE = re.compile(r"^[a-z]{2,3}$")
_INTEREST = re.compile(r"^\d{1,20}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_FORM_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

# Where an ad sends people: a website (its link), a chat with the brand's WhatsApp number,
# or a form inside the ad.
WEBSITE: Final = "website"
CHAT: Final = "whatsapp"
FORM: Final = "lead_form"
DESTINATIONS: Final = (WEBSITE, CHAT, FORM)
MAX_GREETING: Final = 300
MAX_ICE_BREAKERS: Final = 3  # Meta's examples show three; the product takes no more
MAX_ICE_BREAKER: Final = 80
# What a chat ad fills in for the person to send when it offers no ready questions.
DEFAULT_PREFILL: Final = "Hi! I saw your ad and would like to know more."
# The contact details a form asks for, filled in from the person's profile, and the
# button that opens it (Meta's lead ad call to action types).
FORM_FIELDS: Final = ("full_name", "email", "phone", "city")
FORM_BUTTONS: Final = ("SIGN_UP", "GET_QUOTE", "LEARN_MORE", "APPLY_NOW", "SUBSCRIBE")
MAX_QUESTIONS: Final = 3
MAX_LABEL: Final = 80
MAX_PRIVACY_TEXT: Final = 70  # leadgen_forms privacy_policy.link_text
# A form's consent box agrees to offers on one channel, whose address the form asks for.
CONSENT_CHANNELS: Final = {"whatsapp": "phone", "email": "email"}

CREATE: Final = "ads.create_campaign"
BUDGET: Final = "ads.budget_change"
PAUSE: Final = "ads.pause"
RESUME: Final = "ads.resume"
CREATIVE: Final = "ads.creative_swap"
AUDIENCE: Final = "ads.audience_change"
ACTIONS: Final = (CREATE, BUDGET, PAUSE, RESUME, CREATIVE, AUDIENCE)
SPEND: Final = "campaign_spend"
# Leads from the forms in the account's ads (Meta: ``/{form_id}/leads``), by day sent.
LEADS: Final = "ad_leads"
MAX_NAME: Final = 200
MAX_DAYS: Final = 366
_TAG = re.compile(r" \[mos ([0-9a-f]{10})\]$")


def tag(campaign_key: str) -> str:
    return hashlib.sha256(campaign_key.encode()).hexdigest()[:10]


def tagged(name: str, campaign_key: str) -> str:
    """The name the platform keeps: the person's name and the product's tag."""
    return f"{name} [mos {tag(campaign_key)}]"


def tag_of(name: str) -> str | None:
    found = _TAG.search(name)
    return found.group(1) if found else None


def untagged(name: str) -> str:
    return _TAG.sub("", name)


# Platform amounts at the connector boundary, never through a float.


def from_units(value: int | str, currency: str, units_per_major: int) -> int:
    """A platform amount counted in ``units_per_major`` per currency unit (Meta's offset,
    Google's micros 1,000,000) in minor units, rounded half up when it does not divide."""
    scaled = Decimal(int(value)) * (Decimal(10) ** exponent(currency)) / Decimal(units_per_major)
    return int(scaled.to_integral_value(rounding=ROUND_HALF_UP))


def to_units(minor: int, currency: str, units_per_major: int, *, up: bool = False) -> int:
    """Minor units as a platform amount; a cap is rounded down so it never allows more."""
    scaled = Decimal(minor) * Decimal(units_per_major) / (Decimal(10) ** exponent(currency))
    return int(scaled.to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR))


def decimal_minor(value: str, currency: str) -> int:
    """A decimal string in currency units ("5339.5") in minor units, rounded half up."""
    scaled = Decimal(value).scaleb(exponent(currency))
    return int(scaled.to_integral_value(rounding=ROUND_HALF_UP))


# The most a budget can spend, from the platform's documented rules.


def _ceil_ratio(amount: int, ratio: tuple[int, int]) -> int:
    n, d = ratio
    return -(-amount * n // d)


def _month_spans(first: date, last: date) -> list[int]:
    """Days of ``first``..``last`` in each calendar month they touch."""
    spans, day = [], first
    while day <= last:
        nxt = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        end = min(last, nxt - timedelta(days=1))
        spans.append((end - day).days + 1)
        day = end + timedelta(days=1)
    return spans


def exposure(
    ads: Ads, budget: AdBudget, first_day: date, last_day: date, time_zone: str, currency: str
) -> dict[str, Any]:
    """``payload["spend"]`` for a budget over ``first_day``..``last_day`` (included)."""
    if last_day < first_day:
        raise ValueError("the last day is before the first")
    if budget.amount_minor <= 0:
        raise ValueError("a budget is above zero")
    out: dict[str, Any] = {
        "currency": currency,
        "first_day": first_day.isoformat(),
        "last_day": last_day.isoformat(),
        "time_zone": time_zone,
    }
    if budget.kind == "lifetime":
        out["total_minor"] = budget.amount_minor
        return out
    per_day = _ceil_ratio(budget.amount_minor, ads.day_most)
    out["per_day_minor"] = per_day
    spans = _month_spans(first_day, last_day)
    if ads.month_most is None:
        out["total_minor"] = per_day * sum(spans)
        return out
    per_month = _ceil_ratio(budget.amount_minor, ads.month_most)
    out["per_month_minor"] = per_month
    out["total_minor"] = sum(min(per_day * days, per_month) for days in spans)
    return out


# Reading the payloads.


@dataclass(frozen=True)
class Spend:
    currency: str
    first_day: date
    last_day: date
    time_zone: str
    total_minor: int


@dataclass(frozen=True)
class Create:
    campaign_key: str
    name: str
    objective: str
    budget: AdBudget
    first_day: date
    last_day: date
    time_zone: str
    spend: Spend
    activate: bool


@dataclass(frozen=True)
class BudgetChange:
    campaign_ref: str
    budget: AdBudget
    first_day: date
    last_day: date
    time_zone: str
    spend: Spend


def _text(payload: Mapping[str, Any], key: str, most: int = MAX_NAME) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > most:
        raise PermanentError(f"{key} is text of 1 to {most} characters")
    return value.strip()


def _day(payload: Mapping[str, Any], key: str) -> date:
    value = payload.get(key)
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise PermanentError(f"{key} is a day (YYYY-MM-DD)") from None


def _budget(payload: Mapping[str, Any]) -> AdBudget:
    raw = payload.get("budget")
    if not isinstance(raw, Mapping):
        raise PermanentError("budget is {kind, amount_minor}")
    kind, amount = raw.get("kind"), raw.get("amount_minor")
    if kind not in ("daily", "lifetime"):
        raise PermanentError("budget.kind is daily or lifetime")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise PermanentError("budget.amount_minor is a whole number above 0")
    return AdBudget(kind, amount)


def _spend(payload: Mapping[str, Any]) -> Spend:
    raw = payload.get("spend")
    if not isinstance(raw, Mapping):
        raise PermanentError("a spending action states its spend")
    total = raw.get("total_minor")
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise PermanentError("spend.total_minor is a whole number above 0")
    return Spend(
        str(raw.get("currency", "")),
        _day(raw, "first_day"),
        _day(raw, "last_day"),
        str(raw.get("time_zone", "")),
        total,
    )


def _days(payload: Mapping[str, Any]) -> tuple[date, date, str]:
    first, last = _day(payload, "first_day"), _day(payload, "last_day")
    if last < first:
        raise PermanentError("the last day is before the first")
    if (last - first).days + 1 > MAX_DAYS:
        raise PermanentError(f"a campaign runs at most {MAX_DAYS} days at a time")
    return first, last, _text(payload, "time_zone", 64)


def read_create(payload: Mapping[str, Any]) -> Create:
    first, last, zone = _days(payload)
    return Create(
        _text(payload, "campaign_key", 120),
        _text(payload, "name", MAX_NAME - 20),
        _text(payload, "objective", 60),
        _budget(payload),
        first,
        last,
        zone,
        _spend(payload),
        payload.get("activate", True) is not False,
    )


def read_budget_change(payload: Mapping[str, Any]) -> BudgetChange:
    first, last, zone = _days(payload)
    return BudgetChange(
        _text(payload, "campaign_ref", 200), _budget(payload), first, last, zone, _spend(payload)
    )


def check_reserved(
    ads: Ads,
    budget: AdBudget,
    first_day: date,
    last_day: date,
    time_zone: str,
    spend: Spend,
    currency: str,
) -> int:
    """The platform caps too: refuse a budget that could spend more than was reserved for
    it, in another currency or other days. Returns the reserved total."""
    if spend.currency != currency:
        raise PermanentError(f"the ad account spends {currency}, the reservation {spend.currency}")
    if (spend.first_day, spend.last_day, spend.time_zone) != (first_day, last_day, time_zone):
        raise PermanentError("the reservation covers other days than the campaign")
    most = exposure(ads, budget, first_day, last_day, time_zone, currency)["total_minor"]
    if most > spend.total_minor:
        raise PermanentError(
            f"the budget could spend {format_minor(most, currency)}, more than the "
            f"{format_minor(spend.total_minor, currency)} set aside for it"
        )
    return spend.total_minor


# Audiences, in the product's own shape.


@dataclass(frozen=True)
class Interest:
    # The platform's own id (Meta: an ``adinterest`` from Targeting Search) and its name.
    id: str
    name: str


@dataclass(frozen=True)
class Audience:
    """Who an ad group reaches: places (``mos.core.places``: countries, states and cities),
    ages (``age_max`` 65 means 65 and over), genders (none: everyone), languages (ISO 639)
    and interests."""

    locations: tuple[str, ...]
    age_min: int = 18
    age_max: int = 65
    genders: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    interests: tuple[Interest, ...] = ()

    def stored(self) -> dict[str, Any]:
        return {
            "locations": list(self.locations),
            "age_min": self.age_min,
            "age_max": self.age_max,
            "genders": list(self.genders),
            "languages": list(self.languages),
            "interests": [{"id": i.id, "name": i.name} for i in self.interests],
        }


def read_audience(raw: Any) -> Audience:
    """An audience as stored or sent; sorted and without duplicates, so two equal audiences
    compare equal. Raises ``PermanentError`` naming what is wrong."""
    if not isinstance(raw, Mapping):
        raise PermanentError("an audience is {locations, age_min, age_max, …}")
    locations = raw.get("locations")
    if not isinstance(locations, list) or not 1 <= len(locations) <= MAX_LOCATIONS:
        raise PermanentError(f"an audience names 1 to {MAX_LOCATIONS} places")
    try:
        countries = tuple(places.normalize([str(x) for x in locations]))
    except ValueError as e:
        raise PermanentError(f"locations: {e}") from None
    ages = (raw.get("age_min", 18), raw.get("age_max", 65))
    if not all(isinstance(a, int) and not isinstance(a, bool) and 13 <= a <= 65 for a in ages):
        raise PermanentError("ages are whole years from 13 to 65")
    if ages[0] > ages[1]:
        raise PermanentError("age_min is above age_max")
    picked = {str(x) for x in raw.get("genders") or []}
    if not picked <= set(GENDERS):
        raise PermanentError("genders are female or male (none: everyone)")
    genders = () if picked == set(GENDERS) else tuple(sorted(picked))
    languages = tuple(sorted({str(x).strip().lower() for x in raw.get("languages") or []}))
    if len(languages) > MAX_LANGUAGES or not all(_LANGUAGE.match(x) for x in languages):
        raise PermanentError(f"languages are up to {MAX_LANGUAGES} two- or three-letter codes")
    interests: dict[str, Interest] = {}
    for item in raw.get("interests") or []:
        if not isinstance(item, Mapping) or not _INTEREST.match(str(item.get("id", ""))):
            raise PermanentError("an interest is the platform's id (digits) and its name")
        name = str(item.get("name") or "").strip()[:200]
        interests[str(item["id"])] = Interest(str(item["id"]), name)
    if len(interests) > MAX_INTERESTS:
        raise PermanentError(f"an audience takes at most {MAX_INTERESTS} interests")
    return Audience(
        countries,
        int(ages[0]),
        int(ages[1]),
        genders,
        languages,
        tuple(interests[k] for k in sorted(interests)),
    )


def audience_refusals(ads: Ads, audience: Audience) -> list[str]:
    """What of the audience the platform does not take, in words (empty: all of it)."""
    out = []
    asked = {
        "genders": bool(audience.genders),
        "languages": bool(audience.languages),
        "interests": bool(audience.interests),
    }
    if any(places.parse(x).kind != "country" for x in audience.locations):
        asked["local_places"] = True
    for field_name, used in asked.items():
        if used and field_name not in ads.audience_fields:
            words = "states or cities" if field_name == "local_places" else field_name
            out.append(f"{ads.name} ad groups take no {words} here")
    if ads.age_steps is not None:
        steps = ads.age_steps
        ends = {s - 1 for s in steps[1:]} | {65}
        if audience.age_min not in steps or audience.age_max not in ends:
            ranges = (
                ", ".join(f"{a}-{b - 1}" for a, b in itertools.pairwise(steps)) + f", {steps[-1]}+"
            )
            out.append(f"{ads.name} targets ages in ranges ({ranges}): start and end on them")
    return out


@dataclass(frozen=True)
class Image:
    asset_version_id: str
    sha256: str
    mime: str


@dataclass(frozen=True)
class Question:
    # A question of the form's own, answered in the person's words.
    key: str
    label: str


@dataclass(frozen=True)
class LeadForm:
    """A form inside an ad: the contact details it asks for (at least a phone number or an
    email address), up to three questions of the brand's own, the brand's privacy policy
    (every form links to one), the thank-you words, and an optional box the person ticks
    to agree to marketing (never ticked for them)."""

    key: str
    name: str
    fields: tuple[str, ...]
    questions: tuple[Question, ...]
    privacy_url: str
    privacy_text: str
    thank_you: str
    consent: str | None = None
    # The channel a ticked consent box agrees to (``mos.contacts`` channels): its address
    # must be one the form asks for.
    consent_channel: str = "whatsapp"

    def stored(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "fields": list(self.fields),
            "questions": [{"key": q.key, "label": q.label} for q in self.questions],
            "privacy_url": self.privacy_url,
            "privacy_text": self.privacy_text,
            "thank_you": self.thank_you,
            "consent": self.consent,
            "consent_channel": self.consent_channel,
        }


@dataclass(frozen=True)
class Destination:
    """Where an ad sends people (``DESTINATIONS``): a chat carries the words it opens
    with and up to three ready questions; a form ad carries its form and button."""

    kind: str = WEBSITE
    greeting: str | None = None
    ice_breakers: tuple[str, ...] = ()
    # The words filled in for the person to send (when there are no ice breakers).
    prefill: str | None = None
    form: LeadForm | None = None
    button: str | None = None


@dataclass(frozen=True)
class Creative:
    """Approved creative as an ad shows it: the adaptation's text, the link it opens and
    its images (asset versions, uploaded to the platform before the ad is made). A chat or
    form ad has no link of its own (``link`` is empty)."""

    adaptation_id: str
    text: str
    link: str
    images: tuple[Image, ...]
    destination: Destination = Destination()


@dataclass(frozen=True)
class AdGroupIn:
    key: str
    name: str
    audience: Audience


@dataclass(frozen=True)
class AdIn:
    key: str
    name: str
    creative: Creative


def _https(raw: Mapping[str, Any], key: str) -> str:
    value = _text(raw, key, 2000)
    if not value.startswith("https://") or any(ch.isspace() for ch in value):
        raise PermanentError(f"{key} is an https:// address")
    return value


def read_form(raw: Any) -> LeadForm:
    """A lead form as stored or sent. Raises ``PermanentError`` naming what is wrong."""
    if not isinstance(raw, Mapping):
        raise PermanentError("a form is {key, name, fields, questions, privacy_url, …}")
    fields = [str(x) for x in raw.get("fields") or []]
    if not fields or len(set(fields)) != len(fields) or not set(fields) <= set(FORM_FIELDS):
        raise PermanentError(f"a form asks for some of {', '.join(FORM_FIELDS)}, each once")
    if not {"email", "phone"} & set(fields):
        raise PermanentError("a form asks for a phone number or an email address")
    questions = []
    for item in raw.get("questions") or []:
        if not isinstance(item, Mapping) or not _FORM_KEY.match(str(item.get("key", ""))):
            raise PermanentError("a question is {key (a-z, 0-9, _), label}")
        questions.append(Question(str(item["key"]), _text(item, "label", MAX_LABEL)))
    if len(questions) > MAX_QUESTIONS or len({q.key for q in questions}) != len(questions):
        raise PermanentError(f"a form asks at most {MAX_QUESTIONS} questions of its own")
    if {q.key for q in questions} & set(FORM_FIELDS):
        raise PermanentError("a question's key is not one of the contact details")
    consent = raw.get("consent")
    channel = str(raw.get("consent_channel") or "whatsapp")
    if channel not in CONSENT_CHANNELS:
        raise PermanentError("a form's consent is for whatsapp or email")
    if consent not in (None, "") and CONSENT_CHANNELS[channel] not in fields:
        words = "phone number" if channel == "whatsapp" else "email address"
        raise PermanentError(f"a form that asks to send offers by {channel} asks for a {words}")
    return LeadForm(
        _text(raw, "key", 160),
        _text(raw, "name", MAX_NAME - 20),
        tuple(f for f in FORM_FIELDS if f in fields),
        tuple(questions),
        _https(raw, "privacy_url"),
        _text(raw, "privacy_text", MAX_PRIVACY_TEXT),
        _text(raw, "thank_you", 500),
        None if consent in (None, "") else _text(raw, "consent", 500),
        channel,
    )


def read_destination(raw: Any) -> Destination:
    if raw is None:
        return Destination()
    if not isinstance(raw, Mapping) or raw.get("kind") not in DESTINATIONS:
        raise PermanentError(f"a destination's kind is one of {', '.join(DESTINATIONS)}")
    kind = str(raw["kind"])
    if kind == WEBSITE:
        return Destination()
    if kind == CHAT:
        greeting = raw.get("greeting")
        breakers = [str(x).strip() for x in raw.get("ice_breakers") or []]
        if len(breakers) > MAX_ICE_BREAKERS or not all(
            0 < len(x) <= MAX_ICE_BREAKER for x in breakers
        ):
            raise PermanentError(
                f"a chat ad offers up to {MAX_ICE_BREAKERS} ready questions of up to "
                f"{MAX_ICE_BREAKER} characters"
            )
        prefill = raw.get("prefill")
        return Destination(
            CHAT,
            None if greeting in (None, "") else _text(raw, "greeting", MAX_GREETING),
            tuple(breakers),
            prefill=None if prefill in (None, "") else _text(raw, "prefill", MAX_GREETING),
        )
    button = str(raw.get("button") or FORM_BUTTONS[0])
    if button not in FORM_BUTTONS:
        raise PermanentError(f"a form ad's button is one of {', '.join(FORM_BUTTONS)}")
    return Destination(FORM, form=read_form(raw.get("form")), button=button)


def destination_stored(d: Destination) -> dict[str, Any]:
    if d.kind == CHAT:
        return {
            "kind": CHAT,
            "greeting": d.greeting,
            "ice_breakers": list(d.ice_breakers),
            "prefill": d.prefill,
        }
    if d.kind == FORM:
        assert d.form is not None  # noqa: S101 (read_destination)
        return {"kind": FORM, "button": d.button, "form": d.form.stored()}
    return {"kind": WEBSITE}


def _creative(raw: Any) -> Creative:
    if not isinstance(raw, Mapping):
        raise PermanentError("an ad states its creative")
    destination = read_destination(raw.get("destination"))
    link = _https(raw, "link") if destination.kind == WEBSITE else ""
    images = []
    for item in raw.get("images") or []:
        if not isinstance(item, Mapping) or not _SHA.match(str(item.get("sha256", ""))):
            raise PermanentError("an ad's image is a stored asset version with its sha256")
        images.append(
            Image(str(item.get("asset_version_id", "")), str(item["sha256"]), str(item.get("mime")))
        )
    if not 1 <= len(images) <= MAX_IMAGES:
        raise PermanentError(f"an ad shows 1 to {MAX_IMAGES} images")
    return Creative(
        _text(raw, "adaptation_id", 64),
        _text(raw, "text", 5000),
        link,
        tuple(images),
        destination,
    )


def read_ad_group(raw: Any) -> AdGroupIn:
    if not isinstance(raw, Mapping):
        raise PermanentError("an ad group is {key, name, audience}")
    return AdGroupIn(
        _text(raw, "key", 160),
        _text(raw, "name", MAX_NAME - 20),
        read_audience(raw.get("audience")),
    )


def read_ad(raw: Any) -> AdIn:
    if not isinstance(raw, Mapping):
        raise PermanentError("an ad is {key, name, creative}")
    return AdIn(
        _text(raw, "key", 160), _text(raw, "name", MAX_NAME - 20), _creative(raw.get("creative"))
    )


def check_destination(ads: Ads, objective: str, group: AdGroupIn | None, ad: AdIn | None) -> None:
    """Refuse an ad group or ad the platform's ads do not make for the objective and where
    the ad sends people (what a connector checks before it makes anything)."""
    if group is None:
        return
    destination = ad.creative.destination.kind if ad is not None else WEBSITE
    if destination == WEBSITE:
        if objective not in ads.ad_group_objectives:
            raise PermanentError(f"{ads.name} makes no ad groups for {objective} here")
        if ad is not None and objective not in ads.ad_objectives:
            raise PermanentError(f"{ads.name} makes no ads for {objective} here")
        return
    if objective not in ads.objectives_for(destination):
        words = "chat" if destination == CHAT else "form"
        raise PermanentError(f"{ads.name} makes no {words} ads for {objective} here")


def read_groups(payload: Mapping[str, Any]) -> tuple[AdGroupIn | None, AdIn | None]:
    """A campaign creation's ad group and ad, if it carries them (an ad needs its group)."""
    group = read_ad_group(payload["ad_group"]) if payload.get("ad_group") is not None else None
    ad = read_ad(payload["ad"]) if payload.get("ad") is not None else None
    if ad is not None and group is None:
        raise PermanentError("an ad is made in an ad group")
    return group, ad


@dataclass(frozen=True)
class CreativeSwap:
    campaign_ref: str
    ad_group_ref: str
    replaces_ref: str
    ad: AdIn


@dataclass(frozen=True)
class AudienceChange:
    campaign_ref: str
    ad_group_ref: str
    audience: Audience


def read_creative_swap(payload: Mapping[str, Any]) -> CreativeSwap:
    return CreativeSwap(
        _text(payload, "campaign_ref", 200),
        _text(payload, "ad_group_ref", 200),
        _text(payload, "replaces_ref", 200),
        read_ad(payload.get("ad")),
    )


def read_audience_change(payload: Mapping[str, Any]) -> AudienceChange:
    return AudienceChange(
        _text(payload, "campaign_ref", 200),
        _text(payload, "ad_group_ref", 200),
        read_audience(payload.get("audience")),
    )
