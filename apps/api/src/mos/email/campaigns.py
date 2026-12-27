"""Email campaigns (backlog 6.5.3): written, then sent through the Action Gateway.

A campaign is an approved email adaptation (format ``newsletter`` or ``campaign_email``,
its newest QA passed), the brand's email provider account, a sender at the account's
sending domain and an audience: the contacts who agreed to email, with one of its tags (all
of them with no tags). A person with ``creative.write`` writes it as a draft.

A person with ``actions.execute`` asks to send it. The sending domain must be ready (SPF,
DKIM and DMARC found), the recipients are chosen then from the contacts reachable by email
of the campaign's realm (``mos.contacts.service.reachable_clause``), and one ``email.send``
gateway request decides the whole campaign with its recipient count, asked as that person.
The EmailCampaign workflow then sends it in batches (``mos.email.sending``): each batch
reads consent and the suppression list again, and redeems its own single-use execution, so
a pause or a voided approval stops the batches that have not gone yet.

A campaign made on demo data goes only through a demo account, and a campaign through a
demo account (the simulated provider) only to demo contacts, so simulated sends and their
events never touch a live contact.

Email extras (Reach review idea 5):

- A set send time (``send_at``, 10 minutes to 60 days ahead): the recipients are chosen and
  the gateway decides when the person asks, as for a send now; the workflow's first batch
  waits for the time. Cancelling stops it before anything goes. A campaign whose approval
  or pause held it more than a day past its time is not sent late: it fails and says so.
- A second subject line (``subject_b``): when the send is asked, the recipients are split
  at random into two halves of equal size (one apart at most); half get the email's own
  subject (variant ``a``), half the second (``b``). Both subjects and their hashes are in
  the gateway request. ``variants`` counts what happened to each half. Opens are not
  measured (no tracking image), so no winner is picked automatically.
- Test sends to the person asking are ``mos.email.proofs``.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import Account, Connector, EmailSender, SendingDomain
from mos.contacts import addresses
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.creative.models import ChannelAdaptation
from mos.email.models import (
    EVENT_KINDS,
    FORMATS,
    IN_FLIGHT,
    MAX_CONTACT_IDS,
    MAX_RECIPIENTS,
    MAX_SUBJECT,
    MAX_TAGS,
    MESSAGE_STATUSES,
    VARIANTS,
    CampaignMessage,
    EmailCampaign,
    MessageEvent,
)
from mos.governance import service as gateway
from mos.integrations import service as integrations
from mos.integrations.credentials import CredentialAccess
from mos.integrations.models import IntegrationAccount
from mos.measurement import emails as email_numbers
from mos.outbox import service as outbox
from mos.planning.models import CalendarEntry
from mos.plans import features
from mos.tenancy.models import Brand

ACTION: Final = "email.send"
DEPARTMENT: Final = "website_seo"
CHANNEL: Final = "email"
MAX_NAME: Final = 200
MAX_FROM_NAME: Final = 100
_LOCAL: Final = re.compile(r"^[a-z0-9](?:[a-z0-9._+-]{0,62}[a-z0-9])?$")
# How far ahead a send time may be set.
SOONEST: Final = timedelta(minutes=10)
LATEST: Final = timedelta(days=60)


@dataclass(frozen=True)
class CampaignIn:
    name: str
    adaptation_id: UUID
    account_id: UUID
    # The part before the @; the domain is the account's sending domain.
    from_local: str
    from_name: str | None = None
    reply_to: str | None = None
    audience_tags: list[str] = field(default_factory=list)
    # Only these contacts (a send planned for named people, mos.recovery); never from a person.
    contact_ids: list[UUID] | None = None
    # A second subject line to test against the email's own.
    subject_b: str | None = None


@dataclass(frozen=True)
class Requested:
    campaign: EmailCampaign
    created: bool


@dataclass(frozen=True)
class Preflight:
    domain: SendingDomain
    audience: int


def person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person writes and sends campaigns")
    return ctx.user_id


def content_of(adaptation: ChannelAdaptation) -> dict[str, str]:
    copy = dict(adaptation.copy)
    return {f: str(copy.get(f) or "") for f in ("subject", "preheader", "text")}


def content_hash(content: dict[str, str]) -> str:
    body = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def variant_content(
    row: EmailCampaign, content: dict[str, str], variant: str | None
) -> dict[str, str]:
    """The content one recipient gets: the second subject line for variant b."""
    if variant == "b" and row.subject_b is not None:
        return {**content, "subject": row.subject_b}
    return content


def variant_hash(row: EmailCampaign, variant: str | None) -> str:
    if variant == "b" and row.content_hash_b is not None:
        return row.content_hash_b
    return row.content_hash


def _subject_b(value: str | None, content: dict[str, str]) -> str | None:
    if value is None or not value.strip():
        return None
    subject = _text(value, MAX_SUBJECT, "the second subject line")
    if subject.casefold() == " ".join(content["subject"].split()).casefold():
        raise ProblemError(
            422, "same_subject", "the second subject line is the same as the email's own"
        )
    return subject


def split(campaign_id: UUID, recipients: list[UUID]) -> dict[UUID, str]:
    """Each recipient's subject line: a random-looking but repeatable order (by a hash of
    the campaign and contact), alternating a and b, so the halves differ by one at most."""
    ordered = sorted(
        recipients, key=lambda c: hashlib.sha256(f"{campaign_id}:{c}".encode()).hexdigest()
    )
    return {c: VARIANTS[i % 2] for i, c in enumerate(ordered)}


def send_time(value: datetime | None, now: datetime) -> datetime | None:
    """A set send time, checked: 10 minutes to 60 days ahead, with a time zone."""
    if value is None:
        return None
    if value.tzinfo is None:
        raise ProblemError(422, "send_time_invalid", "the send time needs a time zone")
    if value < now + SOONEST:
        raise ProblemError(
            422, "send_time_too_soon", "a set send time is at least 10 minutes from now"
        )
    if value > now + LATEST:
        raise ProblemError(422, "send_time_too_late", "a set send time is at most 60 days from now")
    return value.astimezone(UTC)


async def event(
    session: AsyncSession, ctx: OrgContext, row: EmailCampaign, event: str, **data: object
) -> None:
    body = {
        "status": row.status,
        "reason": row.reason,
        "adaptation_id": str(row.adaptation_id),
        "integration_account_id": str(row.integration_account_id),
        "recipient_count": row.recipient_count,
        "batches": row.batches,
        **data,
    }
    await audit.record(session, ctx, event, "email_campaign", row.id, body)
    await outbox.emit(session, ctx, event, "email_campaign", row.id, body, brand_id=row.brand_id)


async def provider(session: AsyncSession, brand_id: UUID, account_id: UUID) -> IntegrationAccount:
    row = await integrations.get_account(session, brand_id, account_id)
    if row.status == "revoked":
        raise ProblemError(409, "account_revoked", "this account is no longer connected")
    if integrations.connector_for(row.platform).profile.email is None:
        raise ProblemError(422, "not_an_email_provider", "this account does not send email")
    return row


async def domain_of(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    credentials: CredentialAccess | None = None,
) -> SendingDomain:
    async def reading(connector: Connector, acct: Account) -> SendingDomain:
        return await cast("EmailSender", connector).domain(acct)

    return await integrations.read(session, ctx, account, reading, credentials=credentials)


def _tags(values: list[str]) -> list[str]:
    tags = sorted(contacts.tags_of(values))
    if len(tags) > MAX_TAGS:
        raise ProblemError(422, "validation_failed", f"an audience has up to {MAX_TAGS} tags")
    return tags


def _named(ids: list[UUID] | None) -> list[UUID] | None:
    if ids is None:
        return None
    unique = sorted(set(ids))
    if not 1 <= len(unique) <= MAX_CONTACT_IDS:
        raise ProblemError(
            422, "validation_failed", f"a send to named contacts names 1 to {MAX_CONTACT_IDS}"
        )
    return unique


def _text(value: str, limit: int, what: str) -> str:
    text = " ".join(value.split())
    if not text or len(text) > limit:
        raise ProblemError(422, "validation_failed", f"{what} needs 1 to {limit} characters")
    return text


async def _adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID
) -> ChannelAdaptation:
    adaptation = await adaptations.get(session, brand_id, adaptation_id)
    if adaptation.channel != CHANNEL or adaptation.format not in FORMATS:
        raise ProblemError(422, "not_an_email", "the adaptation is not an email")
    if adaptation.status != "approved":
        raise ProblemError(409, "adaptation_not_approved", "only an approved email is sent")
    if not await creative_qa.passed(session, "channel_adaptation", adaptation.id):
        raise ProblemError(409, "qa_not_passed", "the email's newest QA has not passed")
    content = content_of(adaptation)
    if not content["subject"] or not content["text"]:
        raise ProblemError(422, "email_incomplete", "the email needs a subject and a text")
    return adaptation


def _realm(adaptation: ChannelAdaptation, account: IntegrationAccount) -> str:
    if adaptation.data_realm == "demo" and account.data_realm != "demo":
        raise ProblemError(
            422, "realm_mismatch", "email made on demo data goes only through a demo account"
        )
    return "demo" if account.data_realm == "demo" else adaptation.data_realm


async def create(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    body: CampaignIn,
    credentials: CredentialAccess | None = None,
) -> EmailCampaign:
    await features.require(session, ctx.org_id, "campaigns")
    user = person(ctx)
    adaptation = await _adaptation(session, brand_id, body.adaptation_id)
    account = await provider(session, brand_id, body.account_id)
    realm = _realm(adaptation, account)
    local = body.from_local.strip().lower()
    if not _LOCAL.match(local):
        raise ProblemError(
            422, "invalid_sender", "the sender is letters, digits and . _ + - before the @"
        )
    domain = await domain_of(session, ctx, account, credentials)
    reply_to = None
    if body.reply_to:
        try:
            reply_to = addresses.email(body.reply_to)
        except addresses.AddressError:
            raise ProblemError(422, "invalid_email", "the reply-to address is not valid") from None
    brand = await session.scalar(select(Brand.name).where(Brand.id == brand_id))
    content = content_of(adaptation)
    subject_b = _subject_b(body.subject_b, content)
    row = EmailCampaign(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=_text(body.name, MAX_NAME, "the name"),
        adaptation_id=adaptation.id,
        integration_account_id=account.id,
        from_name=_text(body.from_name or brand or "", MAX_FROM_NAME, "the sender's name"),
        from_address=f"{local}@{domain.domain}",
        reply_to=reply_to,
        audience_tags=_tags(body.audience_tags),
        contact_ids=_named(body.contact_ids),
        content_hash=content_hash(content),
        subject_b=subject_b,
        content_hash_b=(
            content_hash({**content, "subject": subject_b}) if subject_b is not None else None
        ),
        status="draft",
        created_by=user,
        recipient_count=0,
        batches=0,
        data_realm=realm,
    )
    session.add(row)
    await session.flush()
    await event(session, ctx, row, "email.campaign.created")
    return row


async def get(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> EmailCampaign:
    row = await session.get(EmailCampaign, campaign_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("email campaign")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[EmailCampaign]:
    stmt = select(EmailCampaign).where(EmailCampaign.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(EmailCampaign.status == status)
    rows = await session.scalars(
        stmt.order_by(EmailCampaign.created_at.desc(), EmailCampaign.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def counts(session: AsyncSession, campaign_id: UUID) -> dict[str, int]:
    rows = await session.execute(
        select(CampaignMessage.status, func.count())
        .where(CampaignMessage.campaign_id == campaign_id)
        .group_by(CampaignMessage.status)
    )
    found = {status: n for status, n in rows}
    return {s: found.get(s, 0) for s in MESSAGE_STATUSES}


async def counts_of(session: AsyncSession, campaign_ids: list[UUID]) -> dict[UUID, dict[str, int]]:
    """:func:`counts` for many campaigns in one grouped query (a list page)."""
    if not campaign_ids:
        return {}
    rows = await session.execute(
        select(CampaignMessage.campaign_id, CampaignMessage.status, func.count())
        .where(CampaignMessage.campaign_id.in_(campaign_ids))
        .group_by(CampaignMessage.campaign_id, CampaignMessage.status)
    )
    found: dict[UUID, dict[str, int]] = {}
    for campaign_id, status, n in rows:
        found.setdefault(campaign_id, {})[status] = n
    return {c: {s: found.get(c, {}).get(s, 0) for s in MESSAGE_STATUSES} for c in campaign_ids}


async def unsubscribed(session: AsyncSession, brand_id: UUID, campaign_id: UUID) -> int:
    """People who unsubscribed through this campaign's own link (t2-12): one per message,
    however often its link was used."""
    found = await session.scalar(
        select(func.count(func.distinct(MessageEvent.message_id)))
        .join(CampaignMessage, CampaignMessage.id == MessageEvent.message_id)
        .where(
            CampaignMessage.brand_id == brand_id,
            MessageEvent.campaign_id == campaign_id,
            MessageEvent.kind == "unsubscribe",
        )
    )
    return int(found or 0)


async def audience(session: AsyncSession, row: EmailCampaign) -> list[UUID]:
    """The contacts the campaign would go to now."""
    return await contacts.reachable_ids(
        session,
        row.brand_id,
        "email",
        row.audience_tags,
        realm=row.data_realm,
        only=row.contact_ids,
    )


async def numbers(
    session: AsyncSession, brand_id: UUID, campaign_id: UUID, *, today: date
) -> email_numbers.CampaignNumbers:
    """A campaign's delivery, bounce and complaint rates (backlog 6.5.6), from the provider
    account's measurement source. A campaign that has not sent anything has none, and says
    why."""
    row = await get(session, brand_id, campaign_id)
    if row.batches == 0:
        return email_numbers.none_read("Numbers are read once the campaign's first batch goes.")
    account = await session.get(IntegrationAccount, row.integration_account_id)
    if account is None or account.data_source_id is None:
        return email_numbers.none_read("This provider account does not report numbers.")
    return await email_numbers.campaign_numbers(
        session,
        brand_id,
        data_source_id=account.data_source_id,
        campaign_ref=str(row.id),
        today=today,
    )


async def preflight(
    session: AsyncSession,
    ctx: OrgContext,
    row: EmailCampaign,
    credentials: CredentialAccess | None = None,
) -> Preflight:
    account = await provider(session, row.brand_id, row.integration_account_id)
    domain = await domain_of(session, ctx, account, credentials)
    return Preflight(domain, len(await audience(session, row)))


async def _planning_campaign(session: AsyncSession, adaptation_id: UUID) -> UUID | None:
    """The planning campaign the email belongs to, so pausing that campaign stops it."""
    return await session.scalar(
        select(CalendarEntry.campaign_id)
        .join(ChannelAdaptation, ChannelAdaptation.calendar_entry_id == CalendarEntry.id)
        .where(ChannelAdaptation.id == adaptation_id)
    )


async def request_send(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    campaign_id: UUID,
    idempotency_key: str,
    credentials: CredentialAccess | None = None,
    send_at: datetime | None = None,
) -> Requested:
    """Choose the recipients and ask the gateway once for the whole campaign; the
    EmailCampaign workflow sends it, at ``send_at`` when set. The same key for the same
    campaign returns it again."""
    user = person(ctx)
    existing = await session.scalar(
        select(EmailCampaign).where(EmailCampaign.idempotency_key == idempotency_key)
    )
    if existing is not None:
        # A replay answers only for the brand in the path: another brand's campaign is not
        # found here, as it would be without the key.
        if existing.brand_id != brand_id:
            raise not_found("email campaign")
        if existing.id != campaign_id:
            raise ProblemError(409, "idempotency_conflict", "this key was used for another send")
        return Requested(existing, created=False)
    row = await session.get(EmailCampaign, campaign_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("email campaign")
    if row.status != "draft":
        raise ProblemError(409, "already_sent", f"the campaign is {row.status}")
    adaptation = await _adaptation(session, brand_id, row.adaptation_id)
    content = content_of(adaptation)
    if content_hash(content) != row.content_hash:
        raise ProblemError(409, "content_changed", "the email changed; write the campaign again")
    scheduled = send_time(send_at, datetime.now(UTC))
    account = await provider(session, brand_id, row.integration_account_id)
    if account.status != "connected":
        raise ProblemError(
            409, "account_not_connected", f"the {account.display_name} account is {account.status}"
        )
    domain = await domain_of(session, ctx, account, credentials)
    if not domain.ready:
        raise ProblemError(
            409,
            "domain_not_ready",
            f"the sending domain {domain.domain} is not ready: {domain.detail}",
        )
    if row.from_address.rpartition("@")[2] != domain.domain:
        raise ProblemError(
            409, "domain_changed", f"the account sends from {domain.domain} now; write it again"
        )
    recipients = await audience(session, row)
    if not recipients:
        raise ProblemError(422, "no_recipients", "no contact in the audience agrees to email now")
    if len(recipients) > MAX_RECIPIENTS:
        raise ProblemError(
            422, "too_many_recipients", f"a campaign goes to at most {MAX_RECIPIENTS} contacts"
        )
    target: dict[str, Any] = {
        "email_campaign_id": str(row.id),
        "integration_account_id": str(account.id),
        "platform": account.platform,
    }
    planned = await _planning_campaign(session, adaptation.id)
    if planned is not None:
        target["campaign_id"] = str(planned)
    submitted = await gateway.submit(
        session,
        ctx,
        gateway.ActionRequestIn(
            brand_id=brand_id,
            action_type=ACTION,
            department=DEPARTMENT,
            idempotency_key=f"email-campaign:{row.id}",
            payload={
                "email_campaign_id": str(row.id),
                "content_hash": row.content_hash,
                "subject": content["subject"],
                "from_address": row.from_address,
                "recipients": len(recipients),
                "audience_tags": list(row.audience_tags),
                **({"send_at": scheduled.isoformat()} if scheduled is not None else {}),
                **(
                    {"subject_b": row.subject_b, "content_hash_b": row.content_hash_b}
                    if row.subject_b is not None
                    else {}
                ),
            },
            channel=CHANNEL,
            target_ref=target,
        ),
        gateway.user_requester(ctx),
        integrations=integrations.AccountIntegrations(),
    )
    asked = submitted.request
    now = datetime.now(UTC)
    row.requested_by = user
    row.requested_at = now
    row.idempotency_key = idempotency_key
    row.action_request_id = asked.id
    row.recipient_count = len(recipients)
    row.send_at = scheduled
    if asked.decision == "deny":
        reasons = "; ".join(str(r.get("message")) for r in asked.reasons)
        row.status = "failed"
        row.reason = f"Your controls stopped it: {reasons}"[:1000]
        row.finished_at = now
        await session.flush()
        await event(session, ctx, row, "email.campaign.failed")
        return Requested(row, created=True)
    row.status = "queued" if asked.decision == "allow" else "awaiting_approval"
    await session.flush()
    variants = split(row.id, recipients) if row.subject_b is not None else {}
    session.add_all(
        CampaignMessage(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            campaign_id=row.id,
            contact_id=contact_id,
            status="pending",
            variant=variants.get(contact_id),
        )
        for contact_id in recipients
    )
    await session.flush()
    await event(
        session,
        ctx,
        row,
        "email.campaign.queued",
        decision=asked.decision,
        send_at=scheduled.isoformat() if scheduled is not None else None,
        subjects=2 if row.subject_b is not None else 1,
    )
    return Requested(row, created=True)


NO_ANSWER: Final = "the attempt that sent it ended before its answer was recorded"


def record(message: CampaignMessage, status: str, ref: str | None, error: str | None) -> None:
    """A message's outcome from the provider."""
    message.status = status
    message.provider_ref = ref
    message.error = error[:500] if error else None
    if status in ("sent", "unknown") and message.sent_at is None:
        message.sent_at = datetime.now(UTC)


