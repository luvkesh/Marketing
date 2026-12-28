"""Review Magnet: the brand's rule and planning one review ask per order (backlog RM.1).

A person with ``creative.write`` sets the rule (``PUT …/review-ask-rule``): the channel and
what it sends (an approved WhatsApp template made here, or an approved email adaptation),
the brand's own review link, how many hours after an order the ask goes, quiet hours in the
brand's time zone, and how many days must pass before the same person is asked again.
Turning it on needs ``actions.execute`` (messaging customers on its own is a standing
instruction) and is recorded with who did it; each send is still its own gateway request.

Google's rules for asking (support.google.com/contributionpolicy/answer/7400114, read
2026-12-28) are kept in code, not left to the person:

- **Everyone is asked the same way.** The rule has no audience, filter or rating: every
  order that arrives after the rule was first turned on gets one ask, planned the same way.
  An ask is skipped only when the person cannot be reached (no customer, no contact, no
  address, no consent, opted out, on the do-not-contact list) or was asked within the gap.
  Nothing reads ratings, complaints, refunds, sentiment or lead scores to decide.
- **No incentives, no pressure.** The message's own words are checked when the rule is
  saved and turned on (``message_problems``): words that offer something for a review
  (discount, coupon, cashback, gift, points…) or ask for a good one (5 stars, "if you
  loved it"…) refuse the rule, naming the words.
- **The message carries the link.** It must contain the review link exactly, so the ask is
  one tap. The link must be a Google address (``LINK_HOSTS``): the "Get more reviews" link
  or QR code from the Business Profile (support.google.com/business/answer/16816815).

``plan`` runs when orders arrive (the API holds the customer reference key, so it can find
each order's contact) and when the rule is turned on. Orders before the rule was first
turned on are never asked about.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final, Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce.customers import contact_references
from mos.commerce.models import CustomerOrder, counted
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative.models import ChannelAdaptation
from mos.customers.groups import brand_zone
from mos.email import campaigns
from mos.email.models import FORMATS as EMAIL_FORMATS
from mos.review_asks.models import MAX_LINK, ReviewAsk, ReviewAskRule
from mos.tenancy.models import Brand
from mos.vault import secrets
from mos.whatsapp import broadcasts

PERMISSION: Final = "actions.execute"
# Google's own addresses for a review link: the Business Profile's "Get more reviews" link
# (g.page/r/…), a Maps short link, or a Search "write a review" address.
LINK_HOSTS: Final = frozenset(
    {"g.page", "search.google.com", "www.google.com", "google.com", "maps.app.goo.gl", "g.co"}
)
# Orders planned in one call; the rest are planned the next time orders arrive.
MAX_ORDERS: Final = 1_000
# An ask that could not go within this long after it was due is not sent at all.
TOO_LATE: Final = timedelta(days=7)
# Asks that still count against the gap (an ask was made, or will be).
ASKED: Final = ("planned", "sending", "sent")

# Words that offer something for a review (Google: "Offer incentives - such as payment,
# discounts, free goods and/or services - in exchange for posting any review").
_INCENTIVE: Final = re.compile(
    r"\b(discounts?|coupons?|vouchers?|cash\s?back|gifts?|rewards?|prizes?|win|freebies?|"
    r"promo\s?codes?|points|lucky\s?draw|giveaway)\b|\d+\s?%\s?off\b|\bfree\b(?!\s+to\b)",
    re.IGNORECASE,
)
# Words that ask only for good reviews (Google: "selectively solicit positive reviews").
_SELECTIVE: Final = re.compile(
    r"\b(5|five)[\s-]*stars?\b|★{2,}|\b(positive|good|great|nice|glowing)\s+reviews?\b|"
    r"\bif\s+you\s+(loved|liked|enjoyed|were\s+happy|are\s+happy|were\s+satisfied|"
    r"are\s+satisfied)\b|\bonly\s+if\b",
    re.IGNORECASE,
)


class AskMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: UUID | None = Field(default=None, description="WhatsApp: the template.")
    adaptation_id: UUID | None = Field(default=None, description="Email: the adaptation.")
    account_id: UUID | None = Field(default=None, description="Email: the provider account.")
    from_local: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9](?:[a-z0-9._+-]{0,62}[a-z0-9])?$",
        description="Email: the sender, before the @ of the account's sending domain.",
    )
    from_name: str | None = Field(default=None, min_length=1, max_length=100)


class ReviewAskRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["whatsapp", "email"]
    message: AskMessageIn
    review_link: str = Field(min_length=12, max_length=MAX_LINK)
    delay_hours: int = Field(default=24, ge=1, le=1440)
    quiet_start: time = time(21, 0)
    quiet_end: time = time(9, 0)
    gap_days: int = Field(default=90, ge=0, le=365)

    @field_validator("review_link")
    @classmethod
    def _google_link(cls, value: str) -> str:
        return review_link(value)

    @model_validator(mode="after")
    def _source(self) -> "ReviewAskRuleIn":
        m = self.message
        email = (m.adaptation_id, m.account_id, m.from_local)
        if self.channel == "whatsapp" and (
            m.template_id is None or any(v is not None for v in (*email, m.from_name))
        ):
            raise ValueError("a WhatsApp ask names a template_id only")
        if self.channel == "email" and (any(v is None for v in email) or m.template_id):
            raise ValueError("an email ask names an adaptation_id, account_id and from_local")
        return self


def review_link(value: str) -> str:
    """The link as kept: an https address on one of Google's hosts. ValueError otherwise."""
    link = value.strip()
    parts = urlsplit(link)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.port:
        raise ValueError("the review link is an https address")
    if parts.hostname.lower() not in LINK_HOSTS:
        raise ValueError(
            "use the review link from your Google Business Profile (Read reviews, then Get"
            " more reviews), such as https://g.page/r/…"
        )
    if any(c.isspace() for c in link):
        raise ValueError("the review link has no spaces")
    return link


