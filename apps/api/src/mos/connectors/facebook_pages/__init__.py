"""Facebook Pages insights (backlog 2.6.5): a brand's Page results, read with a Meta sign-in.

Read-only. ``accounts`` lists the Pages the person can work on (``/me/accounts``). ``sync``
takes the Page's own access token (``/{page-id}?fields=access_token``, read with the
person's token for this call only and never stored), asks ``/{page-id}/insights`` for daily
views, viewers and post engagements, and stores the answer as the raw payload; every number
is parsed from it. Official documentation and the date it was read are on the profile and
in README.md.
"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from pydantic import SecretStr

from mos.connectors.meta_api import DOCS as GRAPH_DOCS
from mos.connectors.meta_api import GraphApi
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
    Verification,
)

SCOPES = ("pages_show_list", "pages_read_engagement", "read_insights")
# Page metric → registry metric. Meta replaced Page "impressions" with "views" (Page
# Insights API updates, 2025-08-15): a view is counted each time content is on screen.
METRICS = {
    "page_media_view": "impressions",
    "page_total_media_view_unique": "reach",
    "page_post_engagements": "engagements",
}
DOCS = (
    "https://developers.facebook.com/docs/graph-api/reference/user/accounts/",
    "https://developers.facebook.com/docs/graph-api/reference/page/",
    "https://developers.facebook.com/docs/graph-api/reference/insights/",
    "https://developers.facebook.com/docs/platforminsights/page",
    "https://developers.facebook.com/docs/graph-api/reference/insights-value/",
    "https://developers.facebook.com/blog/post/2025/08/15/page-insights-api-updates/",
    "https://developers.facebook.com/docs/permissions",
    *GRAPH_DOCS,
)
# "Only 90 days of insights can be viewed at one time when using the since and until
# parameters"; ``until`` is the day after the window, so the window is at most 89 days.
MAX_WINDOW_DAYS = 89
MAX_PAGES = 20


class FacebookPages:
    profile = CapabilityProfile(
        platform="facebook_pages",
        version="1",
        channel="facebook",
        simulated=False,
        sync_resources=("daily_page",),
        metrics=tuple(METRICS.values()),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 13),
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        settlement_days=3,
        oauth_provider="meta",
        oauth_scopes=SCOPES,
        source_kind="meta_insights",
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GraphApi("Facebook", http)

    async def accounts(self, access_token: SecretStr) -> tuple[AccountChoice, ...]:
        choices: list[AccountChoice] = []
        params = {"fields": "id,name,category", "limit": "100"}
        for _ in range(MAX_PAGES):
            page = await self._api.get("me/accounts", access_token, params, "list Pages")
            for entry in page.get("data", []):
                page_id = str(entry.get("id") or "")
                if not page_id.isdigit():
                    continue
                category = str(entry.get("category") or "Page")
                name = str(entry.get("name") or page_id)[:200]
                choices.append(AccountChoice(page_id, name, f"Facebook Page · {category}"[:200]))
            after = page.get("paging", {}).get("cursors", {}).get("after")
            # "Stop paging when the next link no longer appears."
            if not page.get("paging", {}).get("next") or not after:
                break
            params = {**params, "after": str(after)}
        return tuple(choices)

    def _token(self, account: Account) -> SecretStr:
        if account.access_token is None:
            raise AuthExpiredError("no Meta sign-in was given for this call")
        if not account.account_ref.isdigit():
            raise PermanentError(f"not a Facebook Page id: {account.account_ref!r}")
        return account.access_token

    async def _page_token(self, account: Account) -> SecretStr:
        answer = await self._api.get(
            account.account_ref, self._token(account), {"fields": "access_token"}, "Page access"
        )
        token = answer.get("access_token")
        if not isinstance(token, str) or not token:
            # Only returned to people with a role on the Page.
            raise AuthExpiredError("this sign-in no longer has a role on the Page")
        return SecretStr(token)

    async def verify_connection(self, account: Account) -> Health:
        try:
            await self._page_token(account)
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        return Health(True, "Meta answered for this Page")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        page_token = await self._page_token(account)
        # "the first end_time value will be the date specified by since plus 1 so that it
        # includes the since date data": until is the day after the window.
        request = {
            "metric": ",".join(METRICS),
            "period": "day",
            "since": window.start.isoformat(),
            "until": (window.end + timedelta(days=1)).isoformat(),
        }
        answer = await self._api.get(
            f"{account.account_ref}/insights", page_token, request, "Page insights"
        )
        # Paging links carry the access token, so they are not kept.
        response = {k: v for k, v in answer.items() if k != "paging"}
        payload = {
            "platform": self.profile.platform,
            "page": account.account_ref,
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "request": request,
            "response": response,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if page_token.get_secret_value() in raw.decode():
            raise PermanentError("the Page answer contained its access token; nothing was kept")
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Facebook Page insights are read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Facebook Page insights are read-only here")


def _day(end_time: Any) -> date:
    """A daily value's ``end_time`` is the end of the day it covers (the first value of a
    query is ``since`` plus one), so the day is the date before it."""
    try:
        moment = datetime.fromisoformat(str(end_time).replace("+0000", "+00:00"))
    except ValueError:
        raise PermanentError(f"Meta returned an unreadable end_time: {end_time!r}") from None
    return moment.astimezone(UTC).date() - timedelta(days=1)


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PermanentError(f"Meta returned a value that is not a whole count: {value!r}")
    return value


def parse(raw: bytes, channel: str) -> list[ObservationDraft]:
    """Observations come from the stored payload, never from anywhere else.

    A day the answer has no value for has no number (missing, not zero)."""
    payload = json.loads(raw)
    window = payload["window"]
    start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    found: dict[tuple[str, date], int] = {}
    for result in payload["response"].get("data", []):
        metric = METRICS.get(str(result.get("name")))
        if metric is None:
            continue
        if result.get("period") != "day":
            raise PermanentError(f"Meta returned {result.get('period')!r} values, not daily")
        for value in result.get("values", []):
            day = _day(value.get("end_time"))
            if not start <= day <= end:
                continue
            found[(metric, day)] = _count(value.get("value"))

    drafts: list[ObservationDraft] = []
    day = start
    while day <= end:
        for metric in METRICS.values():
            number = found.get((metric, day))
            drafts.append(
                ObservationDraft(
                    metric_key=metric,
                    period_start=day,
                    period_end=day,
                    grain="day",
                    value=number,
                    value_status="present" if number is not None else "missing",
                    channel=channel,
                )
            )
        day += timedelta(days=1)
    return drafts
