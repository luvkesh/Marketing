"""Sending planned review asks (backlog RM.1).

The customer follow-ups sender (``BookingRecovery`` workflow, every
``recovery_interval_minutes``, connectors pool) asks which organizations have an active
rule (``due_orgs``) and runs one round per organization (``run``), as booking follow-ups
do (``mos.recovery.sending``). Per active rule it:

1. settles the asks already sent: each takes the outcome of its own message in the email
   campaign or WhatsApp broadcast it went in;
2. acts as the person who turned the rule on, with their permissions now. When they lost
   what sending needs (membership, sign-in, the brand, ``actions.execute``), the rule is
   paused with the reason and nothing is sent;
3. cancels planned asks of an older version of the rule, and asks due too long ago;
4. outside quiet hours, sends the due asks as one email campaign or one WhatsApp broadcast
   to those contacts only (``contact_ids``). Each is an ordinary ``email.send`` or
   ``whatsapp.broadcast`` request: the Action Gateway decides it (pauses, policies,
   budgets, approvals), consent is read again for the request and for each batch, and the
   send's idempotency key comes from the asks in it, so a retried round asks nothing twice.

Planning needs the customer reference key, which only the API holds, so it happens when
orders arrive (``service.plan``), never here. Nothing here calls a connector.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.customers.groups import brand_zone
from mos.email import campaigns
from mos.email.models import CampaignMessage
from mos.iam import service as iam
from mos.iam.models import AppUser
from mos.integrations.credentials import CredentialAccess
from mos.review_asks import service
from mos.review_asks.models import ReviewAsk, ReviewAskRule
from mos.tenancy.models import Brand
from mos.whatsapp import broadcasts
from mos.whatsapp.models import BroadcastMessage

MAX_ORGS: Final = 100
# Asks that go in one send; the rest go in the next round.
MAX_GROUP: Final = 500
REQUESTED: Final = "review_asks.send_requested"
PAUSED: Final = "review_ask_rule.paused_by_sender"

_SENT = frozenset({"sent"})
_FAILED = frozenset({"failed", "unknown"})


@dataclass
class Round:
    rules: int = 0
    requested: int = 0
    skipped: int = 0
    failed: int = 0
    sent: int = 0
    paused: list[str] = field(default_factory=list)


async def due_orgs(session: AsyncSession, limit: int = MAX_ORGS) -> list[UUID]:
    """Organizations with an active rule, from a function that runs as its owner (migration
    0460): the app role sees no other organization's rows."""
    found = await session.scalars(text("SELECT mos_review_ask_due_orgs(:limit)"), {"limit": limit})
    return list(found)


def batch_key(ask_ids: list[UUID]) -> str:
    """The send's idempotency key: the same asks give the same key."""
    digest = hashlib.sha256(",".join(sorted(str(i) for i in ask_ids)).encode()).hexdigest()
    return f"review-asks:{digest[:48]}"


async def _runs_as(session: AsyncSession, rule: ReviewAskRule) -> OrgContext | str:
    if rule.activated_by is None:
        return "Nobody turned it on."
    try:
        ctx = await iam.context_for(session, rule.organization_id, rule.activated_by)
    except ProblemError:
        return "The person who turned it on is no longer a member of the organization."
    user = await session.get(AppUser, rule.activated_by)
    if user is None or user.status != "active":
        return "The person who turned it on can no longer sign in."
    if ctx.brand_ids is not None and rule.brand_id not in ctx.brand_ids:
        return "The person who turned it on no longer has this brand."
    if service.PERMISSION not in ctx.permissions:
        return f"The person who turned it on can no longer send ({service.PERMISSION})."
    return ctx


async def _pause(session: AsyncSession, actor: OrgContext, rule: ReviewAskRule, why: str) -> None:
    rule.status, rule.paused_reason = "paused", why[:300]
    await session.flush()
    await audit.record(
        session,
        actor,
        PAUSED,
        "review_ask_rule",
        rule.id,
        {"brand_id": str(rule.brand_id), "reason": rule.paused_reason},
    )


async def settle(session: AsyncSession, brand_id: UUID, now: datetime) -> int:
    """Asks still sending take their message's outcome. The number that ended."""
    sending = (
        await session.scalars(
            select(ReviewAsk).where(ReviewAsk.brand_id == brand_id, ReviewAsk.status == "sending")
        )
    ).all()
    ended = 0
    for a in sending:
        status: str
        why: str | None
        if a.email_campaign_id is not None:
            row = await session.scalar(
                select(CampaignMessage).where(
                    CampaignMessage.campaign_id == a.email_campaign_id,
                    CampaignMessage.contact_id == a.contact_id,
                )
            )
        else:
            row = await session.scalar(
                select(BroadcastMessage).where(
                    BroadcastMessage.broadcast_id == a.whatsapp_broadcast_id,
                    BroadcastMessage.contact_id == a.contact_id,
                )
            )
        if row is None:
            status, why = "skipped", "not_in_send"
        elif row.status in _SENT:
            status, why = "sent", None
        elif row.status in _FAILED:
            status, why = "failed", row.status
        elif row.status == "skipped":
            status, why = "skipped", (row.skip_reason or "skipped")[:60]
        else:
            continue
        a.status, a.reason = status, why
        if status == "sent":
            a.sent_at = row.updated_at if row is not None else now
        ended += 1
    if ended:
        await session.flush()
    return ended


