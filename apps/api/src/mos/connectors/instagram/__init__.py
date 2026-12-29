"""Instagram (backlog 2.6.5, 5.4.x): a brand's Instagram professional account, read with a
Meta sign-in (Instagram API with Facebook Login), the sounds trending on Instagram for its
Reels, and posts published to it through the Action Gateway.

Publishing (``content.publish``, ``content.delete``) runs only in the connector worker with
an execution token and the linked Page's token: a container is made for the media
(``POST /{ig-user-id}/media`` with ``image_url`` or ``video_url``; a carousel's items first,
then the carousel), waited for until Meta has taken it in (``status_code`` FINISHED), and
only then published (``media_publish``). Instagram fetches every file from the short-lived
link the engine gives. Captions cannot be edited by API.

``accounts`` lists the Instagram professional accounts linked to the Pages the
person can work on (``/me/accounts`` with each Page's ``instagram_business_account``).
``sync`` asks ``/{ig-user-id}/insights`` for the account's daily reach as a time series,
with the person's token for this call only, and stores the answer as the raw payload; every
number is parsed from it. ``trending_audio`` asks ``/ig_audio`` (no search words: what is
trending) for the music Instagram offers its Reels; it gives no numbers, and the video maker
reads the sounds from the stored payload (``sounds``). A sound is never copied into our own
file: Instagram's licence covers it inside Instagram only, so its download link is not kept.
When the sign-in lacks the permission, the payload says so and the insights still sync.
``discover`` reads another professional account's recent videos and their public counts
(Business Discovery, through the brand's own account) for Spark Radar, in the connector
worker only; nothing of it is a sync or an observation.
Official documentation and the date it was read are on the profile
and in README.md.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx
from pydantic import SecretStr

from mos.connectors import meta_comments, meta_messages
from mos.connectors.meta_api import DOCS as GRAPH_DOCS
from mos.connectors.meta_api import MAX_PAGES, GraphApi, insights_count, insights_day
from mos.connectors.meta_messages import MESSAGES
from mos.connectors.meta_publish import UNCHECKABLE, MediaFile, media_of, recent, text_of, unknown
from mos.connectors.meta_publish import result as sent
from mos.connectors.radar import AccountVideos, VideoReading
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
    PostRead,
    PublishFormat,
    Publishing,
    RateLimitedError,
    SyncResult,
    SyncWindow,
    TokenProver,
    TransientError,
    Verification,
)

# instagram_content_publish: the Audio API needs it next to instagram_basic (2026-12-22),
# and publishing (content publishing guide, Facebook Login for Business path: "instagram_basic,
# instagram_content_publish, and pages_read_engagement"). instagram_manage_contents is asked
# for deletes ("DELETE ... instagram_basic and instagram_manage_contents").
PUBLISH_SCOPES = ("instagram_basic", "instagram_content_publish", "pages_read_engagement")
SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_contents",
    "instagram_manage_insights",
    "pages_show_list",
    "pages_read_engagement",
)
# Comments (read 2026-12-29): reading and replying need instagram_manage_comments
# ("instagram_basic, instagram_manage_comments, pages_show_list, page_read_engagement").
# Optional: before App Review only people with a role on the app can grant it.
COMMENT_SCOPES = ("instagram_manage_comments",)
# Private messages: "instagram_basic, instagram_manage_messages, and pages_manage_metadata"
# (Conversations API, 2026-12-29). Optional for the same reason.
MESSAGE_SCOPES = ("instagram_manage_messages", "pages_manage_metadata")
ACTIONS = ("content.publish", "content.delete", meta_comments.REPLY, meta_messages.REPLY)
FORMATS = ("post", "carousel", "reel", "story")
PUBLISHING = Publishing(
    formats=tuple(PublishFormat(f, "api") for f in FORMATS),
    scopes=PUBLISH_SCOPES,
    # Captions can't be edited by API (only comments on or off).
    edits=False,
    deletes=True,
    verified_by="reads the media back by id: its owner must be the account; takes its permalink",
    # "100 API-published posts per 24-hour moving period" (the carousel section says 50;
    # the account's content_publishing_limit is read before each post either way).
    daily_cap=100,
    fetches_media=True,
)
MAX_CAROUSEL = 10
# "Query a container's status once per minute, for no more than 5 minutes": our attempt has
# 5 minutes in all, so it checks every 10 seconds for at most 3 minutes, then lets the
# engine read the account and ask again (nothing is published before media_publish).
READY_CHECKS = 18
READY_WAIT_SECONDS = 10.0
# Waited when the account has used its posts for the moving 24 hours.
LIMIT_WAIT_SECONDS = 60 * 60.0
PUBLISH_DOCS = (
    "https://developers.facebook.com/docs/instagram-platform/content-publishing/",
    "https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-container",
    "https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/",
    "https://developers.facebook.com/blog/post/2025/12/03/instragram-api-updates/",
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
DISCOVERY_DOCS = (
    "https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-discovery",
    "https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/",
)
# What is asked of another professional account's media (Business Discovery). view_count is
# "paid and organic"; thumbnail_url is given for VIDEO media only; like_count can be hidden.
DISCOVERY_MEDIA = (
    "id,caption,media_type,media_product_type,timestamp,permalink,thumbnail_url,"
    "like_count,comments_count,view_count"
)
# Media asked per read: enough videos for an account's usual views (spark-lift needs 5).
DISCOVERY_LIMIT = 50
# Instagram usernames: letters, numbers, periods and underscores, at most 30.
_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")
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
    *DISCOVERY_DOCS,
    *PUBLISH_DOCS,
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
        sync_resources=(DAILY, TRENDING_AUDIO, meta_comments.POST_COMMENTS, MESSAGES),
        fast_resources=(meta_comments.POST_COMMENTS, MESSAGES),
        metrics=tuple(METRICS.values()),
        actions=ACTIONS,
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 27),
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        # "Data used to calculate metrics may be delayed up to 48 hours."
        settlement_days=3,
        oauth_provider="meta",
        oauth_scopes=SCOPES,
        oauth_optional_scopes=(*COMMENT_SCOPES, *MESSAGE_SCOPES),
        source_kind="meta_insights",
        publishing=PUBLISHING,
    )

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._api = GraphApi("Instagram", http)
        self._sleep = sleep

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
        if resource == meta_comments.POST_COMMENTS:
            return await meta_comments.read_instagram(
                self._api, account, self._token(account), window, self.profile.platform
            )
        if resource == MESSAGES:
            page_id, page = await self._page(account)
            return await meta_messages.read(
                self._api,
                account,
                page_id,
                page,
                window,
                platform=self.profile.platform,
                instagram=True,
            )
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

    async def discover(self, account: Account, handle: str, n: int) -> AccountVideos | None:
        """Another professional account's recent videos with their public counts (Business
        Discovery, asked through the brand's own account with its token, for Spark Radar).
        None when Instagram returns nothing for the account (age-gated, for one). ``n`` is
        unused: every read asks for the newest media."""
        del n
        if not _USERNAME.fullmatch(handle):
            raise PermanentError(f"not an Instagram username: {handle!r}")
        token = self._token(account)
        fields = (
            f"business_discovery.username({handle})"
            f"{{username,name,followers_count,media.limit({DISCOVERY_LIMIT}){{{DISCOVERY_MEDIA}}}}}"
        )
        answer = await self._api.get(
            account.account_ref, token, {"fields": fields}, "business discovery", account.prove
        )
        found = answer.get("business_discovery") if isinstance(answer, dict) else None
        if not isinstance(found, dict):
            return None
        return discovered(handle, found)

    # Publishing (worker only, with an execution token).

    async def _page_token(self, account: Account) -> SecretStr:
        """The token of the Page the account is linked to: the Instagram API with Facebook
        Login publishes with a Facebook Page access token."""
        return (await self._page(account))[1]

    async def _page(self, account: Account) -> tuple[str, SecretStr]:
        """The id and token of the Page the account is linked to."""
        token = self._token(account)
        params = {"fields": "id,access_token,instagram_business_account{id}", "limit": "100"}
        for _ in range(MAX_PAGES):
            page = await self._api.get("me/accounts", token, params, "Page access", account.prove)
            for entry in page.get("data", []):
                linked = entry.get("instagram_business_account")
                if isinstance(linked, dict) and str(linked.get("id")) == account.account_ref:
                    found = entry.get("access_token")
                    if isinstance(found, str) and found:
                        return str(entry.get("id") or ""), SecretStr(found)
            after = page.get("paging", {}).get("cursors", {}).get("after")
            if not page.get("paging", {}).get("next") or not after:
                break
            params = {**params, "after": str(after)}
        raise AuthExpiredError("this sign-in no longer reaches the Page the account is linked to")

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"Instagram does not support {action.action_type} here")
        if action.action_type == meta_comments.REPLY:
            return await meta_comments.reply_instagram(
                self._api, account, self._token(account), action
            )
        if action.action_type == meta_messages.REPLY:
            # Instagram messages go through the linked Page, with its token.
            page_id, token = await self._page(account)
            return await meta_messages.reply(self._api, account, page_id, token, action)
        page = await self._page_token(account)
        if action.action_type == "content.delete":
            ref = str(action.payload.get("platform_ref") or "")
            if not ref.isdigit():
                raise PermanentError("no Instagram post named to delete")
            # Needs instagram_manage_contents; a carousel is deleted whole.
            await self._api.send("DELETE", ref, page, {}, "delete the post", account.prove)
            return sent(ref, "deleted")
        fmt = str(action.payload.get("format", ""))
        if fmt not in FORMATS:
            raise PermanentError(f"Instagram {fmt or 'this format'} is posted by a person here")
        files, text = media_of(action), text_of(action)
        await self._room(account, page)
        if fmt == "carousel":
            if not 2 <= len(files) <= MAX_CAROUSEL:
                raise PermanentError(f"a carousel takes 2 to {MAX_CAROUSEL} pictures or videos")
            children = [
                await self._container(account, page, self._fields(f, carousel_item=True))
                for f in files
            ]
            for child in children:
                await self._ready(account, page, child)
            fields = {"media_type": "CAROUSEL", "children": ",".join(children)}
        else:
            if len(files) != 1:
                raise PermanentError(f"an Instagram {fmt} takes exactly one picture or video")
            only = files[0]
            if fmt == "post" and only.kind != "image":
                raise PermanentError("an Instagram post takes a picture; a video goes as a reel")
            if fmt == "reel" and only.kind != "video":
                raise PermanentError("a reel takes a video")
            fields = self._fields(only)
            if fmt == "reel":
                fields["media_type"] = "REELS"
            elif fmt == "story":
                fields["media_type"] = "STORIES"
        if text and fmt != "story":
            fields["caption"] = text
        container = await self._container(account, page, fields)
        await self._ready(account, page, container)
        answer = await self._api.send(
            "POST",
            f"{account.account_ref}/media_publish",
            page,
            {"creation_id": container},
            "publish",
            account.prove,
        )
        ref = str(answer.get("id") or "")
        if not ref.isdigit():
            return unknown("Meta's answer did not name the post")
        return sent(ref, fmt, container=container)

    def _fields(self, f: MediaFile, *, carousel_item: bool = False) -> dict[str, str]:
        if f.kind == "image":
            # "JPEG is the only supported format": QA holds other pictures back earlier.
            if f.mime != "image/jpeg":
                raise PermanentError("Instagram takes JPEG pictures only")
            fields = {"image_url": f.url}
        else:
            fields = {"video_url": f.url, "media_type": "VIDEO"}
        if carousel_item:
            fields["is_carousel_item"] = "true"
        return fields

    async def _room(self, account: Account, page: SecretStr) -> None:
        """Waits instead of sending when the account has used its posts for the moving 24
        hours (``content_publishing_limit``)."""
        answer = await self._api.get(
            f"{account.account_ref}/content_publishing_limit",
            page,
            {"fields": "quota_usage,config"},
            "posting limit",
            account.prove,
        )
        data = answer.get("data") or [{}]
        usage = data[0].get("quota_usage") if isinstance(data[0], dict) else None
        config = data[0].get("config") if isinstance(data[0], dict) else None
        total = config.get("quota_total") if isinstance(config, dict) else None
        if isinstance(usage, int) and isinstance(total, int) and usage >= total:
            raise RateLimitedError(LIMIT_WAIT_SECONDS)

    async def _container(self, account: Account, page: SecretStr, fields: dict[str, str]) -> str:
        """A container holds the media until it is published; making one posts nothing, and
        an unpublished one expires after 24 hours."""
        answer = await self._api.send(
            "POST", f"{account.account_ref}/media", page, fields, "prepare", account.prove
        )
        container = str(answer.get("id") or "")
        if not container.isdigit():
            raise PermanentError("Meta did not name the prepared post")
        return container

    async def _ready(self, account: Account, page: SecretStr, container: str) -> None:
        """Waits until Meta has taken in the container's media (``status_code`` FINISHED).
        Nothing is published yet, so a refusal or a long wait is safe to stop at."""
        for _ in range(READY_CHECKS):
            answer = await self._api.get(
                container, page, {"fields": "status_code"}, "check the media", account.prove
            )
            status = str(answer.get("status_code") or "")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise PermanentError(f"Instagram could not take the media in ({status})")
            await self._sleep(READY_WAIT_SECONDS)
        # Not published: the engine reads the account, finds nothing and asks again.
        raise TransientError("Instagram is still taking the video in")

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        page = await self._page_token(account)
        answer = await self._api.find(
            platform_ref,
            page,
            {"fields": "id,permalink,owner,username,media_product_type,timestamp"},
            "read the post",
            account.prove,
        )
        if answer is None:
            return PostRead(platform_ref, None, False, b"")
        link = answer.get("permalink")
        url = link if isinstance(link, str) and link.startswith("https://") else None
        return PostRead(platform_ref, url, True, json.dumps(answer).encode())

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if action.action_type == meta_comments.REPLY:
            return await meta_comments.check_instagram(
                self._api, account, self._token(account), action, result
            )
        if action.action_type == meta_messages.REPLY:
            token = (await self._page(account))[1]
            return await meta_messages.check(self._api, account, token, action, result)
        if action.action_type not in ACTIONS:
            return Verification(False, "Instagram insights are read-only here")
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        read = await self.read_post(account, result.platform_ref)
        if action.action_type == "content.delete":
            if read.exists:
                return Verification(False, "the post is still on Instagram")
            return Verification(True, "Instagram no longer returns the post")
        if not read.exists:
            return Verification(False, "Instagram does not return this post")
        body = json.loads(read.raw)
        # "owner: returned only if the app user created the media".
        if str((body.get("owner") or {}).get("id")) != account.account_ref:
            return Verification(False, "the post belongs to another account")
        return Verification(True, "read back from Instagram", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        """The post a lost send made: one of the account's recent posts with the same
        caption. A story has no caption to find it by, so a person looks."""
        if action.action_type == meta_comments.REPLY:
            return await meta_comments.find_instagram(
                self._api, account, self._token(account), action
            )
        if action.action_type == meta_messages.REPLY:
            token = (await self._page(account))[1]
            return await meta_messages.find(self._api, account, token, action)
        text = text_of(action)
        fmt = str(action.payload.get("format", ""))
        if fmt == "story" or not text:
            return unknown(UNCHECKABLE)
        page = await self._page_token(account)
        answer = await self._api.get(
            f"{account.account_ref}/media",
            page,
            {"fields": "id,caption,timestamp,media_product_type", "limit": "25"},
            "look for the post",
            account.prove,
        )
        now = datetime.now(UTC)
        for entry in answer.get("data", []):
            if str(entry.get("caption") or "").strip() == text and recent(
                entry.get("timestamp"), now
            ):
                ref = str(entry.get("id") or "")
                if ref.isdigit():
                    return sent(ref, "found")
        return None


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


def _count(value: object) -> int | None:
    """A count Instagram returned, or None when it left it out (a hidden like count is
    missing, never 0)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def discovered(handle: str, found: dict[str, Any]) -> AccountVideos:
    """The videos of a Business Discovery answer: Reels and other videos (pictures and
    carousels are left out). Instagram gives no video length here, so it is None."""
    media = found.get("media")
    entries = media.get("data") if isinstance(media, dict) else None
    videos: list[VideoReading] = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict) or e.get("media_type") != "VIDEO":
            continue
        media_id, stamp = str(e.get("id") or ""), e.get("timestamp")
        if not media_id.isdigit() or not isinstance(stamp, str):
            continue
        try:
            posted = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            continue
        videos.append(
            VideoReading(
                external_id=media_id,
                permalink=_https(e.get("permalink")),
                thumbnail_url=_https(e.get("thumbnail_url")),
                caption=str(e.get("caption") or ""),
                kind="reel" if e.get("media_product_type") == "REELS" else "video",
                duration_seconds=None,
                posted_at=posted.astimezone(UTC),
                views=_count(e.get("view_count")),
                likes=_count(e.get("like_count")),
                comments=_count(e.get("comments_count")),
            )
        )
    name = str(found.get("name") or found.get("username") or handle).strip()
    return AccountVideos(handle, name[:200], _count(found.get("followers_count")), tuple(videos))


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
