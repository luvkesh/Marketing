"""Google Search Console (backlog 2.6.5): organic search results, read with a Google sign-in.

Read-only. ``accounts`` lists the Search Console properties a sign-in can read
(``sites.list``). ``sync`` asks ``searchAnalytics.query`` for final data only and stores
the answers unchanged as the raw payload; clicks, impressions and impression-weighted
position are parsed from it. ``daily_search`` reads the window grouped by date (backlog
2.6.5); ``search_queries`` reads each day of it grouped by query, the top queries by clicks
(backlog 3.1.6); ``page_search`` reads each of the account's tracked pages grouped by date
(backlog 6.3.2); ``search_query_pages`` reads each day grouped by query and page, the top
pairs by clicks (backlog 6.10.3). Official documentation and the date it was read are on
the profile and in README.md.

One action (backlog 6.9.4): ``website.sitemap_submit`` resubmits the site's sitemap after a
new page went live (``sitemaps.submit``, a PUT with no body), verified by ``sitemaps.get``
showing it submitted since the send. It needs the ``webmasters`` scope; a sign-in that
granted only ``webmasters.readonly`` is refused by Google (403) and is signed in again.
"""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from mos.connectors.google_api import GoogleApi
from mos.connectors.pages import PAGE_ENTITY, AddressError, host_of, https_url, in_domain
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
    PageNumbers,
    PermanentError,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TokenProver,
    TransientError,
    Verification,
)

# Reading needs webmasters.readonly; resubmitting a sitemap needs webmasters (6.9.4).
SCOPE = "https://www.googleapis.com/auth/webmasters"
SITES = "https://www.googleapis.com/webmasters/v3/sites"
QUERY = "https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"
SITEMAP = "https://www.googleapis.com/webmasters/v3/sites/{site}/sitemaps/{feedpath}"
SUBMIT = "website.sitemap_submit"
DOCS = (
    "https://developers.google.com/webmaster-tools/v1/sites/list",
    "https://developers.google.com/webmaster-tools/v1/sites",
    "https://developers.google.com/webmaster-tools/v1/searchanalytics/query",
    "https://developers.google.com/webmaster-tools/limits",
    "https://developers.google.com/webmaster-tools/v1/how-tos/search_analytics",
    "https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data",
    "https://developers.google.com/webmaster-tools/v1/sitemaps",
    "https://developers.google.com/webmaster-tools/v1/sitemaps/submit",
    "https://developers.google.com/webmaster-tools/v1/sitemaps/get",
)
DAILY = "daily_search"
QUERIES = "search_queries"
PAGES = "page_search"
QUERY_PAGES = "search_query_pages"
QUERY_PAGE_ENTITY = "search_query_page"
DOMAIN_PREFIX = "sc-domain:"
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
    if site.startswith(DOMAIN_PREFIX):
        return f"{site.removeprefix(DOMAIN_PREFIX)} (domain)"
    return site


def property_page(site: str, value: str) -> str:
    """A page of the Search Console property ``site``: on the domain or one of its
    subdomains for a domain property (``sc-domain:example.com``), under the prefix for a
    URL-prefix property (``https://www.example.com/``). A path is a page of the prefix's
    host. HTTPS only: an ``http://`` property's pages are not read."""
    if site.startswith(DOMAIN_PREFIX):
        domain = site.removeprefix(DOMAIN_PREFIX)
        url = https_url(value)
        if not in_domain(host_of(url), domain):
            raise AddressError(f"that page is not on {domain}")
        return url
    if not site.startswith("https://"):
        raise AddressError("pages of this property are not read over HTTPS")
    url = https_url(value, origin=f"https://{host_of(https_url(site))}")
    if not url.startswith(site if site.endswith("/") else site + "/") and url != site:
        raise AddressError(f"that page is not under {site}")
    return url


