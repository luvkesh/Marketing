"""Recovery rules, checkouts and planning their follow-ups (backlog H.3.1 to H.3.3).

A person with ``creative.write`` sets the brand's rule (``PUT …/recovery-rule``): up to
three steps, each a delay (from the checkout's start for the first, from when the step
before went for the others, so a step held by quiet hours pushes the later ones back), a
channel and what it sends: an approved WhatsApp **marketing** template (Meta counts a
cart or booking reminder as marketing, even when the person asked for it) or an approved
email adaptation. Quiet hours are local times in the brand's time zone; a step due inside
them waits for their end. A changed rule goes back to a draft. Messaging
customers on its own is a standing instruction, so turning it on needs ``actions.execute``
and is recorded with who did it; each message is still its own gateway request when sent.

After every orders or checkouts batch, an open checkout whose customer placed an order
after it started is ``recovered``, and its follow-ups not sent yet are cancelled. ``plan``
(on request, and on the worker's schedule) gives every open checkout its due steps, once
each: ``planned`` when its contact can be reached on that channel now, else ``skipped``
with the reason (``no_contact``, ``no_address``, ``no_consent``, ``opted_out``,
``suppressed``). A step is planned only once the step before went (or was skipped). A
checkout older than the rule's follow-up hours is ``expired`` and its follow-ups not sent
yet are cancelled (``expired``). A rule whose steps add up to more than its follow-up hours
is refused, since its last step could never be sent.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce.models import Checkout, CustomerOrder, counted
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import ChannelAdaptation
from mos.customers import hooks as customer_hooks
from mos.customers.groups import brand_zone
from mos.email import campaigns
from mos.email.models import FORMATS as EMAIL_FORMATS
from mos.recovery.models import MAX_STEPS, RecoveryMessage, RecoveryRule
from mos.tenancy.models import Brand
from mos.whatsapp.models import WhatsAppTemplate

MIN_DELAY: Final = 30
MAX_DELAY: Final = 7 * 24 * 60
NOT_SENT: Final = ("planned",)
# A step not gone yet: the step after it is not planned until it has.
WAITING: Final = ("planned", "sending")


class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delay_minutes: int = Field(ge=MIN_DELAY, le=MAX_DELAY)
    channel: Literal["whatsapp", "email"]
    template_id: UUID | None = Field(default=None, description="WhatsApp: the template.")
    adaptation_id: UUID | None = Field(default=None, description="Email: the adaptation.")
    account_id: UUID | None = Field(default=None, description="Email: the provider account.")
    from_local: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9](?:[a-z0-9._+-]{0,62}[a-z0-9])?$",
        description="Email: the sender, before the @ of the account's sending domain.",
    )
    from_name: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _source(self) -> "StepIn":
        email = (self.adaptation_id, self.account_id, self.from_local)
        if self.channel == "whatsapp" and (
            self.template_id is None or any(v is not None for v in (*email, self.from_name))
        ):
            raise ValueError("a WhatsApp step names a template_id only")
        if self.channel == "email" and (any(v is None for v in email) or self.template_id):
            raise ValueError("an email step names an adaptation_id, account_id and from_local")
        return self


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[StepIn] = Field(min_length=1, max_length=MAX_STEPS)
    quiet_start: time = time(21, 0)
    quiet_end: time = time(9, 0)
    follow_up_hours: int = Field(default=72, ge=1, le=336)

    @model_validator(mode="after")
    def _within_follow_up(self) -> "RuleIn":
        total = sum(s.delay_minutes for s in self.steps)
        if total > self.follow_up_hours * 60:
            raise ValueError(
                f"the last step comes {total // 60} h {total % 60} min after the booking"
                f" starts, after the {self.follow_up_hours} h follow-up time ends, so it"
                " would never be sent"
            )
        return self


# --- quiet hours (pure) -----------------------------------------------------------------------


def in_quiet(local: time, start: time, end: time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= local < end
    return local >= start or local < end


def allowed_at(when: datetime, zone: ZoneInfo, start: time, end: time) -> datetime:
    """``when``, or the end of the quiet hours it falls in (in UTC)."""
    local = when.astimezone(zone)
    if not in_quiet(local.time(), start, end):
        return when
    day = local.date()
    if start > end and local.time() >= start:
        day += timedelta(days=1)
    return datetime.combine(day, end, zone).astimezone(UTC)


def due_times(started_at: datetime, steps: list[dict[str, Any]]) -> list[datetime]:
    """Each step's due time when every step before it went on time (``plan`` counts each
    from when the one before really went)."""
    out, at = [], started_at
    for step in steps:
        at = at + timedelta(minutes=int(step["delay_minutes"]))
        out.append(at)
    return out


# --- the rule -----------------------------------------------------------------------------------


async def _check_sources(session: AsyncSession, brand_id: UUID, steps: list[StepIn]) -> None:
    for i, step in enumerate(steps):
        if step.channel == "whatsapp":
            t = await session.get(WhatsAppTemplate, step.template_id)
            if t is None or t.brand_id != brand_id:
                raise ProblemError(422, "unknown_template", f"step {i + 1}: no such template")
            if t.category != "MARKETING":
                raise ProblemError(
                    422,
                    "not_marketing",
                    f"step {i + 1}: a booking reminder is a marketing message on WhatsApp",
                )
            if t.status != "approved":
                raise ProblemError(
                    422, "template_not_approved", f"step {i + 1}: Meta has not approved it"
                )
        else:
            a = await session.get(ChannelAdaptation, step.adaptation_id)
            if a is None or a.brand_id != brand_id or a.channel != "email":
                raise ProblemError(422, "unknown_adaptation", f"step {i + 1}: no such email")
            if a.format not in EMAIL_FORMATS or a.status != "approved":
                raise ProblemError(
                    422, "adaptation_not_approved", f"step {i + 1}: the email is not approved"
                )
            assert step.account_id is not None  # noqa: S101 (an email step names it)
            await campaigns.provider(session, brand_id, step.account_id)


async def rule_of(session: AsyncSession, brand_id: UUID) -> RecoveryRule | None:
    found: RecoveryRule | None = await session.scalar(
        select(RecoveryRule).where(RecoveryRule.brand_id == brand_id)
    )
    return found


async def required(session: AsyncSession, brand_id: UUID) -> RecoveryRule:
    row = await rule_of(session, brand_id)
    if row is None:
        raise not_found("recovery rule")
    return row


async def save(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: RuleIn
) -> tuple[RecoveryRule, bool]:
    await _check_sources(session, brand_id, body.steps)
    row = await rule_of(session, brand_id)
    created = row is None
    if row is None:
        row = RecoveryRule(
            organization_id=ctx.org_id, brand_id=brand_id, version=1, created_by=ctx.user_id
        )
        session.add(row)
    else:
        row.version += 1
    # Any change needs turning on again by a person who may run actions.
    row.status, row.activated_by, row.activated_at = "draft", None, None
    row.paused_reason = None
    row.steps = [s.model_dump(mode="json") for s in body.steps]
    row.quiet_start, row.quiet_end = body.quiet_start, body.quiet_end
    row.follow_up_hours = body.follow_up_hours
    await session.flush()
    await audit.record(
        session,
        ctx,
        "recovery_rule.saved",
        "recovery_rule",
        row.id,
        {"brand_id": str(brand_id), "version": row.version, "steps": len(body.steps)},
    )
    await session.refresh(row)
    return row, created


async def set_status(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, status: Literal["active", "paused"]
) -> RecoveryRule:
    row = await required(session, brand_id)
    if status == "active":
        if "actions.execute" not in ctx.permissions:
            raise ProblemError(
                403,
                "forbidden",
                "missing permission",
                "turning recovery on needs 'actions.execute'",
            )
        # The template or email may have been withdrawn since.
        await _check_sources(session, brand_id, [StepIn.model_validate(s) for s in row.steps])
        row.activated_by, row.activated_at = ctx.user_id, datetime.now(UTC)
    before, row.status = row.status, status
    row.paused_reason = None
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"recovery_rule.{status}",
        "recovery_rule",
        row.id,
        {"brand_id": str(brand_id), "from": before, "version": row.version},
    )
    await session.refresh(row)
    return row


# --- checkouts ------------------------------------------------------------------------------------


async def after_orders(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> int:
    """Mark open checkouts whose customer then placed an order as recovered; cancel what was
    planned for them. The number recovered now."""
    open_rows = (
        await session.scalars(
            select(Checkout)
            .where(
                Checkout.brand_id == brand_id,
                Checkout.status == "open",
                Checkout.customer_ref.is_not(None),
            )
            .order_by(Checkout.started_at, Checkout.id)
        )
    ).all()
    recovered = 0
    for checkout in open_rows:
        order = await session.scalar(
            select(CustomerOrder)
            .where(
                CustomerOrder.brand_id == brand_id,
                CustomerOrder.data_realm == checkout.data_realm,
                CustomerOrder.customer_ref == checkout.customer_ref,
                CustomerOrder.ordered_at >= checkout.started_at,
                counted(),
            )
            .order_by(CustomerOrder.ordered_at, CustomerOrder.id)
            .limit(1)
        )
        if order is None:
            continue
        checkout.status = "recovered"
        checkout.recovered_order_id, checkout.recovered_at = order.id, order.ordered_at
        await session.execute(
            update(RecoveryMessage)
            .where(
                RecoveryMessage.checkout_id == checkout.id,
                RecoveryMessage.status.in_(NOT_SENT),
            )
            .values(status="cancelled", reason="recovered")
        )
        recovered += 1
    if recovered:
        await session.flush()
        await audit.record(
            session,
            ctx,
            "recovery.checkouts_recovered",
            "brand",
            brand_id,
            {"recovered": recovered},
        )
    return recovered


async def orders_arrived(session: AsyncSession, ctx: OrgContext, brand_id: UUID) -> None:
    """The steps after any orders arrive, from every source (the signed API, a CSV file, a
    payment link, a payment undone): referrals and loyalty points, then checkouts the
    orders finished. Each is idempotent, so running it again changes nothing."""
    await customer_hooks.after_orders(session, ctx, brand_id)
    await after_orders(session, ctx, brand_id)


@dataclass(frozen=True)
class Planned:
    planned: int
    skipped: int
    expired: int


async def plan(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, now: datetime | None = None
) -> Planned:
    now = now or datetime.now(UTC)
    rule = await rule_of(session, brand_id)
    if rule is None or rule.status != "active":
        return Planned(0, 0, 0)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    # A backstop: an order from any source finishes its checkout before anything is planned.
    await after_orders(session, ctx, brand_id)
    cutoff = now - timedelta(hours=rule.follow_up_hours)
    lapsed = list(
        (
            await session.scalars(
                update(Checkout)
                .where(
                    Checkout.brand_id == brand_id,
                    Checkout.status == "open",
                    Checkout.started_at < cutoff,
                )
                .values(status="expired")
                .returning(Checkout.id)
            )
        ).all()
    )
    expired = len(lapsed)
    if lapsed:
        # Past the follow-up window: what has not gone yet does not go.
        await session.execute(
            update(RecoveryMessage)
            .where(
                RecoveryMessage.checkout_id.in_(lapsed),
                RecoveryMessage.status.in_(NOT_SENT),
            )
            .values(status="cancelled", reason="expired")
        )
    checkouts = (
        await session.scalars(
            select(Checkout)
            .where(Checkout.brand_id == brand_id, Checkout.status == "open")
            .order_by(Checkout.started_at, Checkout.id)
        )
    ).all()
    planned = skipped = 0
    for checkout in checkouts:
        have = {
            m.step: m
            for m in (
                await session.scalars(
                    select(RecoveryMessage).where(RecoveryMessage.checkout_id == checkout.id)
                )
            ).all()
        }
        contact = (
            None if checkout.contact_id is None else await session.get(Contact, checkout.contact_id)
        )
        state = None if contact is None else (await contacts.states(session, [contact]))[contact.id]
        # Each step counts from when the step before really went (or would have), so a
        # step held by quiet hours or a late sender pushes the later ones back with it.
        went = checkout.started_at
        for step, spec in enumerate(rule.steps):
            due = went + timedelta(minutes=int(spec["delay_minutes"]))
            done = have.get(step)
            if done is not None:
                if done.status in WAITING:
                    break  # the next step waits until this one went
                went = done.sent_at or done.due_at
                continue
            at = allowed_at(due, zone, rule.quiet_start, rule.quiet_end)
            if at > now:
                break  # later steps are later still
            channel = str(spec["channel"])
            why: str | None
            if contact is None or state is None or contact.data_realm != checkout.data_realm:
                why = "no_contact"
            else:
                why = state[channel].why
            session.add(
                RecoveryMessage(
                    organization_id=ctx.org_id,
                    brand_id=brand_id,
                    checkout_id=checkout.id,
                    step=step,
                    channel=channel,
                    contact_id=None if contact is None else contact.id,
                    due_at=at,
                    status="skipped" if why else "planned",
                    reason=why,
                    idempotency_key=f"recovery:{checkout.id}:{step}",
                    rule_version=rule.version,
                )
            )
            if why:
                skipped += 1
                went = at
            else:
                planned += 1
                break  # the next step is planned once this one went
    await session.flush()
    out = Planned(planned, skipped, expired)
    if any((planned, skipped, out.expired)):
        await audit.record(
            session,
            ctx,
            "recovery.planned",
            "recovery_rule",
            rule.id,
            {"planned": planned, "skipped": skipped, "expired": out.expired},
        )
    return out


async def checkouts_of(
    session: AsyncSession, brand_id: UUID, status: str | None, limit: int, offset: int
) -> list[Checkout]:
    stmt = select(Checkout).where(Checkout.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(Checkout.status == status)
    return list(
        (
            await session.scalars(
                stmt.order_by(Checkout.started_at.desc(), Checkout.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


async def checkout(session: AsyncSession, brand_id: UUID, checkout_id: UUID) -> Checkout:
    row = await session.get(Checkout, checkout_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("checkout")
    return row


async def messages_of(session: AsyncSession, checkout_id: UUID) -> list[RecoveryMessage]:
    return list(
        (
            await session.scalars(
                select(RecoveryMessage)
                .where(RecoveryMessage.checkout_id == checkout_id)
                .order_by(RecoveryMessage.step)
            )
        ).all()
    )
