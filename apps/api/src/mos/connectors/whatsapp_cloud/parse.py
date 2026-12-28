"""Meta's WhatsApp payloads, read and built (backlog 6.6). The simulated Cloud API answers
in the same shapes, so these run on both (README.md has the docs and the date read)."""

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from mos.connectors.sdk import (
    DeliveryStatus,
    InboundMessage,
    MessageStatus,
    PermanentError,
    TemplateRead,
    TemplateStatus,
    WhatsAppBusinessRead,
)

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


# A free-form text message inside the customer service window (Meta's text messages page;
# mos.creative.formats notes the same).
MAX_TEXT: Final = 4_096
# Words a customer sends to stop marketing messages, as the whole message (case and
# punctuation aside): the opt-out keywords Meta's and TRAI's practice treat as an opt-out
# (STOP, UNSUBSCRIBE, "opt out"), Meta's suggested quick reply button for marketing templates
# ("Stop promotions"), and the usual Hindi ones. Such a message is an opt-out, recorded for
# good with nobody needing to answer it.
#
# "Cancel", "End" and "Quit" are not among them (SMS keyword lists have them, WhatsApp has no
# such list): a travel customer who writes "Cancel" more often means a booking than our
# messages, and a permanent opt-out nobody sees is the worse mistake. Those, and a sentence
# that asks to stop ("Please stop sending me these offers"), go to a person instead
# (``maybe_stop``), who records the opt-out on the contact page if that is what was meant.
STOP_WORDS: Final = frozenset(
    {
        "stop",
        "stop promotions",
        "stop all",
        "stopall",
        "unsubscribe",
        "opt out",
        "optout",
        "band",
        "band karo",
        "बंद",
        "बंद करो",
        "रोकें",
        "रोको",
    }
)
# Single words that may ask to stop, or may be about a booking: a person reads them.
MAYBE_STOP_WORDS: Final = frozenset({"cancel", "end", "quit", "remove", "remove me", "no more"})
# Words inside a longer message that may ask to stop marketing.
_MAYBE_STOP = re.compile(
    r"(?<![\w\u0900-\u097f])("
    r"stop(?: (?:sending|send|messaging|message|messages|texting|contacting|spamming|spam|"
    r"these|this|that|it|them|all|now|please|pls|promotions|offers|marketing|whatsapp|me|us))?"
    r"(?= (?:sending|send|messaging|message|messages|texting|contacting|spamming|spam|these|"
    r"this|that|it|them|all|now|please|pls|promotions|offers|marketing|whatsapp|me|us)|$)|"
    r"unsubscribe|opt ?out|remove me|"
    r"(?:do not|dont|don t|never) (?:send|message|text|whatsapp)|"
    r"no more (?:messages|msgs|offers|promotions|texts|marketing)|"
    r"band karo|band kar do|band kardo|band karen|bhejna band|mat bhejo|"
    r"stop karo|stop kar do|stop kardo|"
    r"बंद करो|बंद करें|बंद कर दो|बंद कर दें|मत भेजो|मत भेजें|रोको|रोकें"
    r")(?![\w\u0900-\u097f])"
)
# "Don't stop", "never stop": not a request to stop.
_NOT_STOP = re.compile(r"(?:do not|dont|don t|never|not) stop")


# The Hindi full stop (danda) and double danda sit inside the Devanagari block that the
# word pattern keeps, but they are punctuation: "बंद करो।" is "बंद करो".
_DANDA = re.compile("[\u0964\u0965]")


def _normal(text: str) -> str:
    """Case, punctuation and look-alike letters aside (NFKC: full-width STOP is STOP)."""
    folded = _DANDA.sub(" ", unicodedata.normalize("NFKC", text).casefold())
    words = re.sub(r"[^\w\s\u0900-\u097f]", " ", folded)
    return " ".join(words.split())


# Words a customer sends, as the whole message, to take back their stop and get offers
# again (owner, 2026-12-23: "They can add themselves again").
START_WORDS: Final = frozenset(
    {
        "start",
        "start promotions",
        "unstop",
        "subscribe",
        "resubscribe",
        "opt in",
        "optin",
        "shuru",
        "shuru karo",
        "शुरू",
        "शुरू करो",
    }
)


def _whole(text: str) -> str:
    return _normal(text)


def is_stop(text: str) -> bool:
    """Whether the whole message asks to stop (STOP, "Stop!", "unsubscribe", "बंद करो")."""
    return _whole(text) in STOP_WORDS


def is_start(text: str) -> bool:
    """Whether the whole message asks to get offers again (START, "Start!", "शुरू करो")."""
    return _whole(text) in START_WORDS


