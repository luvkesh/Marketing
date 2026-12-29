"""Facebook Pages (backlog 2.6.5, 5.4.x): a brand's Page results, read with a Meta sign-in,
and posts published to the Page through the Action Gateway.

``accounts`` lists the Pages the person can work on (``/me/accounts``). ``sync``
takes the Page's own access token (``/{page-id}?fields=access_token``, read with the
person's token for this call only and never stored), asks ``/{page-id}/insights`` for daily
views, viewers and post engagements, and stores the answer as the raw payload; every number
is parsed from it.

Publishing (``content.publish``, ``content.edit_published``, ``content.delete``) runs only in
the connector worker with an execution token, with the Page's own token read for the call:
a text post (``/feed``), one photo (``/photos`` with ``url``), several photos (each
uploaded unpublished, then one ``/feed`` post with ``attached_media``), a video
(``/videos`` with ``file_url``) and a reel (``/video_reels`` start, Meta's upload host
fetches the file from ``file_url``, finish with ``video_state=PUBLISHED``). Meta fetches
every file from the short-lived link the engine gives. Stories are posted by a person.
Official documentation and the date it was read are on the profile and in README.md.
"""

import json
from datetime import UTC, date, datetime, timedelta

import httpx
from pydantic import SecretStr

from mos.connectors import meta_comments, meta_messages
from mos.connectors.meta_api import DOCS as GRAPH_DOCS
from mos.connectors.meta_api import MAX_PAGES, GraphApi, insights_count, insights_day
from mos.connectors.meta_messages import MESSAGES
from mos.connectors.meta_publish import (
    UNCHECKABLE,
    media_of,
    recent,
    text_of,
    unknown,
)
from mos.connectors.meta_publish import result as sent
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

# Publishing to the Page: "Create and publish: a Page access token from someone who can
# perform the CREATE_CONTENT task, plus pages_manage_posts, pages_read_engagement, and
# pages_show_list" (Page videos reference; the same for photos, feed posts and reels).
PUBLISH_SCOPES = ("pages_manage_posts", "pages_read_engagement", "pages_show_list")
SCOPES = ("pages_show_list", "pages_read_engagement", "read_insights", "pages_manage_posts")
# Comments (read 2026-12-29): reading names the commenter with pages_read_user_content;
# replying as the Page needs pages_manage_engagement. Optional: before App Review only
# people with a role on the app can grant them.
COMMENT_SCOPES = ("pages_read_user_content", "pages_manage_engagement")
# Private messages: "pages_manage_metadata, pages_read_engagement and pages_messaging"
# (Conversations API, 2026-12-29). Optional for the same reason.
MESSAGE_SCOPES = ("pages_messaging", "pages_manage_metadata")
ACTIONS = (
    "content.publish",
    "content.edit_published",
    "content.delete",
    meta_comments.REPLY,
    meta_messages.REPLY,
)
PUBLISHING = Publishing(
    formats=(
        PublishFormat("post", "api"),
        PublishFormat("video", "api"),
        PublishFormat("reel", "api"),
        PublishFormat(
            "story",
            "assisted",
            "Facebook stories are not published by API here yet; a person posts it.",
        ),
    ),
    scopes=PUBLISH_SCOPES,
    # Not used: posts go out on our own schedule through the gateway.
    platform_scheduling=True,
    edits=True,
    deletes=True,
    verified_by="reads the post (or video) back by id: it must be the Page's, with its "
    "permalink_url",
    fetches_media=True,
)
# A reel: "30 API-published posts per 24 hours" (Reels Publishing API).
REELS_PER_DAY = 30
FACEBOOK = "https://www.facebook.com"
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
    "https://developers.facebook.com/documentation/pages-api/posts",
    "https://developers.facebook.com/docs/graph-api/reference/page/feed/",
    "https://developers.facebook.com/docs/graph-api/reference/page/photos/",
    "https://developers.facebook.com/docs/graph-api/reference/page/videos/",
    "https://developers.facebook.com/documentation/video-api/guides/reels-publishing",
    *GRAPH_DOCS,
)
# "Only 90 days of insights can be viewed at one time when using the since and until
# parameters"; ``until`` is the day after the window, so the window is at most 89 days.
MAX_WINDOW_DAYS = 89


