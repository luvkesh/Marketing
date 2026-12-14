"""Google Analytics 4 (backlog 2.6.5): a brand's website traffic, read with a Google sign-in.

Read-only. ``accounts`` lists the properties a sign-in can read (Admin API
``accountSummaries``). ``sync`` asks the Data API ``runReport`` for one window, twice: daily
sessions and engaged sessions, and daily sessions by session channel group, from which the
"Organic Search" sessions are taken. Both answers are stored unchanged as the raw payload,
and every number is parsed from it. Official documentation and the date it was read are on
the profile and in README.md.
"""

import json
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import httpx
from pydantic import SecretStr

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
)
ORGANIC = "Organic Search"
MAX_WINDOW_DAYS = 92
# The API returns at most 250,000 rows; one row per day and channel group stays far below.
ROW_LIMIT = 10_000
MAX_SUMMARY_PAGES = 20
PROPERTY_PREFIX = "properties/"


def _headers(token: SecretStr) -> dict[str, str]:
    return {"Authorization": f"Bearer {token.get_secret_value()}", "Accept": "application/json"}


def _raise_for(response: httpx.Response, what: str) -> None:
    """Google API errors, mapped to the connector error types. Never echoes the token."""
    status = response.status_code
    if status == 200:
        return
    try:
        error = response.json().get("error", {})
        reason = str(error.get("status") or status)
    except (ValueError, AttributeError):
        reason = str(status)
    if status == 401:
        raise AuthExpiredError(f"Google no longer accepts this sign-in ({what})")
    if status == 403:
        # Access to the property was removed, or the API is off for the client's project:
        # either way a person has to act, so the account is flagged for reconnection.
        raise AuthExpiredError(f"Google refused access ({what}: {reason})")
    if status == 429:
        retry = response.headers.get("Retry-After", "")
        raise RateLimitedError(float(retry) if retry.isdigit() else 60.0)
    if status >= 500:
        raise TransientError(f"Google Analytics is unavailable ({what}: {status})")
    raise PermanentError(f"Google Analytics refused the request ({what}: {reason})")


class GoogleAnalytics:
    profile = CapabilityProfile(
        platform="ga4",
        version="1",
        channel="website",
        simulated=False,
        sync_resources=("daily_traffic",),
        metrics=("sessions", "engaged_sessions", "organic_sessions"),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 13),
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
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._http = http

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        return self._http

    async def _get(self, url: str, token: SecretStr, params: Mapping[str, str]) -> Any:
        try:
            response = await self.http.get(url, params=params, headers=_headers(token))
        except httpx.HTTPError as exc:
            raise TransientError("Google Analytics could not be reached") from exc
        _raise_for(response, "list properties")
        return response.json()

    async def _post(self, url: str, token: SecretStr, body: Mapping[str, Any], what: str) -> Any:
        try:
            response = await self.http.post(url, json=body, headers=_headers(token))
        except httpx.HTTPError as exc:
            raise TransientError("Google Analytics could not be reached") from exc
        _raise_for(response, what)
        return response.json()

    async def accounts(self, access_token: SecretStr) -> tuple[AccountChoice, ...]:
        choices: list[AccountChoice] = []
        params: dict[str, str] = {"pageSize": "200"}
        for _ in range(MAX_SUMMARY_PAGES):
            page = await self._get(ACCOUNT_SUMMARIES, access_token, params)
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
            await self._post(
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
        totals = await self._post(url, token, totals_request, "daily sessions")
        channels = await self._post(url, token, channels_request, "sessions by channel")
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

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Google Analytics is read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Google Analytics is read-only here")


def _day(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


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