def maybe_stop(text: str) -> str | None:
    """The words that may ask to stop marketing in a message that is not plainly a stop
    ("Cancel", "Please stop sending me these offers"), for a person to read; None when
    there are none. Decided by code: a false match costs a person a look."""
    said = _normal(text)
    if not said or said in STOP_WORDS:
        return None
    if said in MAYBE_STOP_WORDS:
        return said
    for found in _MAYBE_STOP.finditer(said):
        words = found.group(1)
        if words == "stop" and _NOT_STOP.search(said[: found.end()]):
            continue
        return words
    return None


def _described(message: Mapping[str, Any]) -> tuple[str, str]:
    kind = str(message.get("type") or "unknown")
    if kind == "text":
        return kind, str((message.get("text") or {}).get("body") or "")
    if kind == "button":
        return kind, str((message.get("button") or {}).get("text") or "(button)")
    if kind == "interactive":
        reply = message.get("interactive") or {}
        chosen = reply.get("button_reply") or reply.get("list_reply") or {}
        return kind, str(chosen.get("title") or "(interactive reply)")
    caption = (
        (message.get(kind) or {}).get("caption") if isinstance(message.get(kind), dict) else None
    )
    return kind, f"({kind}) {caption}" if caption else f"({kind})"


def inbound(raw: bytes) -> tuple[InboundMessage, ...]:
    """Customers' messages from webhook bodies (``{"object": "whatsapp_business_account",
    "entry": [{"changes": [{"field": "messages", "value": {...}}]}]}``), one body or a list
    of them. Status updates and errors in the same bodies are left for their own readers."""
    try:
        body = json.loads(raw)
        bodies = body if isinstance(body, list) else [body]
        out: list[InboundMessage] = []
        for item in bodies:
            for entry in item.get("entry") or []:
                for change in entry.get("changes") or []:
                    if change.get("field") != "messages":
                        continue
                    value = change.get("value") or {}
                    names: dict[str, str] = {}
                    for c in value.get("contacts") or []:
                        name = str((c.get("profile") or {}).get("name") or "")
                        for key in (c.get("wa_id"), c.get("user_id")):
                            if key:
                                names[str(key)] = name
                    for m in value.get("messages") or []:
                        wa_id = str(m["from"]) if m.get("from") else None
                        user_id = str(m["from_user_id"]) if m.get("from_user_id") else None
                        if wa_id is None and user_id is None:
                            raise ValueError("a message names no sender")
                        kind, text = _described(m)
                        referral = m.get("referral") or {}
                        from_ad = referral.get("source_type") == "ad" and referral.get("source_id")
                        out.append(
                            InboundMessage(
                                platform_message_id=str(m["id"]),
                                wa_id=wa_id,
                                user_id=user_id,
                                profile_name=names.get(wa_id or "", names.get(user_id or "", "")),
                                kind=kind,
                                text=text,
                                sent_at=datetime.fromtimestamp(int(m["timestamp"]), UTC),
                                # Messages sent through a click-to-WhatsApp ad carry the
                                # ad's id (``referral.source_id``, source_type "ad").
                                ad_ref=str(referral["source_id"]) if from_ad else None,
                                ad_click_ref=(
                                    str(referral["ctwa_clid"])[:200]
                                    if from_ad and referral.get("ctwa_clid")
                                    else None
                                ),
                            )
                        )
        return tuple(out)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PermanentError(f"the webhook body is not readable: {exc}") from None


def text_message(to: str, body: str, *, context: str | None = None) -> dict[str, Any]:
    """A free-form text message as ``POST /{phone-number-id}/messages`` takes it; ``context``
    quotes the customer's message it answers."""
    out: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {"body": body, "preview_url": False},
    }
    if context:
        out["context"] = {"message_id": context}
    return out


# A broadcast's messages (backlog 6.6.2).

# The WhatsApp Business Account's fields a broadcast reads (Graph API reference, WhatsApp
# Business Account): what Meta charges it in, and its messaging limit.
BUSINESS_FIELDS: Final = "name,currency,whatsapp_business_manager_messaging_limit"
# The lowest messaging limit Meta lists (TIER_50): a value the product does not know, or
# UNTIERED, paces a broadcast at it, never faster than Meta may allow.
LOWEST_LIMIT: Final = 50
_TIER: Final = re.compile(r"^TIER_(\d+)(K?)$")
# ``biz_opaque_callback_data``: sent with a message, returned on its status webhooks.
MAX_CALLBACK: Final = 512