class FacebookPages:
    profile = CapabilityProfile(
        platform="facebook_pages",
        version="1",
        channel="facebook",
        simulated=False,
        sync_resources=("daily_page", meta_comments.POST_COMMENTS, MESSAGES),
        fast_resources=(meta_comments.POST_COMMENTS, MESSAGES),
        metrics=tuple(METRICS.values()),
        actions=ACTIONS,
        docs=DOCS,
        docs_reviewed_on=date(2026, 12, 27),
        rate_limit=BucketSpec(capacity=10, refill_per_second=0.2),
        freshness_sla_hours=48,
        sync_interval_hours=12,
        settlement_days=3,
        oauth_provider="meta",
        oauth_scopes=SCOPES,
        oauth_optional_scopes=(*COMMENT_SCOPES, *MESSAGE_SCOPES),
        source_kind="meta_insights",
        publishing=PUBLISHING,
    )

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._api = GraphApi("Facebook", http)

    async def accounts(
        self, access_token: SecretStr, prove: TokenProver | None = None
    ) -> tuple[AccountChoice, ...]:
        choices: list[AccountChoice] = []
        params = {"fields": "id,name,category", "limit": "100"}
        for _ in range(MAX_PAGES):
            page = await self._api.get("me/accounts", access_token, params, "list Pages", prove)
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
            account.account_ref,
            self._token(account),
            {"fields": "access_token"},
            "Page access",
            account.prove,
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
        if resource == meta_comments.POST_COMMENTS:
            return await meta_comments.read_facebook(
                self._api, account, page_token, window, self.profile.platform
            )
        if resource == MESSAGES:
            return await meta_messages.read(
                self._api,
                account,
                account.account_ref,
                page_token,
                window,
                platform=self.profile.platform,
                instagram=False,
            )
        # "the first end_time value will be the date specified by since plus 1 so that it
        # includes the since date data": until is the day after the window.
        request = {
            "metric": ",".join(METRICS),
            "period": "day",
            "since": window.start.isoformat(),
            "until": (window.end + timedelta(days=1)).isoformat(),
        }
        # Signed with a proof for the Page token, made without the app secret reaching here.
        answer = await self._api.get(
            f"{account.account_ref}/insights", page_token, request, "Page insights", account.prove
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

    # Publishing (worker only, with an execution token).

    async def execute(self, account: Account, action: ApprovedAction) -> ExecutionResult:
        if action.action_type not in ACTIONS:
            raise PermanentError(f"Facebook does not support {action.action_type} here")
        page = await self._page_token(account)
        if action.action_type == meta_comments.REPLY:
            return await meta_comments.reply_facebook(self._api, account, page, action)
        if action.action_type == meta_messages.REPLY:
            return await meta_messages.reply(self._api, account, account.account_ref, page, action)
        if action.action_type == "content.delete":
            ref = _ref(action)
            await self._api.send("DELETE", ref, page, {}, "delete the post", account.prove)
            return sent(ref, "deleted")
        if action.action_type == "content.edit_published":
            return await self._edit(account, page, action)
        fmt = str(action.payload.get("format", ""))
        if fmt == "post":
            return await self._post(account, page, action)
        if fmt == "video":
            return await self._video(account, page, action)
        if fmt == "reel":
            return await self._reel(account, page, action)
        raise PermanentError(f"Facebook {fmt or 'this format'} is posted by a person here")

    async def _post(
        self, account: Account, page: SecretStr, action: ApprovedAction
    ) -> ExecutionResult:
        text, files = text_of(action), media_of(action)
        if any(f.kind != "image" for f in files):
            raise PermanentError("a Facebook post takes photos; a video goes out as a video")
        if not files:
            if not text:
                raise PermanentError("nothing to publish: the text is empty")
            answer = await self._api.send(
                "POST",
                f"{account.account_ref}/feed",
                page,
                {"message": text},
                "post",
                account.prove,
            )
            return _made(answer.get("id"), "post")
        if len(files) == 1:
            data = {"url": files[0].url, **({"caption": text} if text else {})}
            answer = await self._api.send(
                "POST",
                f"{account.account_ref}/photos",
                page,
                data,
                "photo post",
                account.prove,
            )
            return _made(answer.get("post_id"), "photo_post")
        # "Upload each photo with published=false ... then POST /{page-id}/feed with message
        # and attached_media[0]={"media_fbid":"<id>"}". Unpublished photos are dropped by
        # Meta after about a day, so a refused post leaves nothing behind.
        ids = []
        for n, f in enumerate(files):
            answer = await self._api.send(
                "POST",
                f"{account.account_ref}/photos",
                page,
                {"url": f.url, "published": "false"},
                f"photo {n + 1}",
                account.prove,
            )
            photo = str(answer.get("id") or "")
            if not photo.isdigit():
                raise PermanentError(f"Meta took photo {n + 1} without naming it")
            ids.append(photo)
        data = {
            f"attached_media[{n}]": json.dumps({"media_fbid": photo}) for n, photo in enumerate(ids)
        }
        if text:
            data["message"] = text
        answer = await self._api.send(
            "POST", f"{account.account_ref}/feed", page, data, "photos post", account.prove
        )
        return _made(answer.get("id"), "post")

    def _one_video(self, action: ApprovedAction) -> str:
        files = media_of(action)
        if len(files) != 1 or files[0].kind != "video":
            raise PermanentError("this format takes exactly one video")
        return files[0].url

    async def _video(
        self, account: Account, page: SecretStr, action: ApprovedAction
    ) -> ExecutionResult:
        url, text, title = self._one_video(action), text_of(action), text_of(action, "title")
        data = {"file_url": url, **({"description": text} if text else {})}
        if title:
            data["title"] = title
        answer = await self._api.send(
            "POST", f"{account.account_ref}/videos", page, data, "video", account.prove
        )
        return _made(answer.get("id"), "video")

    async def _reel(
        self, account: Account, page: SecretStr, action: ApprovedAction
    ) -> ExecutionResult:
        url, text = self._one_video(action), text_of(action)
        path = f"{account.account_ref}/video_reels"
        started = await self._api.send(
            "POST", path, page, {"upload_phase": "start"}, "start the reel", account.prove
        )
        video, upload = str(started.get("video_id") or ""), str(started.get("upload_url") or "")
        if not video.isdigit() or not upload:
            raise PermanentError("Meta did not open an upload for the reel")
        # Meta's upload host fetches the file from our link ("file_url" header).
        uploaded = await self._api.upload_from(upload, page, url, "upload the reel")
        if uploaded.get("success") is not True:
            raise PermanentError("Meta's upload host did not take the reel")
        data = {"upload_phase": "finish", "video_id": video, "video_state": "PUBLISHED"}
        if text:
            data["description"] = text
        try:
            finished = await self._api.send(
                "POST", path, page, data, "publish the reel", account.prove
            )
        except TransientError:
            return unknown("no answer to the reel's publish")
        if finished.get("success") is not True:
            return unknown("Meta did not confirm the reel's publish")
        return sent(video, "reel")

    async def _edit(
        self, account: Account, page: SecretStr, action: ApprovedAction
    ) -> ExecutionResult:
        ref, text = _ref(action), text_of(action)
        if not text:
            raise PermanentError("nothing to change: the text is empty")
        # A post's text is its message; a video's (or reel's) is its description.
        field = "message" if "_" in ref else "description"
        answer = await self._api.send("POST", ref, page, {field: text}, "edit", account.prove)
        if answer.get("success") is not True:
            return unknown("Meta did not confirm the change")
        return sent(ref, "edited")

    async def read_post(self, account: Account, platform_ref: str) -> PostRead:
        page = await self._page_token(account)
        fields = (
            "id,permalink_url,from,message"
            if "_" in platform_ref
            else ("id,permalink_url,from,description,status")
        )
        answer = await self._api.find(
            platform_ref, page, {"fields": fields}, "read the post", account.prove
        )
        if answer is None:
            return PostRead(platform_ref, None, False, b"")
        link = answer.get("permalink_url")
        url = None
        if isinstance(link, str) and link:
            url = link if link.startswith("https://") else f"{FACEBOOK}/{link.lstrip('/')}"
        raw = json.dumps({k: v for k, v in answer.items() if k != "paging"}).encode()
        return PostRead(platform_ref, url, True, raw)

    async def verify_execution(
        self, account: Account, action: ApprovedAction, result: ExecutionResult
    ) -> Verification:
        if action.action_type == meta_comments.REPLY:
            page = await self._page_token(account)
            return await meta_comments.check_facebook(self._api, account, page, action, result)
        if action.action_type == meta_messages.REPLY:
            page = await self._page_token(account)
            return await meta_messages.check(self._api, account, page, action, result)
        if result.status != "succeeded" or result.platform_ref is None:
            return Verification(False, f"execution {result.status}")
        read = await self.read_post(account, result.platform_ref)
        if action.action_type == "content.delete":
            if read.exists:
                return Verification(False, "the post is still on the Page")
            return Verification(True, "Facebook no longer returns the post")
        if not read.exists:
            return Verification(False, "Facebook does not return this post")
        body = json.loads(read.raw)
        if str((body.get("from") or {}).get("id")) != account.account_ref:
            return Verification(False, "the post belongs to another Page")
        if (body.get("status") or {}).get("video_status") == "error":
            return Verification(False, "Facebook could not process the video")
        if action.action_type == "content.edit_published":
            shown = body.get("message") if "_" in result.platform_ref else body.get("description")
            if str(shown or "").strip() != text_of(action):
                return Verification(False, "the post does not show the new text yet")
            return Verification(True, "Facebook shows the new text", read.url)
        return Verification(True, "read back from the Page", read.url)

    async def find_published(
        self, account: Account, action: ApprovedAction
    ) -> ExecutionResult | None:
        """The post a lost send made: one of the Page's recent posts (videos and reels on
        its videos edge) with the same text. A post without text can't be told apart."""
        if action.action_type == meta_comments.REPLY:
            page = await self._page_token(account)
            return await meta_comments.find_facebook(self._api, account, page, action)
        if action.action_type == meta_messages.REPLY:
            page = await self._page_token(account)
            return await meta_messages.find(self._api, account, page, action)
        text = text_of(action)
        if not text:
            return unknown(UNCHECKABLE)
        page = await self._page_token(account)
        video = str(action.payload.get("format", "")) in ("video", "reel")
        edge, field = ("videos", "description") if video else ("feed", "message")
        answer = await self._api.get(
            f"{account.account_ref}/{edge}",
            page,
            {"fields": f"id,{field},created_time", "limit": "25"},
            "look for the post",
            account.prove,
        )
        now = datetime.now(UTC)
        for entry in answer.get("data", []):
            if str(entry.get(field) or "").strip() == text and recent(
                entry.get("created_time"), now
            ):
                ref = str(entry.get("id") or "")
                if ref:
                    return sent(ref, "found")
        return None


def _ref(action: ApprovedAction) -> str:
    ref = str(action.payload.get("platform_ref") or "")
    if not ref.replace("_", "").isdigit():
        raise PermanentError("no Facebook post named to change")
    return ref


def _made(ref: object, kind: str) -> ExecutionResult:
    """A send's answer names the post; without an id, whether it went is not known."""
    value = str(ref or "")
    if not value.replace("_", "").isdigit():
        return unknown("Meta's answer did not name the post")
    return sent(value, kind)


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
