"""What happens to campaign messages after the provider took them (backlog 6.5.4).

Provider events arrive with the email account's sync (resource ``email_events``): the
connector worker reads them from the provider (for SES, the configuration set's event
destination), never by a public webhook, and ``ingest`` records each once by the
provider's event id. A message whose answer was lost is ``unknown`` until the provider
reports on it, and then ``sent``. A permanent bounce or a complaint suppresses the address
for the whole organization (``hard_bounce``, ``complaint``), so no later batch or campaign
reaches it; a transient bounce is only recorded. Events from a simulated provider never
suppress an address a live contact has.

Our own unsubscribe link (``mos.email.unsubscribe``) opts the contact out of email, which
suppresses the address too (``unsubscribe``), and records an ``unsubscribe`` event on the
message once. Opening the page changes nothing: only its button, or the one-click POST
that mail clients send (RFC 8058), does.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.connectors.sdk import EmailEvent
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import not_found
from mos.email import campaigns
from mos.email.models import (
    CampaignMessage,
    EmailCampaign,
    MessageEvent,
    TestSend,
    parse_key,
)
from mos.integrations.models import IntegrationAccount
from mos.tenancy.models import Brand, Organization


@dataclass
class Ingested:
    recorded: int = 0
    duplicates: int = 0
    # Not one of ours, or not a message this account sent.
    unmatched: int = 0
    settled: int = 0
    suppressed: int = 0


async def _record(
    session: AsyncSession,
    message: CampaignMessage,
    kind: str,
    provider_event_id: str,
    occurred_at: datetime,
    bounce_type: str | None = None,
    detail: str | None = None,
) -> bool:
    """True when the event is new for the message."""
    inserted = await session.scalar(
        insert(MessageEvent)
        .values(
            organization_id=message.organization_id,
            brand_id=message.brand_id,
            campaign_id=message.campaign_id,
            message_id=message.id,
            kind=kind,
            bounce_type=bounce_type,
            provider_event_id=provider_event_id[:200],
            occurred_at=occurred_at,
            detail=detail[:300] if detail else None,
        )
        .on_conflict_do_nothing(index_elements=["message_id", "provider_event_id"])
        .returning(MessageEvent.id)
    )
    return inserted is not None


def _suppression_reason(event: EmailEvent) -> str | None:
    if event.kind == "complaint":
        return "complaint"
    if event.kind == "bounce" and event.bounce_type == "permanent":
        return "hard_bounce"
    return None


async def _suppress(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    message: CampaignMessage,
    reason: str,
) -> bool:
    contact = await session.get(Contact, message.contact_id)
    assert contact is not None  # noqa: S101 (composite FK)
    if contact.email_hash is None:
        return False
    if account.data_realm != "live" and await contacts.held_by_live_contact(
        session, "email", contact.email_hash
    ):
        return False
    return await contacts.suppress(
        session,
        ctx,
        "email",
        contact.email_hash,
        reason,
        f"email-campaign:{message.campaign_id}",
        message.brand_id,
    )


async def ingest(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    events: Sequence[EmailEvent],
) -> Ingested:
    """Record the provider's events for this account's messages."""
    out = Ingested()
    campaigns_of_account: dict[UUID, bool] = {}
    for event in events:
        named = parse_key(event.message_key)
        if named is None:
            out.unmatched += 1
            continue
        campaign_id, contact_id = named
        if campaign_id not in campaigns_of_account:
            owner = await session.scalar(
                select(EmailCampaign.integration_account_id).where(EmailCampaign.id == campaign_id)
            )
            campaigns_of_account[campaign_id] = owner == account.id
        message = (
            await session.scalar(
                select(CampaignMessage)
                .where(
                    CampaignMessage.campaign_id == campaign_id,
                    CampaignMessage.contact_id == contact_id,
                )
                .with_for_update()
            )
            if campaigns_of_account[campaign_id]
            else None
        )
        if message is None or message.status in ("pending", "skipped"):
            out.unmatched += 1
            continue
        new = await _record(
            session,
            message,
            event.kind,
            event.provider_event_id,
            event.occurred_at,
            event.bounce_type,
            event.detail,
        )
        if not new:
            out.duplicates += 1
            continue
        out.recorded += 1
        if message.status in ("unknown", "sending"):
            # The provider reports on it, so it went.
            ref = message.provider_ref or (event.provider_ref or "")[:200] or None
            campaigns.record(message, "sent", ref, None)
            out.settled += 1
        reason = _suppression_reason(event)
        if reason is not None and await _suppress(session, ctx, account, message, reason):
            out.suppressed += 1
    await session.flush()
    if events:
        await audit.record(
            session,
            ctx,
            "email.events_recorded",
            "integration_account",
            account.id,
            {
                "recorded": out.recorded,
                "duplicates": out.duplicates,
                "unmatched": out.unmatched,
                "settled": out.settled,
                "suppressed": out.suppressed,
            },
        )
    return out


# --- unsubscribe links ------------------------------------------------------------------


@dataclass(frozen=True)
class Unsubscribe:
    brand: str
    # The suppression covers the whole organization, so the page names it too.
    organization: str
    # The address with most of its local part hidden, so the page names whose it is.
    address: str
    unsubscribed: bool
    # "Subscribe me again" can work: only their own unsubscribe stops the address, not a
    # bounce, a spam complaint or a person's do-not-contact entry (t3-8).
    can_rejoin: bool = False
    # The link of a test copy a team member sent themselves: it changes nothing (t3-7).
    test: bool = False


def hint(address: str) -> str:
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}"


async def _target(session: AsyncSession, message_id: UUID) -> tuple[CampaignMessage, Contact]:
    message = await session.get(CampaignMessage, message_id)
    if message is None:
        raise not_found("unsubscribe link")
    contact = await session.get(Contact, message.contact_id)
    if contact is None or contact.email is None or contact.email_hash is None:
        raise not_found("unsubscribe link")
    return message, contact


async def _campaign_words(session: AsyncSession, message: CampaignMessage) -> str:
    """The campaign as a person reads it in consent evidence: its name, not its id."""
    name = await session.scalar(
        select(EmailCampaign.name).where(
            EmailCampaign.organization_id == message.organization_id,
            EmailCampaign.id == message.campaign_id,
        )
    )
    return f"the email campaign “{name}”" if name else "an email campaign"


async def _state(session: AsyncSession, message: CampaignMessage, contact: Contact) -> Unsubscribe:
    assert contact.email is not None  # noqa: S101 (checked by _target)
    brand = await session.scalar(select(Brand.name).where(Brand.id == message.brand_id)) or ""
    consent = (await contacts.current_consent(session, [contact.id], "email")).get(contact.id)
    blocked = await contacts.suppressed(session, "email", [contact.email_hash or ""])
    done = bool(blocked) or (consent is not None and consent.status == "opted_out")
    own = all(reason == contacts.OPT_OUT_REASON["email"] for reason in blocked.values())
    organization = (
        await session.scalar(
            select(Organization.name).where(Organization.id == message.organization_id)
        )
        or ""
    )
    return Unsubscribe(brand, organization, hint(contact.email), done, done and own)


async def _test_copy(session: AsyncSession, message_id: UUID) -> Unsubscribe | None:
    """The state a test copy's link shows (``mos.email.proofs``): nothing to unsubscribe,
    since it went to a team member who asked for it, so every use of it changes nothing and
    says so (t3-7). None when the id is not a test send's."""
    test = await session.get(TestSend, message_id)
    if test is None:
        return None
    brand = await session.scalar(select(Brand.name).where(Brand.id == test.brand_id)) or ""
    organization = (
        await session.scalar(
            select(Organization.name).where(Organization.id == test.organization_id)
        )
        or ""
    )
    return Unsubscribe(brand, organization, "", False, test=True)


