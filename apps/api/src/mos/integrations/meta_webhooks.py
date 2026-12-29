"""Meta's webhooks for Instagram and Facebook: comments and private messages, as they happen.

One address takes every notice Meta's app sends (``mos.api.meta_webhook_routes``). This
module checks it and turns it into work:

1. **Signed by Meta.** Every POST carries ``X-Hub-Signature-256``: the SHA-256 HMAC of the
   body as sent, keyed with the app secret. Without a match nothing is read (``signed``).
   The GET Meta sends when the address is set up is answered only with the verify token
   we chose (``challenge``).
2. **What changed.** ``parse`` reads the parts we use: a comment added, edited or removed
   (Instagram ``comments``, Facebook ``feed`` with ``item: comment``) and a private message
   sent, deleted or edited (``messaging``). Our own sends that Meta echoes back are left
   out. Nothing a customer wrote is taken from the notice: the read that follows fetches it
   from the platform, the same way the regular reads do.
3. **Whose account.** Meta names the Page or Instagram account (``entry.id``). The accounts
   connected with that id, in any organization, are found through the database function
   ``mos_meta_accounts``, which answers for one id at a time, so nothing can be listed
   through it. An id nobody connected is answered and dropped.
4. **Once.** Each change becomes one ``meta_notice`` of that organization, under a key made
   of the field, Meta's id and the verb. Meta retries until it is answered and may send
   out of order: a change sent again is a repeat and changes nothing.
5. **Read at once.** A new notice for something the account reads (its comments now; its
   messages once they are read) asks for an immediate read (``integration.meta_notice``),
   which the outbox relay starts as an ``IntegrationSync`` over yesterday and today. A
   pause stops replies, never reads.

Meta wants an answer within 5 seconds, so nothing here waits for a read.
Docs (read 2026-12-29): https://developers.facebook.com/documentation/business-messaging/messenger-platform/webhooks
"""

import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.integrations.meta_webhook_models import MetaNotice
from mos.integrations.models import IntegrationAccount
from mos.integrations.service import connector_for
from mos.outbox import service as outbox

SIGNATURE_HEADER: Final = "X-Hub-Signature-256"
MAX_BODY: Final = 1_000_000
# Meta's object -> our channel of the accounts it names.
CHANNELS: Final = {"instagram": "instagram", "page": "facebook"}
# What each kind of notice is read with, when the account's connector reads it.
RESOURCES: Final = {
    "comment": "post_comments",
    "message": "messages",
    "message_deleted": "messages",
    "message_edited": "messages",
}
EVENT: Final = "integration.meta_notice"


@dataclass(frozen=True)
class Notice:
    """One change Meta told us about. ``account_ref`` is the Page's or Instagram account's
    id (``entry.id``); ``ref`` the comment's or message's id; ``parent_ref`` the post or,
    for a message, the customer's id in that account (the conversation)."""

    channel: str
    account_ref: str
    field: str
    kind: str
    ref: str
    parent_ref: str | None
    verb: str
    happened_at: datetime

    @property
    def key(self) -> str:
        return f"{self.field}:{self.kind}:{self.ref}:{self.verb}"[:300]


@dataclass(frozen=True)
class Received:
    """What one POST came to: changes we keep, of which ``new`` were not seen before."""

    notices: int
    new: int
    unknown_accounts: int


def challenge(params: dict[str, str], verify_token: str | None) -> str | None:
    """The answer to Meta's set-up GET: its ``hub.challenge`` when ``hub.mode`` is
    ``subscribe`` and the token is ours, otherwise None (refused)."""
    if not verify_token or params.get("hub.mode") != "subscribe":
        return None
    given = params.get("hub.verify_token", "")
    if not hmac.compare_digest(given.encode(), verify_token.encode()):
        return None
    return params.get("hub.challenge")


def signed(body: bytes, header: str, app_secret: str | None) -> bool:
    """Whether ``header`` (``sha256=<hex>``) is the HMAC of the body as sent."""
    if not app_secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256=").strip().lower())