class SearchConsole:
    profile = CapabilityProfile(
        platform="search_console",
        version="1",
        channel="organic_search",
        simulated=False,
        sync_resources=(DAILY, QUERIES, PAGES, QUERY_PAGES),
        metrics=(
            "clicks",
            "impressions",
            "position_impressions",
            "query_clicks",
            "query_impressions",
            "query_position_impressions",
            "page_clicks",
            "page_impressions",
            "page_position_impressions",
            "query_page_clicks",
            "query_page_impressions",
            "query_page_position_impressions",
        ),
        actions=(SUBMIT,),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 17),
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
        # One query for the property's days and one per page on each sync.
        page_numbers=PageNumbers(resource=PAGES),
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GoogleApi("Search Console", http, retry_seconds=LOAD_QUOTA_WAIT_SECONDS)

    def page_address(self, account_ref: str, value: str) -> str:
        return property_page(account_ref, value)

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
        elif resource == PAGES:
            payload |= await self._pages(account, token, window)
        else:
            dimensions = ["query"] if resource == QUERIES else ["query", "page"]
            days = []
            for day in _days(window.start, window.end):
                asked: dict[str, Any] = {
                    "startDate": day.isoformat(),
                    "endDate": day.isoformat(),
                    "dimensions": dimensions,
                    "type": "web",
                    "dataState": "final",
                    "rowLimit": QUERY_ROW_LIMIT,
                }
                if resource == QUERY_PAGES:
                    # "If you filter or group by page, choose auto" (searchanalytics.query).
                    asked["aggregationType"] = "auto"
                answer = await self._api.post(self._url(account), token, asked, "search queries")
                days.append({"date": day.isoformat(), "request": asked, "response": answer})
            payload["days"] = days
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def _pages(
        self, account: Account, token: SecretStr, window: SyncWindow
    ) -> dict[str, Any]:
        """The property's days (which days have final data) and each tracked page by date,
        filtered to that page (``equals`` is case-sensitive for pages)."""
        days_request = {
            "startDate": window.start.isoformat(),
            "endDate": window.end.isoformat(),
            "dimensions": ["date"],
            "type": "web",
            "dataState": "final",
            "rowLimit": ROW_LIMIT,
        }
        days = await self._api.post(self._url(account), token, days_request, "daily search results")
        pages = []
        for url in account.tracked_urls:
            try:
                page = property_page(account.account_ref, url)
            except AddressError:
                continue
            request = days_request | {
                "dimensionFilterGroups": [
                    {
                        "groupType": "and",
                        "filters": [
                            {"dimension": "page", "operator": "equals", "expression": page}
                        ],
                    }
                ],
                # "If you filter or group by page, choose auto" (searchanalytics.query).
                "aggregationType": "auto",
            }
            answer = await self._api.post(self._url(account), token, request, "page results")
            pages.append({"url": page, "request": request, "response": answer})
        return {"days": {"request": days_request, "response": days}, "pages": pages}

    def _sitemap_url(self, account: Account, action: ApprovedAction) -> tuple[str, str]:
        feedpath = sitemap_of(account.account_ref, action)
        site = quote(account.account_ref, safe="")
        return feedpath, SITEMAP.format(site=site, feedpath=quote(feedpath, safe=""))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type != SUBMIT:
            raise PermanentError(f"Search Console does not do {action.action_type}")
        feedpath, url = self._sitemap_url(account, action)
        await self._api.put(url, self._token(account), "submit sitemap")
        raw = json.dumps({"submitted": feedpath, "site": account.account_ref}).encode()
        return ExecutionResult("succeeded", feedpath, raw)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if result.status != "succeeded":
            return Verification(False, f"execution {result.status}")
        feedpath, url = self._sitemap_url(account, action)
        try:
            answer = await self._api.get(url, self._token(account), None, "read sitemap")
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Verification(False, f"the sitemap could not be read back ({str(exc)[:200]})")
        return submitted_since(answer, feedpath, action)


def sitemap_of(site: str, action: ApprovedAction) -> str:
    """The sitemap a ``website.sitemap_submit`` names: an HTTPS address that is a page of
    the property ``site``."""
    value = action.payload.get("sitemap_url")
    if not isinstance(value, str):
        raise PermanentError("name the sitemap to submit")
    try:
        return property_page(site, value)
    except AddressError as exc:
        raise PermanentError(f"that sitemap is not on this property: {exc}") from None


def submitted_since(answer: Any, feedpath: str, action: ApprovedAction) -> Verification:
    """Verified when Google's Sitemaps resource names the sitemap and was submitted no
    earlier than a day before the send's ``submitted_after`` (RFC 3339)."""
    if not isinstance(answer, dict) or str(answer.get("path", "")) != feedpath:
        return Verification(False, "Search Console does not list this sitemap")
    try:
        when = datetime.fromisoformat(str(answer.get("lastSubmitted", "")).replace("Z", "+00:00"))
        after = datetime.fromisoformat(str(action.payload.get("submitted_after", "")))
    except ValueError:
        return Verification(False, "Search Console gave no time the sitemap was submitted")
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    if after.tzinfo is None:
        after = after.replace(tzinfo=UTC)
    if when < after - timedelta(days=1):
        return Verification(False, f"Search Console last had it submitted {when.isoformat()}")
    pending = " (not processed yet)" if answer.get("isPending") else ""
    return Verification(
        True, f"Search Console has the sitemap submitted at {when.isoformat()}{pending}"
    )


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
    if payload.get("resource") == PAGES:
        return _parse_pages(payload, start, end, channel)
    if payload.get("resource") == QUERY_PAGES:
        return _parse_query_pages(payload, start, end, channel)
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


