"""Simulated Search Console and Google Analytics page numbers (backlog 6.3.2).

Two twins stand in for the real connectors' page resources, so a site's pages can be read
end to end in demos and tests without a Google sign-in. They serve only the demo realm and
make no network calls. Each builds an answer in the shape the real API documents and parses
it with the real connector's parser, so the rules for zero and missing are the same:

- ``simulated_search_console`` (channel ``organic_search``, resource ``page_search``): the
  account reference is a domain, read as the domain property ``sc-domain:<domain>``. The
  last day before today and today have no final data yet, so their numbers are missing; a page
  is not listed on about one day in seven (a zero for it).
- ``simulated_analytics`` (channel ``website``, resource ``page_traffic``): any HTTPS page.
  Today has not been processed yet, so its numbers are missing; sessions that began on a
  page and their key events are made up from a hash of the page and the day.

Failure injection, for tests and demos: the account reference's last ``:`` part,
``auth_expired`` and ``rate_limited``, refuses every call; ``sampled`` (Analytics) marks the
pages report as sampled and ``thresholded`` (Analytics) withholds pages with fewer than ten
sessions on a day. A page whose path contains ``nodata`` is never listed: zero every day.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from mos.connectors import ga4, search_console
from mos.connectors.pages import AddressError, host_of, https_url, path_of
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    PageNumbers,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    Verification,
)

MAX_WINDOW_DAYS = 92
SEARCH_LAG_DAYS = 2


def _unit(*parts: str) -> float:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _split(account_ref: str) -> tuple[str, str | None]:
    head, _, flag = account_ref.rpartition(":")
    return (head, flag) if head else (account_ref, None)


def _days(window: SyncWindow) -> list[date]:
    return [window.start + timedelta(days=n) for n in range(window.days)]


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


class _Twin:
    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def _today(self) -> date:
        return self._clock().astimezone(UTC).date()

    def _check(self, account: Account, resource: str, expected: str, window: SyncWindow) -> str:
        if account.realm != "demo":
            raise PermanentError("simulated connectors serve only the demo realm")
        _, flag = _split(account.account_ref)
        if flag == "auth_expired":
            raise AuthExpiredError("simulated Google sign-in expired")
        if flag == "rate_limited":
            raise RateLimitedError(30)
        if resource != expected:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        return flag or ""

    async def verify_connection(self, account: Account) -> Health:
        if account.realm != "demo":
            return Health(False, "simulated connectors serve only the demo realm")
        return Health(True, "simulated: page numbers are made up")

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("this service only reads")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "this service only reads")


class SimulatedSearchConsole(_Twin):
    profile = CapabilityProfile(
        platform="simulated_search_console",
        version="2026-12-14",
        channel="organic_search",
        simulated=True,
        sync_resources=(search_console.PAGES,),
        metrics=("page_clicks", "page_impressions", "page_position_impressions"),
        actions=(),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        settlement_days=4,
        page_numbers=PageNumbers(resource=search_console.PAGES),
    )

    def page_address(self, account_ref: str, value: str) -> str:
        domain, _ = _split(account_ref)
        return search_console.property_page(f"{search_console.DOMAIN_PREFIX}{domain}", value)

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        self._check(account, resource, search_console.PAGES, window)
        final = [d for d in _days(window) if d <= self._today() - timedelta(SEARCH_LAG_DAYS)]
        domain, _ = _split(account.account_ref)
        property_rows = [
            {
                "keys": [d.isoformat()],
                "clicks": 40 + int(_unit(domain, d.isoformat(), "c") * 200),
                "impressions": 4_000 + int(_unit(domain, d.isoformat(), "i") * 8_000),
                "ctr": 0.02,
                "position": 12.5,
            }
            for d in final
        ]
        pages = []
        for value in dict.fromkeys(account.tracked_urls):
            try:
                url = self.page_address(account.account_ref, value)
            except AddressError:
                continue
            rows = []
            for d in final:
                day = d.isoformat()
                if "nodata" in url or _unit(url, day, "listed") < 1 / 7:
                    continue
                impressions = 20 + int(_unit(url, day, "i") * 400)
                clicks = int(impressions * (0.01 + 0.08 * _unit(url, day, "c")))
                position = round(1 + _unit(url, day, "p") * 30, 2)
                rows.append(
                    {
                        "keys": [day],
                        "clicks": clicks,
                        "impressions": impressions,
                        "ctr": clicks / impressions,
                        "position": position,
                    }
                )
            pages.append({"url": url, "response": {"rows": rows}})
        payload = {
            "platform": self.profile.platform,
            "site": f"{search_console.DOMAIN_PREFIX}{domain}",
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "days": {"response": {"rows": property_rows}},
            "pages": pages,
        }
        raw = _canonical(payload)
        return SyncResult(
            raw, "application/json", tuple(search_console.parse(raw, self.profile.channel))
        )


def _report(dims: list[str], metrics: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "dimensionHeaders": [{"name": d} for d in dims],
        "metricHeaders": [{"name": m, "type": "TYPE_INTEGER"} for m in metrics],
        "rows": rows,
        "rowCount": len(rows),
        "metadata": {"currencyCode": "INR", "timeZone": "Asia/Kolkata"},
    }


def _row(dims: list[str], values: list[int]) -> dict[str, Any]:
    return {
        "dimensionValues": [{"value": d} for d in dims],
        "metricValues": [{"value": str(v)} for v in values],
    }


class SimulatedAnalytics(_Twin):
    profile = CapabilityProfile(
        platform="simulated_analytics",
        version="2026-12-14",
        channel="website",
        simulated=True,
        sync_resources=(ga4.PAGES,),
        metrics=("landing_sessions", "landing_key_events"),
        actions=(),
        freshness_sla_hours=48,
        sync_interval_hours=6,
        settlement_days=3,
        page_numbers=PageNumbers(resource=ga4.PAGES),
    )

    def page_address(self, account_ref: str, value: str) -> str:
        return https_url(value)

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        flag = self._check(account, resource, ga4.PAGES, window)
        processed = [d for d in _days(window) if d < self._today()]
        pages = [https_url(u) for u in dict.fromkeys(account.tracked_urls)]
        payload: dict[str, Any] = {
            "platform": self.profile.platform,
            "property": account.account_ref,
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "pages": pages,
            "requests": {},
            "reports": {},
        }
        if pages:
            day_rows = [
                _row([d.strftime("%Y%m%d")], [300 + int(_unit(d.isoformat(), "s") * 900)])
                for d in processed
            ]
            page_rows = []
            for d in processed:
                day = d.isoformat()
                for url in pages:
                    sessions = int(_unit(url, day, "s") * 120)
                    if "nodata" in url or sessions == 0:
                        continue
                    if flag == "thresholded" and sessions < 10:
                        continue
                    key_events = int(sessions * 0.08 * _unit(url, day, "k"))
                    page_rows.append(
                        _row(
                            [d.strftime("%Y%m%d"), host_of(url), path_of(url)],
                            [sessions, key_events],
                        )
                    )
            pages_report = _report(
                ["date", "hostName", "landingPage"], ["sessions", "keyEvents"], page_rows
            )
            if flag == "sampled":
                pages_report["metadata"]["samplingMetadatas"] = [
                    {"samplesReadCount": "1000", "samplingSpaceSize": "100000"}
                ]
            if flag == "thresholded":
                pages_report["metadata"]["subjectToThresholding"] = True
            payload["reports"] = {
                "days": _report(["date"], ["sessions"], day_rows),
                "pages": pages_report,
            }
        raw = _canonical(payload)
        return SyncResult(raw, "application/json", tuple(ga4.parse(raw, self.profile.channel)))