def _when(value: Any, fallback: datetime) -> datetime:
    """Meta's times: Unix seconds (``entry.time``, ``created_time``) or milliseconds
    (``messaging.timestamp``)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return fallback
    seconds = value / 1000 if value > 10_000_000_000 else value
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError):
        return fallback


def _text(value: Any) -> str | None:
    if isinstance(value, str | int) and not isinstance(value, bool) and str(value).strip():
        return str(value).strip()[:200]
    return None


def _changes(channel: str, account: str, entry: dict[str, Any], now: datetime) -> Iterator[Notice]:
    for change in entry.get("changes") or []:
        if not isinstance(change, dict):
            continue
        field = _text(change.get("field"))
        value = change.get("value")
        if field is None or not isinstance(value, dict):
            continue
        at = _when(value.get("created_time", entry.get("time")), now)
        if channel == "instagram" and field == "comments":
            ref = _text(value.get("id"))
            media = value.get("media")
            post = _text(media.get("id")) if isinstance(media, dict) else None
            if ref is not None:
                yield Notice(channel, account, field, "comment", ref, post, "add", at)
        elif channel == "facebook" and field == "feed" and value.get("item") == "comment":
            ref = _text(value.get("comment_id"))
            verb = _text(value.get("verb")) or "add"
            if ref is not None:
                yield Notice(
                    channel, account, field, "comment", ref, _text(value.get("post_id")), verb, at
                )


def _messages(channel: str, account: str, entry: dict[str, Any], now: datetime) -> Iterator[Notice]:
    for item in entry.get("messaging") or []:
        if not isinstance(item, dict):
            continue
        sender = item.get("sender")
        customer = _text(sender.get("id")) if isinstance(sender, dict) else None
        at = _when(item.get("timestamp"), now)
        message = item.get("message")
        edit = item.get("message_edit")
        if isinstance(message, dict):
            ref = _text(message.get("mid"))
            if ref is None or message.get("is_echo") or customer == account:
                continue  # our own send, echoed back
            if message.get("is_deleted"):
                yield Notice(
                    channel, account, "messages", "message_deleted", ref, customer, "delete", at
                )
            else:
                yield Notice(channel, account, "messages", "message", ref, customer, "add", at)
        elif isinstance(edit, dict):
            ref = _text(edit.get("mid"))
            if ref is not None:
                verb = f"edit{_text(edit.get('num_edit')) or ''}"
                yield Notice(
                    channel, account, "message_edits", "message_edited", ref, customer, verb, at
                )


def parse(body: bytes, now: datetime) -> list[Notice]:
    """The changes we use in one webhook body; [] for a body that is not one (it is
    answered all the same, so Meta does not retry it)."""
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    channel = CHANNELS.get(str(payload.get("object")))
    entries = payload.get("entry")
    if channel is None or not isinstance(entries, list):
        return []
    found: list[Notice] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        account = _text(entry.get("id"))
        if account is None:
            continue
        found.extend(_changes(channel, account, entry, now))
        found.extend(_messages(channel, account, entry, now))
    return found


@dataclass(frozen=True)
class Target:
    organization_id: UUID
    brand_id: UUID
    account_id: UUID
    platform: str


async def targets(
    maker: async_sessionmaker[AsyncSession], channel: str, account_ref: str
) -> list[Target]:
    """The connected accounts Meta's id names, in any organization (``mos_meta_accounts``)."""
    async with maker() as session, session.begin():
        rows = (
            await session.execute(
                text(
                    "SELECT organization_id, brand_id, id, platform "
                    "FROM mos_meta_accounts(:channel, :ref)"
                ),
                {"channel": channel, "ref": account_ref},
            )
        ).all()
    return [Target(r.organization_id, r.brand_id, r.id, r.platform) for r in rows]


def resource_for(platform: str, kind: str) -> str | None:
    """What the account reads the notice's item with, or None when it does not read it."""
    wanted = RESOURCES[kind]
    return wanted if wanted in connector_for(platform).profile.sync_resources else None


async def keep(
    session: AsyncSession, ctx: OrgContext, target: Target, notice: Notice
) -> MetaNotice | None:
    """Keeps one notice for the account; None when it was kept before (a repeat). A new one
    the account reads asks for a read at once."""
    resource = resource_for(target.platform, notice.kind)
    row_id = uuid7()
    inserted = await session.scalar(
        insert(MetaNotice)
        .values(
            id=row_id,
            organization_id=target.organization_id,
            brand_id=target.brand_id,
            integration_account_id=target.account_id,
            field=notice.field,
            kind=notice.kind,
            ref=notice.ref,
            parent_ref=notice.parent_ref,
            key=notice.key,
            happened_at=notice.happened_at,
            outcome="read" if resource is not None else "kept",
            resource=resource,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "integration_account_id", "key"])
        .returning(MetaNotice.id)
    )
    if inserted is None:
        return None
    row = await session.get(MetaNotice, inserted)
    assert row is not None  # noqa: S101 (just inserted)
    data = {
        "integration_account_id": str(target.account_id),
        "field": notice.field,
        "kind": notice.kind,
        "outcome": row.outcome,
        "resource": resource,
    }
    await audit.record(session, ctx, EVENT, "meta_notice", row.id, data)
    if resource is not None:
        day = notice.happened_at.date()
        await outbox.emit(
            session,
            ctx,
            EVENT,
            "integration_account",
            target.account_id,
            {"notice_id": str(row.id), "resource": resource, "day": day.isoformat()},
            brand_id=target.brand_id,
        )
    return row


# What a layer above does with a new notice, in the same session (an unsend deletes our
# copy of the message: mos.community.messages.forget_unsent).
OnNew = Callable[[AsyncSession, OrgContext, Target, Notice], Awaitable[None]]


async def receive(
    maker: async_sessionmaker[AsyncSession],
    notices: Sequence[Notice],
    on_new: OnNew | None = None,
) -> Received:
    """Keeps every notice for each account it names, one organization at a time."""
    new = unknown = 0
    found: dict[tuple[str, str], list[Target]] = {}
    for notice in notices:
        where = (notice.channel, notice.account_ref)
        if where not in found:
            found[where] = await targets(maker, *where)
        if not found[where]:
            unknown += 1
            continue
        for target in found[where]:
            ctx = OrgContext(target.organization_id, "system", None)
            async with tenant_session(ctx, maker) as session:
                # The account may have been revoked since the lookup.
                account = await session.get(IntegrationAccount, target.account_id)
                if account is None or account.status != "connected":
                    continue
                if await keep(session, ctx, target, notice) is not None:
                    new += 1
                    if on_new is not None:
                        await on_new(session, ctx, target, notice)
    return Received(len(notices), new, unknown)


async def kept(session: AsyncSession, account_id: UUID) -> list[MetaNotice]:
    """The notices kept for one account, newest first (tests and support)."""
    return list(
        await session.scalars(
            select(MetaNotice)
            .where(MetaNotice.integration_account_id == account_id)
            .order_by(MetaNotice.happened_at.desc(), MetaNotice.id.desc())
        )
    )
