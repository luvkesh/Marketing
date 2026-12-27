"""Sending planned booking follow-ups (backlog H.3.3).

The sender (``BookingRecovery`` workflow, every ``recovery_interval_minutes``, connectors
pool) asks which organizations have an active rule (``due_orgs``) and runs one round per
organization (``run``). Per active rule it:

1. settles the follow-ups already sent: each takes the outcome of its own message in the
   email campaign or WhatsApp broadcast it went in;
2. acts as the person who turned the rule on, with their permissions now. When they lost
   what sending needs (membership, sign-in, the brand, ``actions.execute``), the rule is
   paused with the reason and nothing is sent;
3. plans new follow-ups (``service.plan``) and cancels planned ones of an older version of
   the rule;
4. outside quiet hours, sends the due follow-ups of each step as one email campaign or one
   WhatsApp broadcast to those contacts only (``contact_ids``). Each is an ordinary
   ``email.send`` or ``whatsapp.broadcast`` request: the Action Gateway decides it (pauses,
   policies, budgets, approvals), consent is read again for the request and for each batch,
   and the send's idempotency key comes from the follow-ups in it, so a retried round finds
   them sending and asks nothing twice.

Nothing here calls a connector to send; the campaign and broadcast workflows do, once the
gateway allowed them.
"""

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce.models import Checkout
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.customers.groups import brand_zone
from mos.email import campaigns
from mos.email.models import CampaignMessage
from mos.iam import service as iam
from mos.iam.models import AppUser
from mos.integrations.credentials import CredentialAccess
from mos.recovery import service
from mos.recovery.models import RecoveryMessage, RecoveryRule
from mos.tenancy.models import Brand
from mos.whatsapp import broadcasts
from mos.whatsapp.models import BroadcastMessage

# Organizations one look serves; the rest wait for the next look.
MAX_ORGS: Final = 100
# Follow-ups of one step that go in one send; the rest go in the next.
MAX_GROUP: Final = 500
PERMISSION: Final = "actions.execute"
REQUESTED: Final = "recovery.send_requested"
PAUSED: Final = "recovery_rule.paused_by_sender"

# What a message in a campaign or broadcast ended as, for its follow-up.
_SENT = frozenset({"sent"})
_FAILED = frozenset({"failed", "unknown"})


@dataclass
class Round:
    rules: int = 0
    planned: int = 0
    requested: int = 0
    skipped: int = 0
    failed: int = 0
    sent: int = 0
    paused: list[str] = field(default_factory=list)


async def due_orgs(session: AsyncSession, limit: int = MAX_ORGS) -> list[UUID]:
    """Organizations with an active recovery rule. Their ids only, from a function that runs
    as its owner (migration 0134): the app role sees no other organization's rows."""
    found = await session.scalars(text("SELECT mos_recovery_due_orgs(:limit)"), {"limit": limit})
    return list(found)


def batch_key(message_ids: list[UUID]) -> str:
    """The send's idempotency key: the same follow-ups give the same key."""
    digest = hashlib.sha256(",".join(sorted(str(i) for i in message_ids)).encode()).hexdigest()
    return f"recovery-send:{digest[:48]}"


async def _runs_as(session: AsyncSession, rule: RecoveryRule) -> OrgContext | str:
    """The person the rule sends as, with their permissions now, or why it cannot."""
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
    if PERMISSION not in ctx.permissions:
        return f"The person who turned it on can no longer send ({PERMISSION})."
    return ctx


async def _pause(session: AsyncSession, actor: OrgContext, rule: RecoveryRule, why: str) -> None:
    rule.status, rule.paused_reason = "paused", why[:300]
    await session.flush()
    await audit.record(
        session,
        actor,
        PAUSED,
        "recovery_rule",
        rule.id,
        {"brand_id": str(rule.brand_id), "reason": rule.paused_reason},
    )


