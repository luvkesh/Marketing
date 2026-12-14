"""Google Search Console (backlog 2.6.5): organic search results, read with a Google sign-in.

Read-only. ``accounts`` lists the Search Console properties a sign-in can read
(``sites.list``). ``sync`` asks ``searchAnalytics.query`` for final data only and stores
the answers unchanged as the raw payload; clicks, impressions and impression-weighted
position are parsed from it. ``daily_search`` reads the window grouped by date (backlog
2.6.5); ``search_queries`` reads each day of it grouped by query, the top queries by clicks
(backlog 3.1.6). Official documentation and the date it was read are on the profile and in
README.md.
"""

import json
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from mos.connectors.google_api import GoogleApi
from mos.connectors.ratelimit import BucketSpec
from mos.connectors.sdk import (
    Account,
    AccountChoice,
    ApprovedAction,
    AuthExpiredError,
    CapabilityProfile,
    ExecutionResult,
    Health,
    ObservationDraft,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TokenProver,
    TransientError,
    Verification,
)

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
SITES = "https://www.googleapis.com/webmasters/v3/sites"
QUERY = "https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"
DOCS = (
    "https://developers.google.com/webmaster-tools/v1/sites/list",
    "https://developers.google.com/webmaster-tools/v1/sites",
    "https://developers.google.com/webmaster-tools/v1/searchanalytics/query",
    "https://developers.google.com/webmaster-tools/limits",
    "https://developers.google.com/webmaster-tools/v1/how-tos/search_analytics",
    "https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data",
)
DAILY = "daily_search"
QUERIES = "search_queries"
QUERY_ENTITY = "search_query"
MAX_WINDOW_DAYS = 92
# One row per day: far below the 25,000 rows one query may return.
ROW_LIMIT = 1_000
# Queries: one call per day, so the cut is the day's top queries by clicks. Grouping by query
# is one of the costlier reads (limits page), and one day is the cheapest date range.
QUERY_ROW_LIMIT = 1_000
# The longest query stored as an entity reference; a longer one is left out, not cut.
MAX_QUERY = 200
MAX_REF = 200
# Owners and full or restricted users can read Search Analytics; an unverified user cannot.
READABLE = {
    "siteOwner": "Owner",
    "siteFullUser": "Full user",
    "siteRestrictedUser": "Restricted user",
}
# "If you exceed the short-term quota, wait 15 minutes" (limits page).
LOAD_QUOTA_WAIT_SECONDS = 15 * 60
POSITION_PLACES = Decimal("0.000001")


def _label(site: str) -> str:
    if site.startswith("sc-domain:"):
        return f"{site.removeprefix('sc-domain:')} (domain)"
    return site


class SearchConsole:
    profile = CapabilityProfile(
        platform="search_console",
        version="1",
        channel="organic_search",
        simulated=False,
        sync_resources=(DAILY, QUERIES),
        metrics=(
            "clicks",
            "impressions",
            "position_impressions",
            "query_clicks",
            "query_impressions",
            "query_position_impressions",
        ),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 14),
        # Per-site limit is 1,200 queries a minute; a daily_search sync makes one query and a
        # search_queries sync one a day (five on a scheduled sync, at most 92 on a backfill).
        rate_limit=BucketSpec(capacity=10, refill_per_second=1.0),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        # Only final data is read, and Google finalizes days after a delay: the last five
        # complete days are read again on every scheduled sync.
        settlement_days=4,
        oauth_provider="google",
        oauth_scopes=(SCOPE,),
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GoogleApi("Search Console", http, retry_seconds=LOAD_QUOTA_WAIT_SECONDS)

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        answer = await self._api.get(SITES, access_token, None, "list sites")
        choices: list[AccountChoice] = []
        for entry in answer.get("siteEntry", []):
            site = str(entry.get("siteUrl") or "")
            level = READABLE.get(str(entry.get("permissionLevel") or ""))
            if not site or len(site) > MAX_REF or level is None:
                continue
            choices.append(AccountChoice(site, _label(site), f"Permission: {level}"))
        return tuple(sorted(choices, key=lambda c: c.account_ref))

    def _token(self, account: Account) -> SecretStr:
        if account.access_token is None:
            raise AuthExpiredError("no Google sign-in was given for this call")
        return account.access_token

    def _url(self, account: Account) -> str:
        return QUERY.format(site=quote(account.account_ref, safe=""))

    async def verify_connection(self, account: Account) -> Health:
        try:
            today = date.today().isoformat()
            await self._api.post(
                self._url(account),
                self._token(account),
                {"startDate": today, "endDate": today, "rowLimit": 1},
                "check access",
            )
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, "Search Console answered for this property")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        token = self._token(account)
        payload: dict[str, Any] = {
            "platform": self.profile.platform,
            "site": account.account_ref,
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
        }
        if resource == DAILY:
            request = {
                "startDate": window.start.isoformat(),
                "endDate": window.end.isoformat(),
                "dimensions": ["date"],
                "type": "web",
                "dataState": "final",
                "rowLimit": ROW_LIMIT,
            }
            answer = await self._api.post(
                self._url(account), token, request, "daily search results"
            )
            payload |= {"request": request, "response": answer}
        else:
            days = []
            for day in _days(window.start, window.end):
                request = {
                    "startDate": day.isoformat(),
                    "endDate": day.isoformat(),
                    "dimensions": ["query"],
                    "type": "web",
                    "dataState": "final",
                    "rowLimit": QUERY_ROW_LIMIT,
                }
                answer = await self._api.post(self._url(account), token, request, "search queries")
                days.append({"date": day.isoformat(), "request": request, "response": answer})
            payload["days"] = days
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Search Console is read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Search Console is read-only here")


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PermanentError(f"Search Console returned a count that is not a number: {value!r}")
    if value < 0 or not float(value).is_integer():
        raise PermanentError(f"Search Console returned a count that is not whole: {value!r}")
    return int(value)