async def look(session: AsyncSession, message_id: UUID) -> Unsubscribe:
    """What the unsubscribe page shows; changes nothing."""
    if (copy := await _test_copy(session, message_id)) is not None:
        return copy
    message, contact = await _target(session, message_id)
    return await _state(session, message, contact)


async def unsubscribe(
    session: AsyncSession, ctx: OrgContext, message_id: UUID, *, one_click: bool
) -> Unsubscribe:
    """Opt the message's contact out of the brand's email; doing it again changes nothing.
    A test copy's link changes nothing (its one-click POST is answered, not refused)."""
    if (copy := await _test_copy(session, message_id)) is not None:
        return copy
    message, contact = await _target(session, message_id)
    now = datetime.now(UTC)
    consent = (await contacts.current_consent(session, [contact.id], "email")).get(contact.id)
    # Recorded also when a bounce or a person suppressed the address before: they asked.
    if consent is None or consent.status != "opted_out":
        how = "one-click unsubscribe" if one_click else "unsubscribe page"
        await contacts.record_consent(
            session,
            ctx,
            contact,
            contacts.ConsentIn(
                "email",
                "opted_out",
                "unsubscribe",
                f"{how} of {await _campaign_words(session, message)}",
            ),
            methods=("unsubscribe",),
            source_ref=f"email-campaign:{message.campaign_id}",
        )
    await _record(session, message, "unsubscribe", f"unsubscribe:{message.id}", now)
    await session.flush()
    return replace(await _state(session, message, contact), unsubscribed=True)


async def resubscribe(session: AsyncSession, ctx: OrgContext, message_id: UUID) -> Unsubscribe:
    """The person who unsubscribed takes it back from the same page ("Subscribe me again",
    owner 2026-12-23: "They can add themselves again"); doing it again changes nothing. Only
    an unsubscribe of theirs is taken back: a bounce, a spam complaint or a person's entry
    on the do-not-contact list stays (``contacts.rejoin``)."""
    if (copy := await _test_copy(session, message_id)) is not None:
        return copy
    message, contact = await _target(session, message_id)
    await contacts.rejoin(
        session,
        ctx,
        contact,
        "email",
        "resubscribe",
        f"subscribed again on the unsubscribe page of {await _campaign_words(session, message)}",
        source_ref=f"email-campaign:{message.campaign_id}",
    )
    await session.flush()
    return await _state(session, message, contact)