# --- what the message says (pure) ---------------------------------------------------------


def words_of(value: Any) -> str:
    """Every piece of text in a template's components or an adaptation's copy."""
    out: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for item in v.values():
                walk(item)
        elif isinstance(v, list | tuple):
            for item in v:
                walk(item)

    walk(value)
    return "\n".join(out)


def message_problems(words: str, link: str) -> list[dict[str, str]]:
    """Why this message may not ask for reviews, one finding per rule; empty when it may."""
    found: list[dict[str, str]] = []
    if link not in words:
        found.append(
            {
                "rule": "link_missing",
                "detail": "the message must contain your review link exactly, so one tap opens it",
            }
        )
    offers = sorted({m.group(0).lower() for m in _INCENTIVE.finditer(words)})
    if offers:
        found.append(
            {
                "rule": "incentive",
                "detail": "Google does not allow offering anything for a review: "
                + ", ".join(f"“{w}”" for w in offers),
            }
        )
    asks = sorted({m.group(0).lower() for m in _SELECTIVE.finditer(words)})
    if asks:
        found.append(
            {
                "rule": "selective",
                "detail": "ask for an honest review, not a good one, and ask everyone: "
                + ", ".join(f"“{w}”" for w in asks),
            }
        )
    return found


# --- quiet hours (pure) -------------------------------------------------------------------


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


# --- the rule -----------------------------------------------------------------------------


async def check_message(
    session: AsyncSession, brand_id: UUID, channel: str, message: AskMessageIn, link: str
) -> None:
    """The message can be sent and may ask for reviews; ``ProblemError`` (422) otherwise."""
    if channel == "whatsapp":
        assert message.template_id is not None  # noqa: S101 (a WhatsApp ask names it)
        try:
            template = await broadcasts.template_of(session, brand_id, message.template_id)
        except ProblemError as e:
            if e.status == 404:
                raise ProblemError(422, "unknown_template", "no such template") from None
            raise
        words = words_of(template.components)
    else:
        a = await session.get(ChannelAdaptation, message.adaptation_id)
        if a is None or a.brand_id != brand_id or a.channel != "email":
            raise ProblemError(422, "unknown_adaptation", "no such email")
        if a.format not in EMAIL_FORMATS or a.status != "approved":
            raise ProblemError(422, "adaptation_not_approved", "the email is not approved")
        assert message.account_id is not None  # noqa: S101 (an email ask names it)
        await campaigns.provider(session, brand_id, message.account_id)
        words = words_of(a.copy)
    found = message_problems(words, link)
    if found:
        raise ProblemError(422, "ask_not_allowed", "this message may not ask for reviews", found)


async def rule_of(session: AsyncSession, brand_id: UUID) -> ReviewAskRule | None:
    found: ReviewAskRule | None = await session.scalar(
        select(ReviewAskRule).where(ReviewAskRule.brand_id == brand_id)
    )
    return found


