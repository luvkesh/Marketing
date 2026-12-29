"""Comments on a brand's own Instagram media and Facebook Page posts, and the brand's
replies to them (First Hello part 4). Shared by the two Meta connectors; Graph API v26.0,
read 2026-12-29 (links in each connector's README.md).

Reading: the account's posts of the last ``POST_DAYS`` days, newest first, then each post's
comments. Meta cannot filter comments by time, so a comment is kept when it was written on
one of the window's days. The account's own comments (its replies) are left out. What is
kept is stored as the raw payload, and the comments come from that payload only.

A permission the sign-in lacks (comments need App Review before customers can grant it)
does not expire the account: the read is refused with the reason, and the account's
numbers go on syncing."""

import json
import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

from pydantic import SecretStr

from mos.connectors.meta_api import GraphApi, PermissionRefusedError
from mos.connectors.meta_publish import made_at, recent, unknown
from mos.connectors.meta_publish import result as sent
from mos.connectors.sdk import (
    Account,
    ApprovedAction,
    CommentDraft,
    ExecutionResult,
    PermanentError,
    SyncResult,
    SyncWindow,
    Verification,
)

POST_COMMENTS = "post_comments"
# A comment id as it goes into a path: Meta's are digits and underscores.
_REF = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
REPLY = "community.reply"
# Posts of the last 30 days are read (owner, 2026-12-29: "30 days of post comments on first
# connect"), at most MAX_POSTS of them.
POST_DAYS = 30
MAX_POSTS = 25
# "A query returns at most 50 comments"; at most this many pages per post.
COMMENT_LIMIT = "50"
MAX_COMMENT_PAGES = 4
MAX_WINDOW_DAYS = 31
NOBODY = "meta:unknown"
CANT_READ = (
    "Meta has not allowed reading comments with this sign-in yet ({what}: code {code}). "
    "It needs {permissions}, which customers can grant only after Meta's App Review."
)
IG_PERMISSIONS = "instagram_manage_comments"
FB_PERMISSIONS = "pages_read_user_content and pages_manage_engagement"
LOST = "Meta did not name the reply it made: look on the post before sending it again"
IG_COMMENT_FIELDS = "id,text,timestamp,from{id,username},username"
FB_COMMENT_FIELDS = "id,message,created_time,from{id,name},parent{id}"


def _refused(exc: PermissionRefusedError, what: str, permissions: str) -> PermanentError:
    return PermanentError(CANT_READ.format(what=what, code=exc.code, permissions=permissions))


def _in_window(when: object, window: SyncWindow) -> bool:
    moment = made_at(when)
    return moment is not None and window.start <= moment.date() <= window.end


