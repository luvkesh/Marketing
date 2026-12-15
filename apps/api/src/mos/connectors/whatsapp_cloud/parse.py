"""Meta's WhatsApp payloads, read and built (backlog 6.6). The simulated Cloud API answers
in the same shapes, so these run on both (README.md has the docs and the date read)."""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from mos.connectors.sdk import PermanentError, TemplateRead, TemplateStatus

VERSION: Final = "v26.0"
NAME: Final = re.compile(r"^[a-z0-9_]{1,512}$")
# BCP 47 as WhatsApp spells template languages: "en", "en_US", "hi".
LANGUAGE: Final = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")
LIST_FIELDS: Final = "id,name,language,category,status,components,rejected_reason"

STATUSES: Final[Mapping[str, TemplateStatus]] = {
    "APPROVED": "approved",
    "FLAGGED": "approved",
    "REINSTATED": "approved",
    "PENDING": "pending",
    "IN_APPEAL": "pending",
    "UNARCHIVED": "pending",
    "REJECTED": "rejected",
    "LIMIT_EXCEEDED": "rejected",
    "PAUSED": "paused",
    "LOCKED": "paused",
    "DISABLED": "disabled",
    "DELETED": "deleted",
    "PENDING_DELETION": "deleted",
    "ARCHIVED": "deleted",
}


def status_of(platform_status: str) -> TemplateStatus:
    """The product's status for Meta's word; an unknown word is never sendable."""
    return STATUSES.get(platform_status.upper(), "paused")


def _reason(value: object) -> str | None:
    text = str(value or "").strip()
    return None if not text or text.upper() == "NONE" else text[:300]


def template(item: Mapping[str, Any]) -> TemplateRead:
    try:
        platform_status = str(item["status"])
        components = item.get("components") or []
        return TemplateRead(
            ref=str(item["id"]),
            name=str(item["name"]),
            language=str(item["language"]),
            category=str(item["category"]),
            status=status_of(platform_status),
            platform_status=platform_status,
            components=tuple(dict(c) for c in components),
            reason=_reason(item.get("rejected_reason")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentError(f"a template in the answer is not readable: {exc}") from None


def templates(raw: bytes) -> tuple[TemplateRead, ...]:
    """The templates of one ``message_templates`` page (``{"data": [...], "paging": …}``)."""
    try:
        body = json.loads(raw)
        items = body["data"]
    except (ValueError, KeyError, TypeError) as exc:
        raise PermanentError(f"the template list is not readable: {exc}") from None
    return tuple(template(item) for item in items)


def components(
    *, header: str = "", body: str, footer: str = "", buttons: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """A template's components as the create call takes them: a text header, the body, a
    footer and quick-reply buttons, each only when given."""
    out: list[dict[str, Any]] = []
    if header:
        out.append({"type": "HEADER", "format": "TEXT", "text": header})
    out.append({"type": "BODY", "text": body})
    if footer:
        out.append({"type": "FOOTER", "text": footer})
    if buttons:
        out.append(
            {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": b} for b in buttons]}
        )
    return out


def text_of(parts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """A template's header, body, footer and button texts from its components."""
    out: dict[str, Any] = {"header": "", "body": "", "footer": "", "buttons": []}
    for part in parts:
        kind = str(part.get("type", "")).upper()
        if kind in ("HEADER", "BODY", "FOOTER"):
            out[kind.lower()] = str(part.get("text") or "")
        elif kind == "BUTTONS":
            out["buttons"] = [str(b.get("text") or "") for b in part.get("buttons") or []]
    return out
