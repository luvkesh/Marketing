"""Core Web Vitals: metric keys, addresses and the readers of the services' answers
(backlog 6.3.1).

Field numbers come from the Chrome UX Report API (``records:queryRecord``; read
2026-12-14, https://developer.chrome.com/docs/crux/api): per origin or page and form factor
(PHONE, DESKTOP), the 75th percentile of what real Chrome users experienced over a rolling
28 days (``collectionPeriod``, ``firstDate`` to ``lastDate``), updated daily around 04:00
UTC. LCP and INP are whole milliseconds; CLS is a unitless score sent as a string with two
decimals. An origin or page with too few visits has no record (the API answers
404 NOT_FOUND), and a record may lack a metric: both are stored as missing, never as zero.
Each field number is stored on the day its 28 days end, with the days it covers.

Lab numbers come from the PageSpeed Insights API v5 (``runPagespeed``; read 2026-12-14,
https://developers.google.com/speed/docs/insights/rest/v5/pagespeedapi/runpagespeed): one
Lighthouse load of one page, ``strategy`` MOBILE or DESKTOP. ``lighthouseResult.audits``
gives ``numericValue`` for ``largest-contentful-paint`` and ``total-blocking-time``
(milliseconds) and ``cumulative-layout-shift`` (unitless). A lab load has no INP, since
nobody interacts with it; total blocking time is the lab's own measure, under its own key.
The same answer also carries ``loadingExperience`` (CrUX field data, which Google says it
will stop serving there): it is never read, so field numbers come only from the CrUX API.

Field and lab numbers, and phones and desktops, have separate metric keys, so no value can
ever mix them (P6 exit 3). Every observation is read from the stored raw payload, so each
number traces back to the service's answer.
"""

import json
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Final, Literal

import httpx

from mos.connectors.sdk import FormFactor, ObservationDraft, ValueStatus

FIELD_RESOURCE: Final = "field_vitals"
LAB_RESOURCE: Final = "lab_run"
CHANNEL: Final = "website"
ORIGIN: Final = "origin"
PAGE: Final = "page"
FORM_FACTORS: Final[tuple[FormFactor, ...]] = ("phone", "desktop")
# The services' names for each form factor.
CRUX_FORM_FACTOR: Final[dict[FormFactor, str]] = {"phone": "PHONE", "desktop": "DESKTOP"}
PSI_STRATEGY: Final[dict[FormFactor, str]] = {"phone": "MOBILE", "desktop": "DESKTOP"}
WINDOW_DAYS: Final = 28
MAX_URL: Final = 200

FieldMetric = Literal["lcp", "inp", "cls"]
LabMetric = Literal["lcp", "cls", "tbt"]
# Our short name -> the CrUX API's metric name.
CRUX_METRICS: Final[dict[FieldMetric, str]] = {
    "lcp": "largest_contentful_paint",
    "inp": "interaction_to_next_paint",
    "cls": "cumulative_layout_shift",
}
# Our short name -> the Lighthouse audit id.
LAB_AUDITS: Final[dict[LabMetric, str]] = {
    "lcp": "largest-contentful-paint",
    "cls": "cumulative-layout-shift",
    "tbt": "total-blocking-time",
}
SCORES: Final = frozenset({"cls"})


def field_key(metric: FieldMetric, form_factor: FormFactor) -> str:
    return f"field_{metric}_p75_{form_factor}"


def lab_key(metric: LabMetric, form_factor: FormFactor) -> str:
    return f"lab_{metric}_{form_factor}"


FIELD_METRICS: Final = tuple(field_key(m, f) for f in FORM_FACTORS for m in CRUX_METRICS)
LAB_METRICS: Final = tuple(lab_key(m, f) for f in FORM_FACTORS for m in LAB_AUDITS)


class AddressError(ValueError):
    """An address that cannot be read for this site."""


def origin_of(domain: str) -> str:
    """A Core Web Vitals account's origin: its account reference is the site's domain."""
    return f"https://{domain.strip().lower().rstrip('.')}"


