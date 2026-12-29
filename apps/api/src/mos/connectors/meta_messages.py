"""Private messages people sent a brand's Instagram account or Facebook Page (First Hello
part 4), read with the Conversations API (Graph API v26.0, read 2026-12-29:
https://developers.facebook.com/docs/messenger-platform/conversations), and answered with
the Send API (``community.message_reply``, worker only, read 2026-12-29:
https://developers.facebook.com/docs/messenger-platform/reference/send-api and
https://developers.facebook.com/documentation/business-messaging/instagram-messaging/features/send-message).

``GET /{page-id}/conversations?platform=instagram|messenger`` with the Page's token lists
the chats, newest first; each chat's messages are expanded. Meta gives "details about the
20 most recent messages" of a chat only, so a busy chat read late can miss older ones, and
chats in Requests inactive for 30 days are not returned. A message is kept when it was sent
on one of the window's days and is not the brand's own. Like comments, each message is a
``CommentDraft``, on its own channel, with ``post_ref`` its conversation.

A permission the sign-in lacks (``instagram_manage_messages``, ``pages_messaging`` before
App Review) refuses the read with the reason and leaves the account connected.

A reply is ``POST /{page-id}/messages`` with the Page's token: ``recipient`` ``{"id":
<PSID or IGSID>}`` (``ApprovedAction.recipient``: the engine gives it for the one call, so
it is never in the request), ``message`` ``{"text": ...}`` and ``messaging_type``
``RESPONSE`` inside the 24-hour standard window, or ``MESSAGE_TAG`` with ``tag``
``HUMAN_AGENT`` for a person's reply after it, "within 7 days of the person's message"
(the Human Agent feature, which needs App Review). Code decides which
(``mos.community.replies``); an agent's reply never carries the tag. Meta answers
``recipient_id`` and ``message_id``; the message is read back by its id
(``GET /{message-id}?fields=id,message,from``), and a lost answer is looked for among the
chat's 20 newest messages."""

import json
import re
from datetime import UTC, datetime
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
REPLY = "community.message_reply"
SEND_DOCS = "https://developers.facebook.com/docs/messenger-platform/reference/send-api"
# Meta's ids are digits for people (PSID, IGSID); messages and chats carry letters too.
_PERSON = re.compile(r"[0-9]{1,40}")
_REF = re.compile(r"[A-Za-z0-9_.:=+/-]{1,400}")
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


# --- replies (worker only, with an execution token) -----------------------------------------


def _reply_parts(action: ApprovedAction) -> tuple[str, str]:
    person = action.recipient or ""
    text = action.payload.get("text")
    words = text.strip() if isinstance(text, str) else ""
    if not _PERSON.fullmatch(person):
        raise PermanentError("no customer to answer: the message has no sender id")
    if not words:
        raise PermanentError("nothing to say: the reply is empty")
    return person, words


async def reply(
    api: GraphApi, account: Account, page_id: str, page: SecretStr, action: ApprovedAction
) -> ExecutionResult:
    """``POST /{page-id}/messages``: the Page (or its Instagram account) answers the
    customer, tagged ``HUMAN_AGENT`` only when the request says a person wrote it after the
    24-hour window."""
    person, text = _reply_parts(action)
    human = action.payload.get("human_agent") is True
    fields = {
        "recipient": json.dumps({"id": person}),
        "message": json.dumps({"text": text}),
        "messaging_type": "MESSAGE_TAG" if human else "RESPONSE",
        **({"tag": "HUMAN_AGENT"} if human else {}),
    }
    answer = await api.send(
        "POST", f"{page_id}/messages", page, fields, "send the message", account.prove
    )
    ref = str(answer.get("message_id") or "") if isinstance(answer, dict) else ""
    if not _REF.fullmatch(ref):
        return unknown(
            "Meta did not name the message it sent: look in the chat before sending it again"
        )
    return sent(ref, "message")


async def check(
    api: GraphApi,
    account: Account,
    page: SecretStr,
    action: ApprovedAction,
    result: ExecutionResult,
) -> Verification:
    """Read back by its id: sent from this account, with the same words."""
    if result.status != "succeeded" or result.platform_ref is None:
        return Verification(False, f"execution {result.status}")
    found = await api.find(
        result.platform_ref, page, {"fields": "id,message,from"}, "read the message", account.prove
    )
    if found is None:
        return Verification(False, "Meta does not return this message")
    sender = found.get("from")
    if not isinstance(sender, dict) or str(sender.get("id")) != account.account_ref:
        return Verification(False, "the message was not sent by this account")
    if str(found.get("message") or "").strip() != _reply_parts(action)[1]:
        return Verification(False, "the message in the chat has other words")
    return Verification(True, "read back from the chat")


async def find(
    api: GraphApi, account: Account, page: SecretStr, action: ApprovedAction
) -> ExecutionResult | None:
    """The message a lost send made: one of the chat's 20 newest, sent by this account in
    the last 48 hours with the same words."""
    _, text = _reply_parts(action)
    chat = str(action.payload.get("post_ref") or "")
    if not _REF.fullmatch(chat):
        return unknown("no chat to look in: check it before sending again")
    answer = await api.get(
        chat,
        page,
        {"fields": f"messages.limit({MAX_MESSAGES}){{id,created_time,from,message}}"},
        "look for the message",
        account.prove,
    )
    listed = ((answer or {}).get("messages") or {}).get("data") or []
    for m in listed:
        if not isinstance(m, dict):
            continue
        sender = m.get("from")
        mine = isinstance(sender, dict) and str(sender.get("id")) == account.account_ref
        if mine and str(m.get("message") or "").strip() == text and recent(m.get("created_time")):
            return sent(str(m["id"]), "message")
    return None
