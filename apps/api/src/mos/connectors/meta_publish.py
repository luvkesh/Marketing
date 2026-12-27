"""What the Meta publishers (Facebook Pages, Instagram) read from an approved post.

A post's payload is the product's own (``mos.publishing.service``): ``format``, ``copy``
(``text``, and ``title`` for a Facebook video) and ``media`` (each file's
``asset_version_id``, ``sha256`` and ``mime``). Meta fetches the files itself, so the
engine gives the connector one short-lived link per file for the send
(``ApprovedAction.media_urls``, in the order of ``media``).

Platforms take no idempotency key, so after a send whose answer was lost the engine reads
the account for the post (``find_published``): a post with the same text made in the last
:data:`FIND_HOURS` hours is taken as that send's post. A post with no text can't be told
apart that way, so the answer is "unknown" and a person looks (``UNCHECKABLE``).
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from mos.connectors.sdk import ApprovedAction, ExecutionResult, PermanentError

# How far back the account is read for the post a lost send made. The engine reads again
# within minutes of the send, so this only needs to cover a long outage.
FIND_HOURS = 48
UNCHECKABLE = "the post has no text to find it by: look on the account before sending it again"
MediaKind = Literal["image", "video"]


@dataclass(frozen=True)
class MediaFile:
    kind: MediaKind
    mime: str
    url: str


def text_of(action: ApprovedAction, field: str = "text") -> str:
    copy = action.payload.get("copy")
    value = copy.get(field) if isinstance(copy, dict) else None
    return value.strip() if isinstance(value, str) else ""


def media_of(action: ApprovedAction) -> list[MediaFile]:
    """The post's files with their links, in order. A file without a link (the engine gives
    one per file) or of a kind Meta does not take is refused before anything is sent."""
    media = action.payload.get("media") or []
    if not isinstance(media, list):
        raise PermanentError("the post's files are unreadable")
    if len(action.media_urls) != len(media):
        raise PermanentError("the post's files have no links for the platform to fetch")
    found: list[MediaFile] = []
    for item, url in zip(media, action.media_urls, strict=True):
        mime = str(item.get("mime") or "") if isinstance(item, dict) else ""
        if not url.startswith("https://"):
            raise PermanentError("a file's link is not an https address Meta can fetch")
        if mime.startswith("image/"):
            found.append(MediaFile("image", mime, url))
        elif mime.startswith("video/"):
            found.append(MediaFile("video", mime, url))
        else:
            raise PermanentError(f"Meta does not take {mime or 'this kind of file'}")
    return found


def made_at(value: object) -> datetime | None:
    """Meta's ``created_time`` / ``timestamp`` ("2026-12-27T05:18:59+0000")."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("+0000", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def recent(value: object, now: datetime | None = None) -> bool:
    moment = made_at(value)
    now = now or datetime.now(UTC)
    return moment is not None and now - moment <= timedelta(hours=FIND_HOURS)


def result(ref: str, kind: str, **known: str) -> ExecutionResult:
    """What a send made, as our own short record (ids only: Meta's answers may echo
    request fields, and never the token)."""
    raw = json.dumps({"ref": ref, "kind": kind, **known}, sort_keys=True).encode()
    return ExecutionResult("succeeded", ref, raw)


def unknown(why: str) -> ExecutionResult:
    return ExecutionResult("unknown", None, b"", why)


def kind_of(raw: bytes) -> str:
    """The kind a send recorded (``result``): "post", "photo_post", "video", "reel"."""
    try:
        return str(json.loads(raw).get("kind") or "")
    except (ValueError, AttributeError):
        return ""
