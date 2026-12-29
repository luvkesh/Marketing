"""Private messages people sent a brand's Instagram account or Facebook Page (First Hello
part 4), read with the Conversations API (Graph API v26.0, read 2026-12-29:
https://developers.facebook.com/docs/messenger-platform/conversations). Read only here:
replies come later, through the gateway.

``GET /{page-id}/conversations?platform=instagram|messenger`` with the Page's token lists
the chats, newest first; each chat's messages are expanded. Meta gives "details about the
20 most recent messages" of a chat only, so a busy chat read late can miss older ones, and
chats in Requests inactive for 30 days are not returned. A message is kept when it was sent
on one of the window's days and is not the brand's own. Like comments, each message is a
``CommentDraft``, on its own channel, with ``post_ref`` its conversation.

A permission the sign-in lacks (``instagram_manage_messages``, ``pages_messaging`` before
App Review) refuses the read with the reason and leaves the account connected."""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from mos.connectors.meta_api import GraphApi, PermissionRefusedError
from mos.connectors.meta_publish import made_at
from mos.connectors.sdk import Account, CommentDraft, PermanentError, SyncResult, SyncWindow

MESSAGES = "messages"
INSTAGRAM_DM = "instagram_dm"
MESSENGER = "messenger"
DOCS = "https://developers.facebook.com/docs/messenger-platform/conversations"
MAX_CHATS = "25"
# "you can only get details about the 20 most recent messages"
MAX_MESSAGES = 20
MAX_CHAT_PAGES = 4
MAX_WINDOW_DAYS = 31
NOBODY = "meta:unknown"
CANT_READ = (
    "Meta has not allowed reading private messages with this sign-in yet (code {code}). "
    "It needs {permissions}, which customers can grant only after Meta's App Review."
)
IG_PERMISSIONS = "instagram_manage_messages"
FB_PERMISSIONS = "pages_messaging"
FIELDS = f"id,updated_time,messages.limit({MAX_MESSAGES}){{id,created_time,from,to,message}}"


def when(value: object) -> datetime | None:
    """Meta's time, as an ISO string or a Unix timestamp ("updated_time ... a Unix
    timestamp of the latest message")."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC)
    return made_at(value)


async def read(
    api: GraphApi,
    account: Account,
    page_id: str,
    page: SecretStr,
    window: SyncWindow,
    *,
    platform: str,
    instagram: bool,
) -> SyncResult:
    """The window's messages. The brand's own (sent from ``account.account_ref``: the
    Instagram account, or the Page) are left out."""
    if window.days > MAX_WINDOW_DAYS:
        raise PermanentError(f"at most {MAX_WINDOW_DAYS} days of messages per read")
    channel = INSTAGRAM_DM if instagram else MESSENGER
    params = {
        "platform": "instagram" if instagram else "messenger",
        "fields": FIELDS,
        "limit": MAX_CHATS,
    }
    chats: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    try:
        for _ in range(MAX_CHAT_PAGES):
            answer = await api.get(
                f"{page_id}/conversations", page, params, "read conversations", account.prove
            )
            entries = [e for e in answer.get("data", []) if isinstance(e, dict)]
            for chat in entries:
                updated = when(chat.get("updated_time"))
                ref = str(chat.get("id") or "")
                if not ref or updated is None or updated.date() < window.start:
                    continue
                chats.append({"id": ref, "updated": updated.isoformat()})
                messages.extend(_messages(chat, ref, account.account_ref, window))
            oldest = min(
                (u for e in entries if (u := when(e.get("updated_time"))) is not None),
                default=None,
            )
            after = (answer.get("paging") or {}).get("cursors", {}).get("after")
            done = oldest is None or oldest.date() < window.start
            if done or not (answer.get("paging") or {}).get("next") or not after:
                break
            params = {**params, "after": str(after)}
    except PermissionRefusedError as exc:
        permissions = IG_PERMISSIONS if instagram else FB_PERMISSIONS
        raise PermanentError(CANT_READ.format(code=exc.code, permissions=permissions)) from None
    body = {
        "platform": platform,
        "account": account.account_ref,
        "resource": MESSAGES,
        "channel": channel,
        "window": {"start": window.start.isoformat(), "end": window.end.isoformat()},
        "chats": chats,
        "messages": messages,
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    if page.get_secret_value() in raw.decode():
        raise PermanentError("the answer contained the access token; nothing was kept")
    return SyncResult(raw, "application/json", (), tuple(parse(raw)))


def _messages(chat: dict[str, Any], ref: str, own: str, window: SyncWindow) -> list[dict[str, Any]]:
    kept = []
    listed = (chat.get("messages") or {}).get("data") or []
    for m in listed:
        if not isinstance(m, dict):
            continue
        found = m.get("from")
        sender: dict[str, Any] = found if isinstance(found, dict) else {}
        sender_id = str(sender.get("id") or "")
        moment = when(m.get("created_time"))
        mid = str(m.get("id") or "")
        if not mid or sender_id == own or moment is None:
            continue
        if not window.start <= moment.date() <= window.end:
            continue
        name = sender.get("username") or sender.get("name") or ""
        kept.append(
            {
                "id": mid,
                "chat": ref,
                "from": {"id": sender_id, "name": str(name)[:200]},
                "text": str(m.get("message") or ""),
                "created": moment.isoformat(),
            }
        )
    return kept


def parse(raw: bytes) -> list[CommentDraft]:
    """The messages of a stored payload."""
    body = json.loads(raw)
    return [
        CommentDraft(
            platform_comment_id=m["id"],
            post_ref=m["chat"],
            author_ref=m["from"]["id"] or NOBODY,
            author_name=m["from"]["name"],
            text=m["text"],
            commented_at=datetime.fromisoformat(m["created"]),
            channel=body["channel"],
        )
        for m in body["messages"]
    ]