async def settle(session: AsyncSession, brand_id: UUID, now: datetime) -> int:
    """Follow-ups still sending take their message's outcome. The number that ended."""
    sending = (
        await session.scalars(
            select(RecoveryMessage).where(
                RecoveryMessage.brand_id == brand_id, RecoveryMessage.status == "sending"
            )
        )
    ).all()
    ended = 0
    for m in sending:
        status: str | None
        why: str | None
        if m.email_campaign_id is not None:
            row = await session.scalar(
                select(CampaignMessage).where(
                    CampaignMessage.campaign_id == m.email_campaign_id,
                    CampaignMessage.contact_id == m.contact_id,
                )
            )
        else:
            row = await session.scalar(
                select(BroadcastMessage).where(
                    BroadcastMessage.broadcast_id == m.whatsapp_broadcast_id,
                    BroadcastMessage.contact_id == m.contact_id,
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
        m.status, m.reason = status, why
        if status == "sent":
            m.sent_at = row.updated_at if row is not None else now
        ended += 1
    if ended:
        await session.flush()
    return ended


async def _send_group(
    session: AsyncSession,
    ctx: OrgContext,
    rule: RecoveryRule,
    step: int,
    group: list[RecoveryMessage],
    now: datetime,
    credentials: CredentialAccess | None,
) -> str:
    """One send for these follow-ups of one step. What became of them."""
    spec = service.StepIn.model_validate(rule.steps[step])
    contact_ids = sorted({m.contact_id for m in group if m.contact_id is not None})
    key = batch_key([m.id for m in group])
    brand = await session.get(Brand, rule.brand_id)
    local = now if brand is None else now.astimezone(brand_zone(brand))
    # The brand's own clock, as the person reads the campaign list.
    name = f"Booking follow-up {step + 1}, {local:%d %b %H:%M} {local.tzname() or 'UTC'}"
    campaign_id: UUID | None = None
    broadcast_id: UUID | None = None
    refused: str | None = None
    try:
        async with session.begin_nested():
            if spec.channel == "email":
                assert spec.adaptation_id is not None  # noqa: S101 (an email step names it)
                assert spec.account_id is not None  # noqa: S101
                assert spec.from_local is not None  # noqa: S101
                draft = await campaigns.create(
                    session,
                    ctx,
                    rule.brand_id,
                    campaigns.CampaignIn(
                        name=name,
                        adaptation_id=spec.adaptation_id,
                        account_id=spec.account_id,
                        from_local=spec.from_local,
                        from_name=spec.from_name,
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
                assert spec.template_id is not None  # noqa: S101 (a WhatsApp step names it)
                made = await broadcasts.create(
                    session,
                    ctx,
                    rule.brand_id,
                    broadcasts.BroadcastIn(
                        name=name, template_id=spec.template_id, contact_ids=contact_ids
                    ),
                )
                sent = await broadcasts.request_send(
                    session, ctx, rule.brand_id, made.id, key, credentials
                )
                broadcast_id = sent.broadcast.id
                if sent.broadcast.status == "failed":
                    refused = "gateway_refused"
    except ProblemError as e:
        # Nothing was asked: the savepoint took the draft back.
        code = "no_consent" if e.code == "no_recipients" else e.code[:60]
        status = "skipped" if e.code == "no_recipients" else "failed"
        for m in group:
            m.status, m.reason = status, code
        await session.flush()
        return status
    for m in group:
        m.email_campaign_id, m.whatsapp_broadcast_id = campaign_id, broadcast_id
        if refused is not None:
            m.status, m.reason = "failed", refused
        else:
            m.status = "sending"
    await session.flush()
    await audit.record(
        session,
        ctx,
        REQUESTED,
        "recovery_rule",
        rule.id,
        {
            "step": step,
            "channel": spec.channel,
            "follow_ups": len(group),
            "email_campaign_id": None if campaign_id is None else str(campaign_id),
            "whatsapp_broadcast_id": None if broadcast_id is None else str(broadcast_id),
            "refused": refused is not None,
        },
    )
    return "failed" if refused else "sending"


async def _round(
    session: AsyncSession,
    actor: OrgContext,
    rule: RecoveryRule,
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
        update(RecoveryMessage)
        .where(
            RecoveryMessage.brand_id == rule.brand_id,
            RecoveryMessage.status == "planned",
            RecoveryMessage.rule_version != rule.version,
        )
        .values(status="cancelled", reason="rule_changed")
    )
    planned = await service.plan(session, ctx, rule.brand_id, now)
    out.planned += planned.planned
    brand = await session.get(Brand, rule.brand_id)
    if brand is None:
        return
    local = now.astimezone(brand_zone(brand)).time()
    if service.in_quiet(local, rule.quiet_start, rule.quiet_end):
        return
    due = (
        await session.scalars(
            select(RecoveryMessage)
            .join(Checkout, Checkout.id == RecoveryMessage.checkout_id)
            .where(
                RecoveryMessage.brand_id == rule.brand_id,
                RecoveryMessage.status == "planned",
                RecoveryMessage.due_at <= now,
                # Never for a booking that was finished or has expired since.
                Checkout.status == "open",
            )
            .order_by(RecoveryMessage.step, RecoveryMessage.due_at, RecoveryMessage.id)
            .with_for_update(of=RecoveryMessage, skip_locked=True)
        )
    ).all()
    steps: dict[int, list[RecoveryMessage]] = defaultdict(list)
    for m in due:
        if len(steps[m.step]) < MAX_GROUP:
            steps[m.step].append(m)
    for step, group in sorted(steps.items()):
        became = await _send_group(session, ctx, rule, step, group, now, credentials)
        if became == "sending":
            out.requested += len(group)
        elif became == "skipped":
            out.skipped += len(group)
        else:
            out.failed += len(group)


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
            select(RecoveryRule)
            .where(RecoveryRule.status == "active")
            .order_by(RecoveryRule.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for rule in rules:
        out.rules += 1
        await _round(session, actor, rule, moment, credentials, out)
    return out
