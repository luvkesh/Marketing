"""A simulated Core Web Vitals service (backlog 6.3.1).

The twin stands in for the Chrome UX Report API (field numbers) and the PageSpeed Insights
API (lab runs) under the platform key ``simulated_web_vitals`` and the channel ``website``,
so a site's speed can be read end to end before the product's Google Cloud API key exists.
It serves only the demo realm and makes no network calls. Its answers have the shapes the
real services document (``mos.connectors.web_vitals``), and its numbers are made up from a
hash of the address, the form factor and the day: phones are slower than desktops, and a
lab run is never the field value.

The account reference is the site's domain; the origin read is ``https://<domain>``. A
sync (resource ``field_vitals``) reads the origin and the account's tracked pages for
phones and desktops: one CrUX record each, its 28 days ending on the window's last day.

Failure injection, for tests and demos:

- the account reference's last ``:`` part: ``auth_expired`` and ``rate_limited`` refuse
  every call; ``no_data``: Chrome has too little data for the origin and every page;
- a page whose path contains ``nodata`` has no record (404), and one whose path contains
  ``no-inp`` has a record without INP (too few interactions);
- a lab run of a page whose path contains ``lab-fails`` is refused, as PageSpeed Insights
  refuses a page it cannot load.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    FormFactor,
    Health,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    Verification,
    WebVitals,
)
from mos.connectors.web_vitals import (
    CRUX_FORM_FACTOR,
    FIELD_METRICS,
    FIELD_RESOURCE,
    FORM_FACTORS,
    LAB_METRICS,
    PSI_STRATEGY,
    WINDOW_DAYS,
    AddressError,
    field_observations,
    kind_of,
    lab_observations,
    origin_of,
    page_url,
)

PLATFORM: Final = "simulated_web_vitals"
NOT_FOUND: Final = {
    "error": {"code": 404, "message": "chrome ux report data not found", "status": "NOT_FOUND"}
}


def _flag(account_ref: str) -> str:
    return account_ref.rsplit(":", 1)[1] if ":" in account_ref else ""


def _origin(account_ref: str) -> str:
    return origin_of(account_ref.split(":", 1)[0])


def _hash(*parts: object) -> int:
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:12], 16)


def _date(day: date) -> dict[str, int]:
    return {"year": day.year, "month": day.month, "day": day.day}


def _record(target: str, kind: str, form_factor: FormFactor, last: date) -> dict[str, Any]:
    """One CrUX record, as ``records:queryRecord`` answers."""
    # The same page on the same day, a phone 1.4 times slower than a desktop.
    h = _hash(target, last)
    slower = Decimal("1.4") if form_factor == "phone" else Decimal(1)
    lcp = int((1200 + h % 2600) * slower)
    inp = int((60 + (h // 7) % 400) * slower)
    cls = Decimal((h // 11) % 30) / 100
    metrics: dict[str, Any] = {
        "largest_contentful_paint": {"percentiles": {"p75": lcp}},
        "cumulative_layout_shift": {"percentiles": {"p75": f"{cls:.2f}"}},
    }
    if "no-inp" not in target:
        metrics["interaction_to_next_paint"] = {"percentiles": {"p75": inp}}
    key: dict[str, str] = {"formFactor": CRUX_FORM_FACTOR[form_factor]}
    key["origin" if kind == "origin" else "url"] = target
    return {
        "record": {
            "key": key,
            "metrics": metrics,
            "collectionPeriod": {
                "firstDate": _date(last - timedelta(days=WINDOW_DAYS - 1)),
                "lastDate": _date(last),
            },
        }
    }


def _lab(url: str, form_factor: FormFactor, at: datetime) -> dict[str, Any]:
    """One PageSpeed Insights answer, as ``runPagespeed`` returns it (the parts we read,
    and a ``loadingExperience`` that is never read)."""
    h = _hash(url, "lab", at.date())
    slower = 1.6 if form_factor == "phone" else 1.0
    audits = {
        "largest-contentful-paint": {
            "id": "largest-contentful-paint",
            "numericValue": round((900 + h % 3800 + (h % 97) / 100) * slower, 2),
            "numericUnit": "millisecond",
        },
        "cumulative-layout-shift": {
            "id": "cumulative-layout-shift",
            "numericValue": ((h // 13) % 3000) / 10000,
            "numericUnit": "unitless",
        },
        "total-blocking-time": {
            "id": "total-blocking-time",
            "numericValue": round((20 + (h // 17) % 880) * slower, 1),
            "numericUnit": "millisecond",
        },
    }
    return {
        "kind": "pagespeedonline#result",
        "id": url,
        "analysisUTCTimestamp": at.isoformat().replace("+00:00", "Z"),
        "lighthouseResult": {
            "requestedUrl": url,
            "finalUrl": url,
            "fetchTime": at.isoformat().replace("+00:00", "Z"),
            "configSettings": {"formFactor": "mobile" if form_factor == "phone" else "desktop"},
            "audits": audits,
        },
        # Field data PageSpeed Insights still carries: deliberately absurd, so a test shows
        # it never reaches a stored number.
        "loadingExperience": {
            "id": url,
            "metrics": {"LARGEST_CONTENTFUL_PAINT_MS": {"percentile": 999999, "category": "SLOW"}},
        },
    }


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


class SimulatedWebVitals:
    profile = CapabilityProfile(
        platform=PLATFORM,
        version="2026-12-14",
        channel="website",
        simulated=True,
        sync_resources=(FIELD_RESOURCE,),
        metrics=FIELD_METRICS + LAB_METRICS,
        actions=(),
        # CrUX allows 150 queries a minute per Google Cloud project.
        rate_limit=BucketSpec(capacity=150, refill_per_second=2.5),
        # CrUX updates once a day; a missed day is not yet stale.
        freshness_sla_hours=72,
        sync_interval_hours=24,
        web_vitals=WebVitals(name="Simulated Chrome UX Report and PageSpeed Insights"),
    )

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def _check(self, account: Account) -> None:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        flag = _flag(account.account_ref)
        if flag == "auth_expired":
            raise AuthExpiredError("the API key was refused")
        if flag == "rate_limited":
            raise RateLimitedError(30)

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, f"simulated: field and lab numbers for {_origin(account.account_ref)}")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._check(account)
        if resource != FIELD_RESOURCE:
            raise PermanentError(f"no resource {resource!r}")
        origin = _origin(account.account_ref)
        targets = [origin, *(u for u in account.tracked_urls if u != origin)]
        no_data = _flag(account.account_ref) == "no_data"
        answers: list[dict[str, Any]] = []
        for target in dict.fromkeys(targets):
            kind = kind_of(origin, target)
            for form_factor in FORM_FACTORS:
                found = not no_data and "nodata" not in target
                answers.append(
                    {
                        "target": target,
                        "kind": kind,
                        "form_factor": form_factor,
                        "status": 200 if found else 404,
                        "body": _record(target, kind, form_factor, window.end)
                        if found
                        else NOT_FOUND,
                    }
                )
        raw = _canonical(
            {"service": "crux", "read_for": window.end.isoformat(), "answers": answers}
        )
        return SyncResult(raw, "application/json", tuple(field_observations(raw)))

    async def lab_run(self, account: Account, url: str, form_factor: FormFactor) -> SyncResult:
        self._check(account)
        origin = _origin(account.account_ref)
        try:
            page = page_url(origin, url) if url != origin else origin
        except AddressError as exc:
            raise PermanentError(str(exc)) from None
        if "lab-fails" in page:
            raise PermanentError(
                "PageSpeed Insights could not load the page (FAILED_DOCUMENT_REQUEST)"
            )
        payload = {
            "service": "pagespeed",
            "url": page,
            "kind": kind_of(origin, page),
            "form_factor": form_factor,
            "strategy": PSI_STRATEGY[form_factor],
            "body": _lab(page, form_factor, self._clock().astimezone(UTC)),
        }
        raw = _canonical(payload)
        return SyncResult(raw, "application/json", tuple(lab_observations(raw)))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("the web vitals service only reads")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "the web vitals service only reads")
