"""Google Analytics 4 (backlog 2.6.5): a brand's website traffic, read with a Google sign-in.

Read-only. ``accounts`` lists the properties a sign-in can read (Admin API
``accountSummaries``). ``sync`` asks the Data API ``runReport`` for one window, twice: daily
sessions and engaged sessions, and daily sessions by session channel group, from which the
"Organic Search" sessions are taken (``daily_traffic``); ``page_traffic`` reads the sessions
that began on each of the account's tracked pages and their key events (backlog 6.3.2).
Answers are stored unchanged as the raw payload, and every number is parsed from it.
Official documentation and the date it was read are on the profile and in README.md.
"""

import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from pydantic import SecretStr

from mos.connectors.google_api import GoogleApi
from mos.connectors.pages import PAGE_ENTITY, host_of, https_url, path_of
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
    ValueStatus,
    Verification,
)

SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
ACCOUNT_SUMMARIES = "https://analyticsadmin.googleapis.com/v1beta/accountSummaries"
RUN_REPORT = "https://analyticsdata.googleapis.com/v1beta/{property}:runReport"
DOCS = (
    "https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/accountSummaries/list",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/RunReportResponse",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/predefined-reports",
    "https://support.google.com/analytics/answer/11198161",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/FilterExpression",
    "https://developers.google.com/analytics/devguides/reporting/data/v1/changelog",
)
ORGANIC = "Organic Search"
MAX_WINDOW_DAYS = 92
# The API returns at most 250,000 rows; one row per day and channel group stays far below.
ROW_LIMIT = 10_000
MAX_SUMMARY_PAGES = 20
PROPERTY_PREFIX = "properties/"
DAILY = "daily_traffic"
PAGES = "page_traffic"