async def settle_unanswered(session: AsyncSession, row: EmailCampaign) -> int:
    """Messages left ``sending`` by an attempt that ended before recording the answer: they
    may have gone, so they are unknown and never sent again."""
    left = list(
        await session.scalars(
            select(CampaignMessage)
            .where(CampaignMessage.campaign_id == row.id, CampaignMessage.status == "sending")
            .order_by(CampaignMessage.id)
            .with_for_update()
        )
    )
    for message in left:
        record(message, "unknown", None, NO_ANSWER)
    await session.flush()
    return len(left)


async def skip_pending(session: AsyncSession, row: EmailCampaign, why: str) -> int:
    pending = await session.scalars(
        select(CampaignMessage)
        .where(CampaignMessage.campaign_id == row.id, CampaignMessage.status == "pending")
        .with_for_update()
    )
    count = 0
    for message in pending:
        message.status = "skipped"
        message.skip_reason = why[:200]
        count += 1
    await session.flush()
    return count


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, campaign_id: UUID
) -> EmailCampaign:
    """Stop a campaign: no batch goes out after this (one already with the provider does)."""
    person(ctx)
    row = await session.get(EmailCampaign, campaign_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("email campaign")
    if row.status not in ("draft", *IN_FLIGHT):
        raise ProblemError(409, "not_cancellable", f"the campaign is {row.status}")
    # What is still sending may have gone (an attempt ended before recording the answer),
    # so it is unknown, never sent again.
    await settle_unanswered(session, row)
    skipped = await skip_pending(session, row, "the campaign was cancelled")
    row.status = "cancelled"
    row.reason = "Cancelled by a person."
    row.finished_at = datetime.now(UTC)
    await session.flush()
    await event(session, ctx, row, "email.campaign.cancelled", skipped=skipped)
    return row


@dataclass(frozen=True)
class MessageRow:
    message: CampaignMessage
    email: str | None
    name: str | None
    # What happened after it was sent: the kinds of event on it, in EVENT_KINDS order.
    events: tuple[str, ...] = ()


async def messages(
    session: AsyncSession,
    campaign_id: UUID,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MessageRow]:
    stmt = (
        select(CampaignMessage, Contact.email, Contact.name)
        .join(Contact, Contact.id == CampaignMessage.contact_id)
        .where(CampaignMessage.campaign_id == campaign_id)
    )
    if status is not None:
        stmt = stmt.where(CampaignMessage.status == status)
    rows = (
        await session.execute(stmt.order_by(CampaignMessage.id).limit(limit).offset(offset))
    ).all()
    kinds: dict[UUID, set[str]] = {}
    if rows:
        found = await session.execute(
            select(MessageEvent.message_id, MessageEvent.kind)
            .where(
                MessageEvent.campaign_id == campaign_id,
                MessageEvent.message_id.in_([m.id for m, _, _ in rows]),
            )
            .distinct()
        )
        for message_id, kind in found:
            kinds.setdefault(message_id, set()).add(kind)
    return [
        MessageRow(m, email, name, tuple(k for k in EVENT_KINDS if k in kinds.get(m.id, ())))
        for m, email, name in rows
    ]


@dataclass(frozen=True)
class VariantCounts:
    """What happened to the recipients who got one subject line: counts of our own records
    (messages and the events providers reported), not rates."""

    variant: str
    subject: str
    recipients: int
    sent: int
    # None until the provider has reported any event on the campaign: missing is not zero.
    delivered: int | None
    bounced: int | None
    complained: int | None
    unsubscribed: int


async def variants(session: AsyncSession, row: EmailCampaign) -> list[VariantCounts]:
    """Each subject line's half of a campaign that tests two; none for one subject."""
    if row.subject_b is None:
        return []
    adaptation = await session.get(ChannelAdaptation, row.adaptation_id)
    assert adaptation is not None  # noqa: S101 (composite FK)
    subjects = {"a": content_of(adaptation)["subject"], "b": row.subject_b}
    messages = await session.execute(
        select(CampaignMessage.variant, CampaignMessage.status, func.count())
        .where(CampaignMessage.campaign_id == row.id)
        .group_by(CampaignMessage.variant, CampaignMessage.status)
    )
    by_status: dict[tuple[str | None, str], int] = {(v, st): n for v, st, n in messages}
    # Messages with at least one event of the kind (a message counts once per kind).
    events = await session.execute(
        select(
            CampaignMessage.variant,
            MessageEvent.kind,
            func.count(func.distinct(MessageEvent.message_id)),
        )
        .join(MessageEvent, MessageEvent.message_id == CampaignMessage.id)
        .where(CampaignMessage.campaign_id == row.id, MessageEvent.campaign_id == row.id)
        .group_by(CampaignMessage.variant, MessageEvent.kind)
    )
    by_kind: dict[tuple[str | None, str], int] = {(v, k): n for v, k, n in events}
    # Unsubscribes come from our own link; the other kinds only from the provider's report.
    reported = any(k != "unsubscribe" for _, k in by_kind)

    def provider(v: str, kind: str) -> int | None:
        return by_kind.get((v, kind), 0) if reported else None

    out: list[VariantCounts] = []
    for v in VARIANTS:
        out.append(
            VariantCounts(
                variant=v,
                subject=subjects[v],
                recipients=sum(n for (var, _), n in by_status.items() if var == v),
                sent=by_status.get((v, "sent"), 0) + by_status.get((v, "unknown"), 0),
                delivered=provider(v, "delivery"),
                bounced=provider(v, "bounce"),
                complained=provider(v, "complaint"),
                unsubscribed=by_kind.get((v, "unsubscribe"), 0),
            )
        )
    return out