def _position(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 1:
        raise PermanentError(f"Search Console returned an invalid position: {value!r}")
    # repr keeps the double exactly as JSON gave it, rather than its binary expansion.
    return Decimal(repr(float(value)))


def _days(start: date, end: date) -> list[date]:
    return [date.fromordinal(n) for n in range(start.toordinal(), end.toordinal() + 1)]


def _weighted(position: Any, impressions: int) -> Decimal:
    if not impressions:
        return Decimal(0)
    return (_position(position) * impressions).quantize(POSITION_PLACES)


def parse(raw: bytes, channel: str) -> list[ObservationDraft]:
    """Observations come from the stored payload, never from anywhere else."""
    payload = json.loads(raw)
    window = payload["window"]
    start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    if payload.get("resource") == QUERIES:
        return _parse_queries(payload, start, end, channel)
    return _parse_daily(payload, start, end, channel)


def _parse_daily(
    payload: dict[str, Any], start: date, end: date, channel: str
) -> list[ObservationDraft]:
    """Google omits days without data, and the query asks for final data only, so a day with
    no row has no number (missing, not zero): it may have had no impressions, or not be
    final yet. ``position_impressions`` is the day's average position times its
    impressions, so positions combine across days and properties weighted by impressions
    (KPI avg_search_position)."""
    rows: dict[date, dict[str, Any]] = {}
    for row in payload["response"].get("rows", []):
        keys = row.get("keys") or []
        if len(keys) != 1:
            raise PermanentError("Search Console returned a row that is not one day")
        day = date.fromisoformat(str(keys[0]))
        if not start <= day <= end:
            raise PermanentError(f"Search Console returned a day outside the window: {day}")
        rows[day] = row

    def draft(metric: str, day: date, value: int | Decimal | None) -> ObservationDraft:
        return ObservationDraft(
            metric_key=metric,
            period_start=day,
            period_end=day,
            grain="day",
            value=value,
            value_status="present" if value is not None else "missing",
            channel=channel,
        )

    drafts: list[ObservationDraft] = []
    for day in _days(start, end):
        row = rows.get(day)
        clicks = impressions = None
        weighted: Decimal | None = None
        if row is not None:
            clicks = _count(row.get("clicks"))
            impressions = _count(row.get("impressions"))
            weighted = _weighted(row.get("position"), impressions)
        drafts.append(draft("clicks", day, clicks))
        drafts.append(draft("impressions", day, impressions))
        drafts.append(draft("position_impressions", day, weighted))
    return drafts


def _parse_queries(
    payload: dict[str, Any], start: date, end: date, channel: str
) -> list[ObservationDraft]:
    """One observation per listed query and day (entity ``search_query``, the query text).

    Only the queries Google lists are counted: the day's top queries by clicks, without
    anonymized queries, and grouping by query may drop rows (Search Analytics guide), so the
    totals are lower than the day's ``clicks`` and ``impressions`` and are never added to
    them. A query that is not listed on a day has no number for it (missing, not zero), so
    no observation is written. Queries longer than 200 characters are left out."""
    expected = {d.isoformat() for d in _days(start, end)}
    seen: set[str] = set()
    drafts: list[ObservationDraft] = []
    for entry in payload["days"]:
        when = str(entry.get("date"))
        if when not in expected:
            raise PermanentError(f"Search Console returned a day outside the window: {when}")
        if when in seen:
            raise PermanentError(f"Search Console returned one day twice: {when}")
        seen.add(when)
        day = date.fromisoformat(when)
        queries: set[str] = set()
        for row in entry["response"].get("rows", []):
            keys = row.get("keys") or []
            if len(keys) != 1 or not isinstance(keys[0], str):
                raise PermanentError("Search Console returned a row that is not one query")
            query = keys[0]
            if not query.strip() or len(query) > MAX_QUERY:
                continue
            if query in queries:
                raise PermanentError(f"Search Console returned one query twice on {when}")
            queries.add(query)
            clicks = _count(row.get("clicks"))
            impressions = _count(row.get("impressions"))
            for metric, value in (
                ("query_clicks", clicks),
                ("query_impressions", impressions),
                ("query_position_impressions", _weighted(row.get("position"), impressions)),
            ):
                drafts.append(
                    ObservationDraft(
                        metric_key=metric,
                        period_start=day,
                        period_end=day,
                        grain="day",
                        value=value,
                        channel=channel,
                        entity_type=QUERY_ENTITY,
                        entity_id=query,
                    )
                )
    if seen != expected:
        raise PermanentError("Search Console answers are missing for some days of the window")
    return drafts