def _by_day(response: dict[str, Any], start: date, end: date) -> dict[date, dict[str, Any]]:
    rows: dict[date, dict[str, Any]] = {}
    for row in response.get("rows", []):
        keys = row.get("keys") or []
        if len(keys) != 1:
            raise PermanentError("Search Console returned a row that is not one day")
        day = date.fromisoformat(str(keys[0]))
        if not start <= day <= end:
            raise PermanentError(f"Search Console returned a day outside the window: {day}")
        if day in rows:
            raise PermanentError(f"Search Console returned one day twice: {day}")
        rows[day] = row
    return rows


def _parse_pages(
    payload: dict[str, Any], start: date, end: date, channel: str
) -> list[ObservationDraft]:
    """One observation per tracked page, metric and day (entity ``page``, the page's URL).

    Google lists a page's day only when the page had impressions. A day the property has
    final data for and the page has no row is therefore a zero for the page; a day the
    property has no row for has no number (missing, not zero: it may not be final yet).
    Pages are counted by page, as Google aggregates them when a query is filtered by page,
    so their totals are not the property's and use their own metric keys."""
    final = set(_by_day(payload["days"]["response"], start, end))
    drafts: list[ObservationDraft] = []
    seen: set[str] = set()
    for page in payload["pages"]:
        url = str(page["url"])
        if url in seen:
            raise PermanentError(f"Search Console answers name one page twice: {url}")
        seen.add(url)
        rows = _by_day(page["response"], start, end)
        if not set(rows) <= final:
            raise PermanentError("Search Console returned a page's day the property does not have")
        for day in _days(start, end):
            row = rows.get(day)
            clicks = impressions = None
            weighted: Decimal | None = None
            if row is not None:
                clicks = _count(row.get("clicks"))
                impressions = _count(row.get("impressions"))
                weighted = _weighted(row.get("position"), impressions)
            elif day in final:
                clicks, impressions, weighted = 0, 0, Decimal(0)
            for metric, value in (
                ("page_clicks", clicks),
                ("page_impressions", impressions),
                ("page_position_impressions", weighted),
            ):
                drafts.append(
                    ObservationDraft(
                        metric_key=metric,
                        period_start=day,
                        period_end=day,
                        grain="day",
                        value=value,
                        value_status="present" if value is not None else "missing",
                        channel=channel,
                        entity_type=PAGE_ENTITY,
                        entity_id=url,
                    )
                )
    return drafts


def query_page_ref(query: str, page: str) -> str:
    """The entity reference of a query and page pair: the SHA-256 of both (a pair is longer
    than the store's 200-character references); the texts are the row's dimensions."""
    return hashlib.sha256(f"{query}\n{page}".encode()).hexdigest()


def _parse_query_pages(
    payload: dict[str, Any], start: date, end: date, channel: str
) -> list[ObservationDraft]:
    """One observation per listed query and page pair and day (entity ``search_query_page``,
    ``query_page_ref``; dimensions ``query`` and ``page``).

    As for queries alone, only the pairs Google lists are counted: the day's top 1,000 pairs
    by clicks, without anonymized queries, and Google may drop rows when grouping by query
    and page ("Getting all your data"). A pair not listed on a day has no number for it
    (missing, not zero), so no observation is written. Queries longer than 200 characters
    and blank ones are left out."""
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
        pairs: set[tuple[str, str]] = set()
        for row in entry["response"].get("rows", []):
            keys = row.get("keys") or []
            if len(keys) != 2 or not all(isinstance(k, str) for k in keys):
                raise PermanentError("Search Console returned a row that is not a query and page")
            query, page = keys
            if not query.strip() or len(query) > MAX_QUERY or not page:
                continue
            if (query, page) in pairs:
                raise PermanentError(f"Search Console returned one query and page twice on {when}")
            pairs.add((query, page))
            clicks = _count(row.get("clicks"))
            impressions = _count(row.get("impressions"))
            for metric, value in (
                ("query_page_clicks", clicks),
                ("query_page_impressions", impressions),
                ("query_page_position_impressions", _weighted(row.get("position"), impressions)),
            ):
                drafts.append(
                    ObservationDraft(
                        metric_key=metric,
                        period_start=day,
                        period_end=day,
                        grain="day",
                        value=value,
                        channel=channel,
                        entity_type=QUERY_PAGE_ENTITY,
                        entity_id=query_page_ref(query, page),
                        dimensions={"query": query, "page": page},
                    )
                )
    if seen != expected:
        raise PermanentError("Search Console answers are missing for some days of the window")
    return drafts