def page_url(origin: str, value: str) -> str:
    """A page of ``origin`` as the services read it: an HTTPS URL on that host, without a
    query or a fragment. A path ("/flights", or "flights" as people often type it) is taken
    as a page of the origin, and so is the site's address without its scheme."""
    text = value.strip()
    if not text or any(c.isspace() for c in text):
        raise AddressError("that is not a web address")
    if "://" not in text and not text.startswith("/"):
        bare = origin.removeprefix("https://")
        named = text.lower() == bare or text.lower().startswith(
            (f"{bare}/", f"{bare}?", f"{bare}#")
        )
        text = f"https://{text}" if named else f"/{text}"
    if text.startswith("/"):
        text = origin + text
    try:
        url = httpx.URL(text)
        host = url.raw_host.decode("ascii").lower().rstrip(".")
    except (httpx.InvalidURL, UnicodeError, ValueError):
        raise AddressError("that is not a web address") from None
    if url.scheme != "https":
        raise AddressError("pages are read over HTTPS only")
    if f"https://{host}" != origin or url.port is not None:
        raise AddressError(f"that page is not on {origin}")
    if url.query or url.fragment:
        raise AddressError("a page is read without a query (?) or a fragment (#)")
    path = url.raw_path.decode("ascii") or "/"
    normal = origin + path
    if len(normal) > MAX_URL:
        raise AddressError(f"a page address is at most {MAX_URL} characters")
    return normal


def kind_of(origin: str, url: str) -> str:
    """The origin's record covers all its pages; ``https://host/`` is the home page alone."""
    return ORIGIN if url == origin else PAGE


def _day(part: dict[str, Any]) -> date:
    return date(int(part["year"]), int(part["month"]), int(part["day"]))


def _number(value: object, score: bool) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0:
        return None
    exponent = Decimal("0.0001") if score else Decimal(1)
    return number.quantize(exponent, rounding=ROUND_HALF_UP)


def _draft(
    key: str,
    day: date,
    value: Decimal | None,
    kind: str,
    target: str,
    dimensions: dict[str, str],
) -> ObservationDraft:
    status: ValueStatus = "present" if value is not None else "missing"
    return ObservationDraft(
        metric_key=key,
        period_start=day,
        period_end=day,
        grain="day",
        value=value,
        value_status=status,
        channel=CHANNEL,
        entity_type=kind,
        entity_id=target,
        dimensions=dimensions,
    )


def field_observations(raw: bytes) -> list[ObservationDraft]:
    """The field numbers in a stored CrUX read: ``{"read_for": <day>, "answers": [{"target",
    "kind", "form_factor", "status", "body"}]}``, one answer per address and form factor."""
    payload = json.loads(raw)
    read_for = date.fromisoformat(payload["read_for"])
    drafts: list[ObservationDraft] = []
    for answer in payload["answers"]:
        form_factor: FormFactor = "phone" if answer["form_factor"] == "phone" else "desktop"
        target, kind = str(answer["target"]), str(answer["kind"])
        record = answer["body"].get("record") if answer["status"] == 200 else None
        if record is None:
            # Chrome has too little data for this address: missing, never zero.
            for metric in CRUX_METRICS:
                drafts.append(
                    _draft(
                        field_key(metric, form_factor),
                        read_for,
                        None,
                        kind,
                        target,
                        {"service": "crux", "answer": str(answer["status"])},
                    )
                )
            continue
        period = record["collectionPeriod"]
        first, last = _day(period["firstDate"]), _day(period["lastDate"])
        dimensions = {
            "service": "crux",
            "first_date": first.isoformat(),
            "last_date": last.isoformat(),
        }
        metrics = record.get("metrics", {})
        for metric, name in CRUX_METRICS.items():
            found = metrics.get(name, {}).get("percentiles", {}).get("p75")
            value = None if found is None else _number(found, metric in SCORES)
            drafts.append(
                _draft(field_key(metric, form_factor), last, value, kind, target, dimensions)
            )
    return drafts


def lab_observations(raw: bytes) -> list[ObservationDraft]:
    """The lab numbers in a stored PageSpeed Insights run: ``{"url", "kind", "form_factor",
    "body"}``. Only ``lighthouseResult`` is read; ``loadingExperience`` never is."""
    payload = json.loads(raw)
    form_factor: FormFactor = "phone" if payload["form_factor"] == "phone" else "desktop"
    body = payload["body"]
    at = datetime.fromisoformat(str(body["analysisUTCTimestamp"]).replace("Z", "+00:00"))
    at = at.astimezone(UTC)
    audits = body.get("lighthouseResult", {}).get("audits", {})
    dimensions = {"service": "pagespeed", "analysed_at": at.isoformat()}
    drafts: list[ObservationDraft] = []
    for metric, audit_id in LAB_AUDITS.items():
        found = audits.get(audit_id, {}).get("numericValue")
        value = None if found is None else _number(found, metric in SCORES)
        drafts.append(
            _draft(
                lab_key(metric, form_factor),
                at.date(),
                value,
                str(payload["kind"]),
                str(payload["url"]),
                dimensions,
            )
        )
    return drafts