class GoogleAnalytics:
    profile = CapabilityProfile(
        platform="ga4",
        version="1",
        channel="website",
        simulated=False,
        sync_resources=(DAILY, PAGES),
        metrics=(
            "sessions",
            "engaged_sessions",
            "organic_sessions",
            "landing_sessions",
            "landing_key_events",
        ),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 14),
        # Shared by every worker per property; Data API quotas are per property.
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        # "Data processing can take 24-48 hours. During that time, data in your reports may
        # change." (support.google.com/analytics/answer/11198161, read 2026-12-13): the
        # last three days are read again on every scheduled sync.
        freshness_sla_hours=48,
        sync_interval_hours=6,
        settlement_days=3,
        oauth_provider="google",
        oauth_scopes=(SCOPE,),
        # Two reports per sync, whatever the number of pages.
        page_numbers=PageNumbers(resource=PAGES),
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GoogleApi("Google Analytics", http)

    def page_address(self, account_ref: str, value: str) -> str:
        """Any HTTPS page: a property's streams can cover several hosts, and each page is
        read for its own host."""
        return https_url(value)

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        choices: list[AccountChoice] = []
        params: dict[str, str] = {"pageSize": "200"}
        for _ in range(MAX_SUMMARY_PAGES):
            page = await self._api.get(ACCOUNT_SUMMARIES, access_token, params, "list properties")
            for summary in page.get("accountSummaries", []):
                account_name = str(summary.get("displayName") or summary.get("account") or "")
                for prop in summary.get("propertySummaries", []):
                    ref = str(prop.get("property") or "")
                    if not ref.startswith(PROPERTY_PREFIX):
                        continue
                    choices.append(
                        AccountChoice(
                            ref,
                            str(prop.get("displayName") or ref)[:200],
                            f"Account: {account_name}"[:200],
                        )
                    )
            token = page.get("nextPageToken")
            if not token:
                break
            params = {"pageSize": "200", "pageToken": str(token)}
        return tuple(choices)

    def _token(self, account: Account) -> SecretStr:
        if account.access_token is None:
            raise AuthExpiredError("no Google sign-in was given for this call")
        if not account.account_ref.startswith(PROPERTY_PREFIX):
            raise PermanentError(f"not a Google Analytics property: {account.account_ref!r}")
        return account.access_token

    async def verify_connection(self, account: Account) -> Health:
        try:
            token = self._token(account)
            today = date.today().isoformat()
            await self._api.post(
                RUN_REPORT.format(property=account.account_ref),
                token,
                {
                    "dateRanges": [{"startDate": today, "endDate": today}],
                    "metrics": [{"name": "sessions"}],
                    "limit": 1,
                },
                "check access",
            )
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, "Google Analytics answered for this property")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        token = self._token(account)
        url = RUN_REPORT.format(property=account.account_ref)
        dates = [{"startDate": window.start.isoformat(), "endDate": window.end.isoformat()}]
        if resource == PAGES:
            return await self._pages(account, token, url, window, dates)
        totals_request = {
            "dateRanges": dates,
            "dimensions": [{"name": "date"}],
            "metrics": [{"name": "sessions"}, {"name": "engagedSessions"}],
            # A day Google recorded with no sessions comes back as a zero row.
            "keepEmptyRows": True,
            "limit": ROW_LIMIT,
        }
        channels_request = {
            "dateRanges": dates,
            "dimensions": [{"name": "date"}, {"name": "sessionDefaultChannelGroup"}],
            "metrics": [{"name": "sessions"}],
            "limit": ROW_LIMIT,
        }
        totals = await self._api.post(url, token, totals_request, "daily sessions")
        channels = await self._api.post(url, token, channels_request, "sessions by channel")
        payload = {
            "platform": self.profile.platform,
            "property": account.account_ref,
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "requests": {"totals": totals_request, "channels": channels_request},
            "reports": {"totals": totals, "channels": channels},
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def _pages(
        self,
        account: Account,
        token: SecretStr,
        url: str,
        window: SyncWindow,
        dates: list[dict[str, str]],
    ) -> SyncResult:
        """Two reports: the property's days (one row a day, empty days as zero rows, so a
        day Google has processed is known) and sessions by day, host and landing page for
        the tracked pages' hosts and paths, with their key events."""
        pages = [https_url(u) for u in account.tracked_urls]
        days_request = {
            "dateRanges": dates,
            "dimensions": [{"name": "date"}],
            "metrics": [{"name": "sessions"}],
            "keepEmptyRows": True,
            "limit": ROW_LIMIT,
        }
        payload: dict[str, Any] = {
            "platform": self.profile.platform,
            "property": account.account_ref,
            "resource": PAGES,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "pages": pages,
        }
        if not pages:
            payload |= {"requests": {}, "reports": {}}
        else:
            pages_request = {
                "dateRanges": dates,
                "dimensions": [{"name": "date"}, {"name": "hostName"}, {"name": "landingPage"}],
                "metrics": [{"name": "sessions"}, {"name": "keyEvents"}],
                "dimensionFilter": {
                    "andGroup": {
                        "expressions": [
                            # Host names in any case; page paths are case-sensitive.
                            _in_list("hostName", sorted({host_of(p) for p in pages}), False),
                            _in_list("landingPage", sorted({path_of(p) for p in pages}), True),
                        ]
                    }
                },
                "limit": ROW_LIMIT,
            }
            days = await self._api.post(url, token, days_request, "daily sessions")
            report = await self._api.post(url, token, pages_request, "landing page sessions")
            payload |= {
                "requests": {"days": days_request, "pages": pages_request},
                "reports": {"days": days, "pages": report},
            }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Google Analytics is read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Google Analytics is read-only here")


def _day(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def _in_list(field: str, values: list[str], case_sensitive: bool) -> dict[str, Any]:
    return {
        "filter": {
            "fieldName": field,
            "inListFilter": {"values": values, "caseSensitive": case_sensitive},
        }
    }


def _rows(report: Mapping[str, Any]) -> list[tuple[list[str], dict[str, str]]]:
    """Each row as (dimension values, {metric name: value})."""
    metrics = [h["name"] for h in report.get("metricHeaders", [])]
    returned = len(report.get("rows", []))
    if int(report.get("rowCount", returned)) > returned:
        raise PermanentError("Google Analytics cut the report short; sync a shorter window")
    rows = []
    for row in report.get("rows", []):
        dims = [d.get("value", "") for d in row.get("dimensionValues", [])]
        values = [m.get("value", "") for m in row.get("metricValues", [])]
        rows.append((dims, dict(zip(metrics, values, strict=True))))
    return rows


def _count(value: str) -> int:
    if not value.isdigit():
        raise PermanentError(f"Google Analytics returned a count that is not whole: {value!r}")
    return int(value)


def _meta(report: Mapping[str, Any]) -> Mapping[str, Any]:
    meta = report.get("metadata")
    return meta if isinstance(meta, Mapping) else {}


def _sampled(report: Mapping[str, Any]) -> bool:
    return bool(_meta(report).get("samplingMetadatas"))


def _thresholded(report: Mapping[str, Any]) -> bool:
    return bool(_meta(report).get("subjectToThresholding"))


def parse(raw: bytes, channel: str) -> list[ObservationDraft]:
    """Observations come from the stored payload, never from anywhere else.

    A day with no row in the daily report has no numbers (missing, not zero; withheld when
    Google applied privacy thresholds). Organic sessions are zero on a day that has channel
    rows but none for Organic Search; they have no number when Google folded rows into
    "(other)" (missing), withheld rows under thresholds (withheld), or the day has no
    channel rows (missing). A sampled report is an estimate, so its numbers are stored as
    missing, never as measured."""
    payload = json.loads(raw)
    window = payload["window"]
    start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    if payload.get("resource") == PAGES:
        return _parse_pages(payload, start, end, channel)
    totals = payload["reports"]["totals"]
    channels = payload["reports"]["channels"]

    def draft(metric: str, day: date, value: int | None, absent: ValueStatus) -> ObservationDraft:
        return ObservationDraft(
            metric_key=metric,
            period_start=day,
            period_end=day,
            grain="day",
            value=value,
            value_status="present" if value is not None else absent,
            channel=channel,
        )

    by_day: dict[date, dict[str, str]] = {}
    if not _sampled(totals):
        for dims, values in _rows(totals):
            by_day[_day(dims[0])] = values
    organic: dict[date, int] = {}
    channel_days: set[date] = set()
    if not _sampled(channels):
        for dims, values in _rows(channels):
            day = _day(dims[0])
            channel_days.add(day)
            if dims[1] == ORGANIC:
                organic[day] = organic.get(day, 0) + _count(values["sessions"])
    folded = bool(_meta(channels).get("dataLossFromOtherRow"))
    totals_absent: ValueStatus = "withheld" if _thresholded(totals) else "missing"
    organic_absent: ValueStatus = "withheld" if _thresholded(channels) else "missing"

    drafts: list[ObservationDraft] = []
    day = start
    while day <= end:
        daily = by_day.get(day)
        sessions = _count(daily["sessions"]) if daily else None
        engaged = _count(daily["engagedSessions"]) if daily else None
        if folded or day not in channel_days:
            organic_sessions, absent = None, "missing" if folded else organic_absent
        elif day in organic:
            organic_sessions, absent = organic[day], organic_absent
        else:
            # No Organic Search row: zero, unless thresholds may have removed it.
            organic_sessions = None if organic_absent == "withheld" else 0
            absent = organic_absent
        drafts.append(draft("sessions", day, sessions, totals_absent))
        drafts.append(draft("engaged_sessions", day, engaged, totals_absent))
        drafts.append(draft("organic_sessions", day, organic_sessions, absent))
        day = date.fromordinal(day.toordinal() + 1)
    return drafts


def _whole(value: str) -> int:
    """A count Google may write as a decimal ("3" or "3.0"); a fraction is refused."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise PermanentError(
            f"Google Analytics returned a count that is not a number: {value!r}"
        ) from None
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise PermanentError(f"Google Analytics returned a count that is not whole: {value!r}")
    return int(number)


def _parse_pages(
    payload: dict[str, Any], start: date, end: date, channel: str
) -> list[ObservationDraft]:
    """One observation per tracked page, metric and day (entity ``page``, the page's URL).

    The property's days report has a row for each day Google has processed (an empty day is
    a zero row). On such a day a page with no row had no sessions that began on it: zero.
    A day without a row has no number (missing). A report Google sampled is an estimate, so
    its numbers are missing, never measured; under privacy thresholds the absent ones are
    withheld; when Google folded rows into "(other)" a page's absent day is missing."""
    pages = [str(p) for p in payload["pages"]]
    if not pages:
        return []
    days_report = payload["reports"]["days"]
    report = payload["reports"]["pages"]
    processed: set[date] = set()
    if not _sampled(days_report):
        for dims, _ in _rows(days_report):
            processed.add(_day(dims[0]))
    found: dict[tuple[str, date], tuple[int, int]] = {}
    sampled = _sampled(report)
    if not sampled:
        for dims, row in _rows(report):
            if len(dims) != 3:
                raise PermanentError("Google Analytics returned a row that is not one page and day")
            day = _day(dims[0])
            if not start <= day <= end:
                raise PermanentError(f"Google Analytics returned a day outside the window: {day}")
            page = f"https://{dims[1].lower()}{dims[2]}"
            if (page, day) in found:
                raise PermanentError("Google Analytics returned one page and day twice")
            found[(page, day)] = (_count(row["sessions"]), _whole(row["keyEvents"]))
    folded = bool(_meta(report).get("dataLossFromOtherRow"))
    absent: ValueStatus = "withheld" if _thresholded(report) else "missing"
    drafts: list[ObservationDraft] = []
    for page in pages:
        day = start
        while day <= end:
            entry = found.get((page, day))
            values: tuple[int | None, int | None]
            status: ValueStatus = absent
            if entry is not None:
                values = entry
            elif sampled or folded or day not in processed or absent == "withheld":
                values = (None, None)
                if sampled or folded or day not in processed:
                    status = "missing"
            else:
                values = (0, 0)
            for metric, value in zip(
                ("landing_sessions", "landing_key_events"), values, strict=True
            ):
                drafts.append(
                    ObservationDraft(
                        metric_key=metric,
                        period_start=day,
                        period_end=day,
                        grain="day",
                        value=value,
                        value_status="present" if value is not None else status,
                        channel=channel,
                        entity_type=PAGE_ENTITY,
                        entity_id=page,
                    )
                )
            day = date.fromordinal(day.toordinal() + 1)
    return drafts