async def _send_group(
    session: AsyncSession,
    ctx: OrgContext,
    rule: ReviewAskRule,
    group: list[ReviewAsk],
    now: datetime,
    zone: ZoneInfo,
    credentials: CredentialAccess | None,
) -> str:
    """One send for these asks. What became of them."""
    message = service.AskMessageIn.model_validate(rule.message)
    contact_ids = sorted({a.contact_id for a in group if a.contact_id is not None})
    key = batch_key([a.id for a in group])
    # Named in the business's own time, the way its people read the day.
    name = f"Review asks, {now.astimezone(zone):%d %b %H:%M} ({zone.key})"
    campaign_id: UUID | None = None
    broadcast_id: UUID | None = None
    refused: str | None = None
    try:
        async with session.begin_nested():
            # Checked again at each send: the template or email may have changed.
            await service.check_message(
                session, rule.brand_id, rule.channel, message, rule.review_link
            )
            if rule.channel == "email":
                assert message.adaptation_id is not None  # noqa: S101
                assert message.account_id is not None  # noqa: S101
                assert message.from_local is not None  # noqa: S101
                draft = await campaigns.create(
                    session,
                    ctx,
                    rule.brand_id,
                    campaigns.CampaignIn(
                        name=name,
                        adaptation_id=message.adaptation_id,
                        account_id=message.account_id,
                        from_local=message.from_local,
                        from_name=message.from_name,
                        contact_ids=contact_ids,
                    ),
                    credentials,
                )
                asked = await campaigns.request_send(
                    session, ctx, rule.brand_id, draft.id, key, credentials
                )
                campaign_id = asked.campaign.id
                if asked.campaign.status == "failed":
                    refused = "gateway_refused"
            else:
                assert message.template_id is not None  # noqa: S101
                made = await broadcasts.create(
                    session,
                    ctx,
                    rule.brand_id,
                    broadcasts.BroadcastIn(
                        name=name, template_id=message.template_id, contact_ids=contact_ids
                    ),
                )
                sent = await broadcasts.request_send(
                    session, ctx, rule.brand_id, made.id, key, credentials
                )
                broadcast_id = sent.broadcast.id
                if sent.broadcast.status == "failed":
                    refused = "gateway_refused"
    except ProblemError as e:
        code = "no_consent" if e.code == "no_recipients" else e.code[:60]
        status = "skipped" if e.code == "no_recipients" else "failed"
        for a in group:
            a.status, a.reason = status, code
        await session.flush()
        return status
    for a in group:
        a.email_campaign_id, a.whatsapp_broadcast_id = campaign_id, broadcast_id
        if refused is not None:
            a.status, a.reason = "failed", refused
        else:
            a.status = "sending"
    await session.flush()
    await audit.record(
        session,
        ctx,
        REQUESTED,
        "review_ask_rule",
        rule.id,
        {
            "channel": rule.channel,
            "asks": len(group),
            "email_campaign_id": None if campaign_id is None else str(campaign_id),
            "whatsapp_broadcast_id": None if broadcast_id is None else str(broadcast_id),
            "refused": refused is not None,
        },
    )
    return "failed" if refused else "sending"


async def _round(
    session: AsyncSession,
    actor: OrgContext,
    rule: ReviewAskRule,
    now: datetime,
    credentials: CredentialAccess | None,
    out: Round,
) -> None:
    out.sent += await settle(session, rule.brand_id, now)
    ctx = await _runs_as(session, rule)
    if isinstance(ctx, str):
        await _pause(session, actor, rule, ctx)
        out.paused.append(str(rule.id))
        return
    await session.execute(
        update(ReviewAsk)
        .where(
            ReviewAsk.brand_id == rule.brand_id,
            ReviewAsk.status == "planned",
            ReviewAsk.rule_version != rule.version,
        )
        .values(status="cancelled", reason="rule_changed")
    )
    await session.execute(
        update(ReviewAsk)
        .where(
            ReviewAsk.brand_id == rule.brand_id,
            ReviewAsk.status == "planned",
            ReviewAsk.due_at < now - service.TOO_LATE,
        )
        .values(status="cancelled", reason="too_late")
    )
    brand = await session.get(Brand, rule.brand_id)
    if brand is None:
        return
    zone = brand_zone(brand)
    if service.in_quiet(now.astimezone(zone).time(), rule.quiet_start, rule.quiet_end):
        return
    due = (
        await session.scalars(
            select(ReviewAsk)
            .where(
                ReviewAsk.brand_id == rule.brand_id,
                ReviewAsk.status == "planned",
                ReviewAsk.due_at <= now,
            )
            .order_by(ReviewAsk.due_at, ReviewAsk.id)
            .limit(MAX_GROUP)
            .with_for_update(skip_locked=True)
        )
    ).all()
    if not due:
        return
    became = await _send_group(session, ctx, rule, list(due), now, zone, credentials)
    if became == "sending":
        out.requested += len(due)
    elif became == "skipped":
        out.skipped += len(due)
    else:
        out.failed += len(due)


async def run(
    session: AsyncSession,
    actor: OrgContext,
    *,
    now: datetime | None = None,
    credentials: CredentialAccess | None = None,
) -> Round:
    """One round for the session's organization, in the caller's transaction."""
    moment = now or datetime.now(UTC)
    out = Round()
    rules = (
        await session.scalars(
            select(ReviewAskRule)
            .where(ReviewAskRule.status == "active")
            .order_by(ReviewAskRule.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for rule in rules:
        out.rules += 1
        await _round(session, actor, rule, moment, credentials, out)
    return out