async def required(session: AsyncSession, brand_id: UUID) -> ReviewAskRule:
    row = await rule_of(session, brand_id)
    if row is None:
        raise not_found("review ask rule")
    return row


async def save(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: ReviewAskRuleIn
) -> tuple[ReviewAskRule, bool]:
    await check_message(session, brand_id, body.channel, body.message, body.review_link)
    row = await rule_of(session, brand_id)
    created = row is None
    if row is None:
        row = ReviewAskRule(
            organization_id=ctx.org_id, brand_id=brand_id, version=1, created_by=ctx.user_id
        )
        session.add(row)
    else:
        row.version += 1
    # Any change needs turning on again by a person who may run actions. ``starts_from``
    # stays: orders since the first start are still asked about once each.
    row.status, row.activated_by, row.activated_at = "draft", None, None
    row.paused_reason = None
    row.channel = body.channel
    row.message = body.message.model_dump(mode="json", exclude_none=True)
    row.review_link = body.review_link
    row.delay_hours, row.gap_days = body.delay_hours, body.gap_days
    row.quiet_start, row.quiet_end = body.quiet_start, body.quiet_end
    await session.flush()
    await audit.record(
        session,
        ctx,
        "review_ask_rule.saved",
        "review_ask_rule",
        row.id,
        {
            "brand_id": str(brand_id),
            "version": row.version,
            "channel": row.channel,
            "delay_hours": row.delay_hours,
            "gap_days": row.gap_days,
        },
    )
    await session.refresh(row)
    return row, created


async def set_status(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    status: Literal["active", "paused"],
    key: bytes | None,
) -> ReviewAskRule:
    row = await required(session, brand_id)
    if status == "active":
        if PERMISSION not in ctx.permissions:
            raise ProblemError(
                403,
                "forbidden",
                "missing permission",
                f"turning review asks on needs {PERMISSION!r}",
            )
        # The template or email may have been withdrawn or changed since.
        await check_message(
            session,
            brand_id,
            row.channel,
            AskMessageIn.model_validate(row.message),
            row.review_link,
        )
        now = datetime.now(UTC)
        row.activated_by, row.activated_at = ctx.user_id, now
        row.starts_from = row.starts_from or now
    before, row.status = row.status, status
    row.paused_reason = None
    await session.flush()
    await audit.record(
        session,
        ctx,
        f"review_ask_rule.{status}",
        "review_ask_rule",
        row.id,
        {"brand_id": str(brand_id), "from": before, "version": row.version},
    )
    if status == "active":
        await plan(session, ctx, brand_id, key)
    await session.refresh(row)
    return row


# --- planning -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Planned:
    planned: int
    skipped: int


async def _contacts_by_ref(
    session: AsyncSession, brand_id: UUID, key: bytes, realms: Iterable[str]
) -> dict[tuple[str, str], Contact]:
    """The brand's contacts by the customer references an order naming them carries
    (``commerce.customers.contact_references``), per data realm."""
    out: dict[tuple[str, str], Contact] = {}
    rows = await session.scalars(
        select(Contact)
        .where(
            Contact.brand_id == brand_id,
            Contact.data_realm.in_(sorted(set(realms))),
            (Contact.email.is_not(None)) | (Contact.phone.is_not(None)),
        )
        .order_by(Contact.created_at, Contact.id)
    )
    for c in rows:
        for ref in contact_references(key, c.email, c.phone):
            out.setdefault((ref, c.data_realm), c)
    return out


async def _last_asked(
    session: AsyncSession, brand_id: UUID, contact_ids: Sequence[UUID]
) -> dict[UUID, datetime]:
    if not contact_ids:
        return {}
    rows = await session.execute(
        select(ReviewAsk.contact_id, func.max(ReviewAsk.due_at))
        .where(
            ReviewAsk.brand_id == brand_id,
            ReviewAsk.contact_id.in_(contact_ids),
            ReviewAsk.status.in_(ASKED),
        )
        .group_by(ReviewAsk.contact_id)
    )
    return {cid: at for cid, at in rows if cid is not None}