def messaging_limit(value: str) -> int | None:
    """Unique customers a business may message outside a service window in a moving 24
    hours (``TIER_250``, ``TIER_2K``, ``TIER_100K``); None for ``TIER_UNLIMITED``."""
    word = value.strip().upper()
    if word == "TIER_UNLIMITED":
        return None
    found = _TIER.match(word)
    if found is None or int(found[1]) == 0:
        return LOWEST_LIMIT
    return int(found[1]) * (1_000 if found[2] else 1)


def business(raw: bytes) -> WhatsAppBusinessRead:
    """The WhatsApp Business Account as ``GET /{WABA-ID}?fields=`` + ``BUSINESS_FIELDS``
    answers."""
    try:
        body = json.loads(raw)
        currency = str(body["currency"]).upper()
        limit = str(body.get("whatsapp_business_manager_messaging_limit") or "")
    except (ValueError, KeyError, TypeError) as exc:
        raise PermanentError(f"the business account is not readable: {exc}") from None
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise PermanentError(f"the business account's currency {currency!r} is not ISO 4217")
    return WhatsAppBusinessRead(
        name=str(body.get("name") or ""),
        currency=currency,
        messaging_limit=messaging_limit(limit),
        platform_limit=limit,
    )


def template_message(to: str, name: str, language: str, callback: str) -> dict[str, Any]:
    """An approved template without variables as ``POST /{phone-number-id}/messages`` takes
    it; ``callback`` (the message's key) comes back on its status webhooks."""
    if len(callback) > MAX_CALLBACK:
        raise PermanentError(f"callback data takes {MAX_CALLBACK} characters")
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": {"name": name, "language": {"code": language}},
        "biz_opaque_callback_data": callback,
    }


def sent_id(raw: bytes) -> str:
    """The message id in a send's answer (``{"messages": [{"id": "wamid…"}]}``); the
    answer means accepted, delivery comes by the status webhooks."""
    try:
        return str(json.loads(raw)["messages"][0]["id"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise PermanentError(f"the send answer is not readable: {exc}") from None


# What became of the messages the number sent (backlog 6.6.2): the status webhook.

# Meta's status words; ``played`` (a voice message's first playback) counts as read.
DELIVERY: Final[Mapping[str, DeliveryStatus]] = {
    "sent": "sent",
    "delivered": "delivered",
    "read": "read",
    "played": "read",
    "failed": "failed",
}
# The pricing ``type`` Meta charges for once the message is delivered; the free types
# (``free_customer_service``, ``free_entry_point``, ...) are not.
CHARGED: Final = "regular"
MAX_ERROR: Final = 300


def _values(raw: bytes) -> list[Mapping[str, Any]]:
    """The ``value`` of each ``messages`` change in one webhook body or a list of them."""
    body = json.loads(raw)
    out: list[Mapping[str, Any]] = []
    for item in body if isinstance(body, list) else [body]:
        for entry in item.get("entry") or []:
            for change in entry.get("changes") or []:
                if change.get("field") == "messages":
                    out.append(change.get("value") or {})
    return out


def _error(status: Mapping[str, Any]) -> tuple[int | None, str | None]:
    for e in status.get("errors") or []:
        details = str((e.get("error_data") or {}).get("details") or "")
        title = str(e.get("title") or e.get("message") or "")
        text = f"{title}: {details}" if details and details != title else title
        return (int(e["code"]) if e.get("code") is not None else None), text[:MAX_ERROR] or None
    return None, None


def statuses(raw: bytes) -> tuple[MessageStatus, ...]:
    """Status updates from webhook bodies (``value.statuses[]``): the message's id, Meta's
    status, when, the callback data the business set, the pricing object and a failure's
    error. The recipient's number (``recipient_id``) is left out. A status word Meta adds
    later is skipped, not guessed."""
    try:
        out: list[MessageStatus] = []
        for value in _values(raw):
            for s in value.get("statuses") or []:
                status = DELIVERY.get(str(s.get("status") or ""))
                if status is None:
                    continue
                pricing = s.get("pricing") or {}
                code, error = _error(s) if status == "failed" else (None, None)
                callback = s.get("biz_opaque_callback_data")
                out.append(
                    MessageStatus(
                        platform_message_id=str(s["id"]),
                        status=status,
                        at=datetime.fromtimestamp(int(s["timestamp"]), UTC),
                        key=str(callback)[:MAX_CALLBACK] if callback else None,
                        pricing_type=str(pricing["type"]) if pricing.get("type") else None,
                        pricing_category=(
                            str(pricing["category"]).lower() if pricing.get("category") else None
                        ),
                        error_code=code,
                        error=error,
                    )
                )
        return tuple(out)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PermanentError(f"the webhook body is not readable: {exc}") from None
