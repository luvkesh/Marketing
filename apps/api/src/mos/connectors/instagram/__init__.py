"""Instagram account insights (backlog 2.6.5): a brand's Instagram professional account,
read with a Meta sign-in (Instagram API with Facebook Login), and the sounds trending on
Instagram for its Reels.

Read-only. ``accounts`` lists the Instagram professional accounts linked to the Pages the
person can work on (``/me/accounts`` with each Page's ``instagram_business_account``).
``sync`` asks ``/{ig-user-id}/insights`` for the account's daily reach as a time series,
with the person's token for this call only, and stores the answer as the raw payload; every
number is parsed from it. ``trending_audio`` asks ``/ig_audio`` (no search words: what is
trending) for the music Instagram offers its Reels; it gives no numbers, and the video maker
reads the sounds from the stored payload (``sounds``). A sound is never copied into our own
file: Instagram's licence covers it inside Instagram only, so its download link is not kept.
When the sign-in lacks the permission, the payload says so and the insights still sync.
Official documentation and the date it was read are on the profile
and in README.md.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import httpx
from pydantic import SecretStr

from mos.connectors.meta_api import DOCS as GRAPH_DOCS
from mos.connectors.meta_api import MAX_PAGES, GraphApi, insights_count, insights_day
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

# instagram_content_publish: the Audio API needs it next to instagram_basic (2026-12-22).
SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_insights",
    "pages_show_list",
    "pages_read_engagement",
)
# Account metric → registry metric. Only ``reach`` is offered as a daily time series; the
# interaction metrics are documented as totals over a range only (see README.md).
METRICS = {"reach": "reach"}
DAILY = "daily_account"
TRENDING_AUDIO = "trending_audio"
AUDIO_DOCS = "https://developers.facebook.com/docs/instagram-platform/content-publishing/audio-api"
# What is kept of each sound; download_url is left out (see the module's note).
AUDIO_FIELDS = (
    "audio_id",
    "title",
    "display_artist",
    "duration_in_ms",
    "cover_artwork_thumbnail_uri",
    "on_platform_audio_preview_link",
    "is_ads_eligible",
    "audio_type",
)
MAX_SOUNDS = 50
DOCS = (
    "https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login",
    "https://developers.facebook.com/docs/instagram-platform/insights",
    "https://developers.facebook.com/docs/instagram-platform/api-reference/instagram-user/insights",
    "https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/page",
    "https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user",
    "https://developers.facebook.com/docs/graph-api/reference/user/accounts/",
    "https://developers.facebook.com/docs/graph-api/guides/field-expansion",
    "https://developers.facebook.com/docs/permissions",
    AUDIO_DOCS,
    *GRAPH_DOCS,
)
# The reference states no longest range for ``since``/``until``; a sync asks for at most
# 30 days (our own limit), so a longer history is read in several syncs.
MAX_WINDOW_DAYS = 30
ACCOUNT_FIELDS = "id,name,instagram_business_account{id,username,name}"


def _midnight(day: date) -> int:
    """``since`` and ``until`` are Unix timestamps; days are asked for from UTC midnight."""
    return int(datetime.combine(day, time(), UTC).timestamp())


class Instagram:
    profile = CapabilityProfile(
        platform="instagram",
        version="1",
        channel="instagram",
        simulated=False,
        sync_resources=(DAILY, TRENDING_AUDIO),
        metrics=tuple(METRICS.values()),
        actions=(),
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 22),
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        # "Data used to calculate metrics may be delayed up to 48 hours."
        settlement_days=3,
        oauth_provider="meta",
        oauth_scopes=SCOPES,
        source_kind="meta_insights",
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GraphApi("Instagram", http)

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        choices: dict[str, AccountChoice] = {}
        params = {"fields": ACCOUNT_FIELDS, "limit": "100"}
        for _ in range(MAX_PAGES):
            page = await self._api.get("me/accounts", access_token, params, "list accounts", prove)
            for entry in page.get("data", []):
                linked = entry.get("instagram_business_account")
                if not isinstance(linked, dict):
                    continue  # a Page without an Instagram professional account
                ig_id = str(linked.get("id") or "")
                if not ig_id.isdigit() or ig_id in choices:
                    continue
                username = linked.get("username")
                name = f"@{username}" if username else str(linked.get("name") or ig_id)
                page_name = str(entry.get("name") or entry.get("id") or "a Page")
                choices[ig_id] = AccountChoice(
                    ig_id, name[:200], f"Instagram account · linked to {page_name}"[:200]
                )
            after = page.get("paging", {}).get("cursors", {}).get("after")
            if not page.get("paging", {}).get("next") or not after:
                break
            params = {**params, "after": str(after)}
        return tuple(choices.values())

    def _token(self, account: Account) -> SecretStr:
        if account.access_token is None:
            raise AuthExpiredError("no Meta sign-in was given for this call")
        if not account.account_ref.isdigit():
            raise PermanentError(f"not an Instagram account id: {account.account_ref!r}")
        return account.access_token

    async def verify_connection(self, account: Account) -> Health:
        try:
            answer = await self._api.get(
                account.account_ref,
                self._token(account),
                {"fields": "id"},
                "account",
                account.prove,
            )
        except (AuthExpiredError, PermanentError, TransientError, RateLimitedError) as exc:
            return Health(False, str(exc)[:300])
        if str(answer.get("id")) != account.account_ref:
            return Health(False, "Meta answered for another account")
        return Health(True, "Meta answered for this Instagram account")

    async def sync(self, account: Account, resource: str, window: SyncWindow) -> SyncResult:
        if resource not in self.profile.sync_resources:
            raise PermanentError(f"unknown resource {resource!r}")
        if resource == TRENDING_AUDIO:
            return await self._trending(account, window)
        if window.days > MAX_WINDOW_DAYS:
            raise PermanentError(f"at most {MAX_WINDOW_DAYS} days per sync")
        token = self._token(account)
        request = {
            "metric": ",".join(METRICS),
            "period": "day",
            "metric_type": "time_series",
            "since": str(_midnight(window.start)),
            "until": str(_midnight(window.end + timedelta(days=1))),
        }
        answer = await self._api.get(
            f"{account.account_ref}/insights", token, request, "account insights", account.prove
        )
        # Paging links carry the access token, so they are not kept.
        response = {k: v for k, v in answer.items() if k != "paging"}
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": resource,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "request": request,
            "response": response,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if token.get_secret_value() in raw.decode():
            raise PermanentError("the answer contained the access token; nothing was kept")
        return SyncResult(raw, "application/json", tuple(parse(raw, self.profile.channel)))

    async def _trending(self, account: Account, window: SyncWindow) -> SyncResult:
        """The music trending on Instagram now, kept as the raw payload (no observations).
        A refusal (no permission yet, an app not reviewed) is kept as ``unavailable`` with
        its code only, so the account's insights go on syncing."""
        token = self._token(account)
        request = {"audio_type": "music", "user_id": account.account_ref}
        unavailable: str | None = None
        try:
            answer = await self._api.get(
                "ig_audio", token, request, "trending audio", account.prove
            )
        except (AuthExpiredError, PermanentError) as exc:
            answer, unavailable = {}, str(exc)[:300]
        entries = answer.get("audio") if isinstance(answer.get("audio"), list) else []
        kept = [
            {k: e.get(k) for k in AUDIO_FIELDS if k in e}
            for e in entries[:MAX_SOUNDS]
            if isinstance(e, dict)
        ]
        payload = {
            "platform": self.profile.platform,
            "account": account.account_ref,
            "resource": TRENDING_AUDIO,
            "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
            "request": request,
            "response": {"audio": kept},
            "unavailable": unavailable,
            # When it was read: each read is its own run, so the newest run is the newest list.
            "read_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        if token.get_secret_value() in raw.decode():
            raise PermanentError("the answer contained the access token; nothing was kept")
        return SyncResult(raw, "application/json", ())

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        raise PermanentError("Instagram insights are read-only here")

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        return Verification(False, "Instagram insights are read-only here")


@dataclass(frozen=True)
class TrendingSound:
    """A sound trending on Instagram, to add in Instagram when the Reel is posted."""

    audio_id: str
    title: str
    artist: str | None
    seconds: float | None
    cover: str | None
    preview: str | None
    ads_eligible: bool


def sounds(raw: bytes) -> tuple[str | None, list[TrendingSound]]:
    """Why the list is unavailable (None when it was read) and the sounds, from the stored
    payload of a ``trending_audio`` sync."""
    payload = json.loads(raw)
    found: list[TrendingSound] = []
    seen: set[str] = set()
    for e in payload.get("response", {}).get("audio", []):
        audio_id, title = str(e.get("audio_id") or ""), str(e.get("title") or "").strip()
        if not audio_id.isdigit() or not title or audio_id in seen:
            continue
        seen.add(audio_id)
        ms = e.get("duration_in_ms")
        found.append(
            TrendingSound(
                audio_id=audio_id,
                title=title[:200],
                artist=(str(e["display_artist"]).strip()[:200] or None)
                if e.get("display_artist")
                else None,
                seconds=round(ms / 1000, 1) if isinstance(ms, int | float) and ms > 0 else None,
                cover=_https(e.get("cover_artwork_thumbnail_uri")),
                preview=_https(e.get("on_platform_audio_preview_link")),
                ads_eligible=e.get("is_ads_eligible") is True,
            )
        )
    return payload.get("unavailable"), found


def _https(value: object) -> str | None:
    return value[:1000] if isinstance(value, str) and value.startswith("https://") else None


def parse(raw: bytes, channel: str) -> list[ObservationDraft]:
    """Observations come from the stored payload, never from anywhere else.

    Meta answers with an empty set, not 0, when it has no data, so a day without a value
    has no number (missing, not zero)."""
    payload = json.loads(raw)
    window = payload["window"]
    start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    found: dict[tuple[str, date], int] = {}
    for result in payload["response"].get("data", []):
        metric = METRICS.get(str(result.get("name")))
        if metric is None:
            continue
        values = result.get("values")
        if result.get("period") != "day" or not isinstance(values, list):
            raise PermanentError(f"Meta did not return daily values for {metric!r}")
        for value in values:
            day = insights_day(value.get("end_time"))
            if not start <= day <= end:
                continue
            found[(metric, day)] = insights_count(value.get("value"))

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