def _payload(
    platform: str,
    account: Account,
    window: SyncWindow,
    posts: list[str],
    comments: list[dict[str, Any]],
) -> bytes:
    body = {
        "platform": platform,
        "account": account.account_ref,
        "resource": POST_COMMENTS,
        "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
        "posts": posts,
        "comments": comments,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def _result(raw: bytes, token: SecretStr) -> SyncResult:
    if token.get_secret_value() in raw.decode():
        raise PermanentError("the answer contained the access token; nothing was kept")
    return SyncResult(raw, "application/json", (), tuple(parse(raw)))


def parse(raw: bytes) -> list[CommentDraft]:
    """The comments of a stored payload."""
    drafts = []
    for c in json.loads(raw)["comments"]:
        moment = made_at(c["created"])
        if moment is None:
            continue
        drafts.append(
            CommentDraft(
                platform_comment_id=c["id"],
                post_ref=c["post"],
                author_ref=c["from"]["id"] or NOBODY,
                author_name=c["from"]["name"] or "",
                text=c["text"],
                commented_at=moment,
                parent_ref=c.get("parent"),
            )
        )
    return drafts


async def _pages(
    api: GraphApi,
    path: str,
    token: SecretStr,
    params: dict[str, str],
    what: str,
    account: Account,
    pages: int,
) -> Iterator[dict[str, Any]]:
    """The entries of up to ``pages`` result pages, following ``after`` cursors. The paging
    links carry the token, so only the entries are returned."""
    found: list[dict[str, Any]] = []
    for _ in range(pages):
        answer = await api.get(path, token, params, what, account.prove)
        found.extend(e for e in answer.get("data", []) if isinstance(e, dict))
        after = (answer.get("paging") or {}).get("cursors", {}).get("after")
        if not (answer.get("paging") or {}).get("next") or not after:
            break
        params = {**params, "after": str(after)}
    return iter(found)


def _check(window: SyncWindow) -> None:
    if window.days > MAX_WINDOW_DAYS:
        raise PermanentError(f"at most {MAX_WINDOW_DAYS} days of comments per read")


# --- Instagram -------------------------------------------------------------------------------


async def read_instagram(
    api: GraphApi, account: Account, token: SecretStr, window: SyncWindow, platform: str
) -> SyncResult:
    """``GET /{ig-user-id}/media`` then ``GET /{ig-media-id}/comments`` with each top-level
    comment's ``replies`` expanded (replies are not returned otherwise)."""
    _check(window)
    oldest = window.start - timedelta(days=POST_DAYS)
    posts: list[str] = []
    comments: list[dict[str, Any]] = []
    try:
        media = await _pages(
            api,
            f"{account.account_ref}/media",
            token,
            {"fields": "id,timestamp,media_product_type", "limit": str(MAX_POSTS)},
            "list media",
            account,
            1,
        )
        for m in media:
            moment = made_at(m.get("timestamp"))
            ref = str(m.get("id") or "")
            # Stories take no comments here; live video comments are not supported.
            if moment is None or moment.date() < oldest or not ref.isdigit():
                continue
            if m.get("media_product_type") == "STORY":
                continue
            posts.append(ref)
            entries = await _pages(
                api,
                f"{ref}/comments",
                token,
                {
                    "fields": f"{IG_COMMENT_FIELDS},replies{{{IG_COMMENT_FIELDS}}}",
                    "limit": COMMENT_LIMIT,
                },
                "read comments",
                account,
                MAX_COMMENT_PAGES,
            )
            for c in entries:
                comments.extend(_ig(c, ref, None, account, window))
                replies = (c.get("replies") or {}).get("data") or []
                for r in replies:
                    if isinstance(r, dict):
                        comments.extend(_ig(r, ref, str(c.get("id") or ""), account, window))
    except PermissionRefusedError as exc:
        raise _refused(exc, "read comments", IG_PERMISSIONS) from None
    return _result(_payload(platform, account, window, posts, comments), token)


def _ig(
    c: dict[str, Any], post: str, parent: str | None, account: Account, window: SyncWindow
) -> list[dict[str, Any]]:
    author = _obj(c.get("from"))
    author_id = str(author.get("id") or "")
    ref = str(c.get("id") or "")
    if not ref or author_id == account.account_ref or not _in_window(c.get("timestamp"), window):
        return []
    name = author.get("username") or c.get("username") or ""
    return [
        {
            "id": ref,
            "post": post,
            "parent": parent or None,
            "from": {"id": author_id, "name": str(name)[:200]},
            "text": str(c.get("text") or ""),
            "created": str(c.get("timestamp")),
        }
    ]


async def reply_instagram(
    api: GraphApi, account: Account, token: SecretStr, action: ApprovedAction
) -> ExecutionResult:
    """``POST /{ig-comment-id}/replies?message=``. Only top-level comments take replies, so
    a reply to a reply goes to its top-level comment."""
    comment, text = _reply_parts(action)
    target = _target(action, comment)
    answer = await api.send(
        "POST", f"{target}/replies", token, {"message": text}, "reply to the comment", account.prove
    )
    return _made(answer, target)


async def check_instagram(
    api: GraphApi,
    account: Account,
    token: SecretStr,
    action: ApprovedAction,
    result: ExecutionResult,
) -> Verification:
    if result.status != "succeeded" or result.platform_ref is None:
        return Verification(False, f"execution {result.status}")
    found = await api.find(
        result.platform_ref, token, {"fields": "id,text,timestamp"}, "read the reply", account.prove
    )
    if found is None:
        return Verification(False, "Instagram does not return this reply")
    if str(found.get("text") or "").strip() != _text(action):
        return Verification(False, "the reply on Instagram has other words")
    return Verification(True, "read back from Instagram")


async def find_instagram(
    api: GraphApi, account: Account, token: SecretStr, action: ApprovedAction
) -> ExecutionResult | None:
    """The reply a lost send made: one of the comment's replies in the last 48 hours with
    the same words."""
    comment, text = _reply_parts(action)
    target = _target(action, comment)
    answer = await api.get(
        f"{target}/replies",
        token,
        {"fields": "id,text,timestamp"},
        "look for the reply",
        account.prove,
    )
    for r in answer.get("data", []):
        if str(r.get("text") or "").strip() == text and recent(r.get("timestamp")):
            return sent(str(r["id"]), "reply", comment=target)
    return None


# --- Facebook Page ---------------------------------------------------------------------------


async def read_facebook(
    api: GraphApi, account: Account, page: SecretStr, window: SyncWindow, platform: str
) -> SyncResult:
    """``GET /{page-id}/posts`` then ``GET /{post-id}/comments?filter=stream`` (replies
    too, each with its ``parent``), with the Page's own token."""
    _check(window)
    oldest = window.start - timedelta(days=POST_DAYS)
    posts: list[str] = []
    comments: list[dict[str, Any]] = []
    try:
        found = await _pages(
            api,
            f"{account.account_ref}/posts",
            page,
            {"fields": "id,created_time", "limit": str(MAX_POSTS)},
            "list posts",
            account,
            1,
        )
        for p in found:
            moment = made_at(p.get("created_time"))
            ref = str(p.get("id") or "")
            if moment is None or moment.date() < oldest or not ref.replace("_", "").isdigit():
                continue
            posts.append(ref)
            entries = await _pages(
                api,
                f"{ref}/comments",
                page,
                {"fields": FB_COMMENT_FIELDS, "filter": "stream", "limit": COMMENT_LIMIT},
                "read comments",
                account,
                MAX_COMMENT_PAGES,
            )
            for c in entries:
                comments.extend(_fb(c, ref, account, window))
    except PermissionRefusedError as exc:
        raise _refused(exc, "read comments", FB_PERMISSIONS) from None
    return _result(_payload(platform, account, window, posts, comments), page)


def _fb(c: dict[str, Any], post: str, account: Account, window: SyncWindow) -> list[dict[str, Any]]:
    author = _obj(c.get("from"))
    author_id = str(author.get("id") or "")
    ref = str(c.get("id") or "")
    if not ref or author_id == account.account_ref or not _in_window(c.get("created_time"), window):
        return []
    parent = _obj(c.get("parent"))
    return [
        {
            "id": ref,
            "post": post,
            "parent": str(parent.get("id")) if parent.get("id") else None,
            "from": {"id": author_id, "name": str(author.get("name") or "")[:200]},
            "text": str(c.get("message") or ""),
            "created": str(c.get("created_time")),
        }
    ]


async def reply_facebook(
    api: GraphApi, account: Account, page: SecretStr, action: ApprovedAction
) -> ExecutionResult:
    """``POST /{comment-id}/comments?message=`` with the Page's token: the Page answers."""
    comment, text = _reply_parts(action)
    answer = await api.send(
        "POST",
        f"{comment}/comments",
        page,
        {"message": text},
        "reply to the comment",
        account.prove,
    )
    return _made(answer, comment)


async def check_facebook(
    api: GraphApi,
    account: Account,
    page: SecretStr,
    action: ApprovedAction,
    result: ExecutionResult,
) -> Verification:
    if result.status != "succeeded" or result.platform_ref is None:
        return Verification(False, f"execution {result.status}")
    found = await api.find(
        result.platform_ref,
        page,
        {"fields": "id,message,from{id}"},
        "read the reply",
        account.prove,
    )
    if found is None:
        return Verification(False, "Facebook does not return this reply")
    if str((found.get("from") or {}).get("id")) != account.account_ref:
        return Verification(False, "the reply was not made by this Page")
    if str(found.get("message") or "").strip() != _text(action):
        return Verification(False, "the reply on Facebook has other words")
    return Verification(True, "read back from the Page")


async def find_facebook(
    api: GraphApi, account: Account, page: SecretStr, action: ApprovedAction
) -> ExecutionResult | None:
    comment, text = _reply_parts(action)
    answer = await api.get(
        f"{comment}/comments",
        page,
        {"fields": "id,message,from{id},created_time"},
        "look for the reply",
        account.prove,
    )
    for r in answer.get("data", []):
        mine = str((r.get("from") or {}).get("id")) == account.account_ref
        if mine and str(r.get("message") or "").strip() == text and recent(r.get("created_time")):
            return sent(str(r["id"]), "reply", comment=comment)
    return None


# --- shared ----------------------------------------------------------------------------------


def _text(action: ApprovedAction) -> str:
    text = action.payload.get("text")
    return text.strip() if isinstance(text, str) else ""


def _target(action: ApprovedAction, comment: str) -> str:
    parent = str(action.payload.get("parent_ref") or "")
    return parent if _REF.fullmatch(parent) else comment


def _obj(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _reply_parts(action: ApprovedAction) -> tuple[str, str]:
    comment = str(action.payload.get("comment_ref") or "")
    text = _text(action)
    if not _REF.fullmatch(comment):
        raise PermanentError("no comment to reply to")
    if not text:
        raise PermanentError("nothing to say: the reply is empty")
    return comment, text


def _made(answer: Any, comment: str) -> ExecutionResult:
    ref = str((answer or {}).get("id") or "") if isinstance(answer, dict) else ""
    if not ref:
        return unknown(
            "Meta did not name the reply it made: look on the post before sending it again"
        )
    return sent(ref, "reply", comment=comment)