async def plan(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    key: bytes | None,
    now: datetime | None = None,
) -> Planned:
    """One ask for each order not planned yet since the rule first started, the same way
    for every order. ``key`` is the organization's customer reference key (None: orders
    cannot be matched to contacts yet, so they wait)."""
    now = now or datetime.now(UTC)
    rule = await rule_of(session, brand_id)
    if rule is None or rule.status != "active" or rule.starts_from is None:
        return Planned(0, 0)
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise not_found("brand")
    zone = brand_zone(brand)
    orders = (
        await session.scalars(
            select(CustomerOrder)
            .where(
                CustomerOrder.brand_id == brand_id,
                CustomerOrder.ordered_at >= rule.starts_from,
                counted(),
                ~exists().where(ReviewAsk.order_id == CustomerOrder.id),
            )
            .order_by(CustomerOrder.ordered_at, CustomerOrder.id)
            .limit(MAX_ORDERS)
        )
    ).all()
    if not orders:
        return Planned(0, 0)
    named = [o for o in orders if o.customer_ref is not None]
    if named and key is None:
        # Without the key no order can be matched to its contact: wait rather than skip.
        orders = [o for o in orders if o.customer_ref is None]
    by_ref = (
        await _contacts_by_ref(session, brand_id, key, {o.data_realm for o in named})
        if named and key is not None
        else {}
    )
    found = {
        o.id: by_ref.get((o.customer_ref, o.data_realm)) if o.customer_ref else None for o in orders
    }
    people = list({c.id: c for c in found.values() if c is not None}.values())
    states = await contacts.states(session, people) if people else {}
    last = await _last_asked(session, brand_id, [c.id for c in people])
    gap = timedelta(days=rule.gap_days)
    planned = skipped = 0
    for order in orders:
        contact = found[order.id]
        due = allowed_at(
            order.ordered_at + timedelta(hours=rule.delay_hours),
            zone,
            rule.quiet_start,
            rule.quiet_end,
        )
        why: str | None
        if order.customer_ref is None:
            why = "no_customer"
        elif contact is None:
            why = "no_contact"
        else:
            why = states[contact.id][rule.channel].why
        if why is None and contact is not None:
            before = last.get(contact.id)
            if before is not None and rule.gap_days > 0 and before > due - gap:
                why = "asked_recently"
        if why is None and due < now - TOO_LATE:
            why = "too_late"
        made = await session.scalar(
            insert(ReviewAsk)
            .values(
                id=uuid7(),
                organization_id=ctx.org_id,
                brand_id=brand_id,
                order_id=order.id,
                channel=rule.channel,
                contact_id=None if contact is None else contact.id,
                due_at=due,
                status="skipped" if why else "planned",
                reason=why,
                idempotency_key=f"review-ask:{order.id}",
                rule_version=rule.version,
                data_realm=order.data_realm,
            )
            .on_conflict_do_nothing(index_elements=["order_id"])
            .returning(ReviewAsk.id)
        )
        if made is None:
            continue  # planned by another call at the same time
        if why:
            skipped += 1
        else:
            planned += 1
            if contact is not None:
                last[contact.id] = max(due, last.get(contact.id, due))
    out = Planned(planned, skipped)
    if planned or skipped:
        await audit.record(
            session,
            ctx,
            "review_asks.planned",
            "review_ask_rule",
            rule.id,
            {"planned": planned, "skipped": skipped},
        )
    return out


# --- reading ------------------------------------------------------------------------------


async def counts(session: AsyncSession, brand_id: UUID, since: datetime) -> dict[str, int]:
    """How many asks of each status were due since ``since`` (operational counts)."""
    rows = await session.execute(
        select(ReviewAsk.status, func.count())
        .where(ReviewAsk.brand_id == brand_id, ReviewAsk.due_at >= since)
        .group_by(ReviewAsk.status)
    )
    return {status: int(n) for status, n in rows}


async def asks_of(
    session: AsyncSession, brand_id: UUID, status: str | None, limit: int, offset: int
) -> list[ReviewAsk]:
    stmt = select(ReviewAsk).where(ReviewAsk.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(ReviewAsk.status == status)
    return list(
        (
            await session.scalars(
                stmt.order_by(ReviewAsk.due_at.desc(), ReviewAsk.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


async def orders_arrived(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, keyring: secrets.Keyring
) -> Planned:
    """Plan asks for the orders that arrived, from any source (the signed API, a CSV file,
    a payment link). Opens the customer reference key only when a rule is on."""
    rule = await rule_of(session, brand_id)
    if rule is None or rule.status != "active":
        return Planned(0, 0)
    key = await secrets.opened(session, keyring, "customer_ref_key")
    return await plan(session, ctx, brand_id, key)
