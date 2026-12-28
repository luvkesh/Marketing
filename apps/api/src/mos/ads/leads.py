"""People ads bring (Form Funnel and Chat-Click Ads), kept as ``ad_lead`` rows and as the
brand's contacts.

* A form lead (``LeadRead``, from the Meta ad account's ``ad_leads`` sync) becomes the
  contact with the phone or email it gave (made when there is none, source ``ad_form``),
  then one ``ad_lead`` row. The contact details stay on the contact; ``answers`` keeps the
  rest. Consent is recorded only when the person ticked the form's consent box, for the
  channel the form named, and never for an address the organization has suppressed.
  Sending a form is not by itself consent to marketing.
* A chat start is the first message a person sent through a click-to-WhatsApp ad
  (``InboundMessage.ad_ref``): one ``ad_lead`` row per ad and person, whatever they send
  after. No consent: writing to the brand is not consent to marketing.

Each lead is linked to the product's campaign by its ad (a form by the form the product
made, a chat by the ad's platform id); a lead from an ad made in Ads Manager is kept with
no campaign. Rows are written once per platform id (a lead read twice is kept once), each
with an audit event and an outbox event (``ads.lead.received``). Lead Hunter is told by
the caller (``mos.orchestration``, ``mos.api``), which sits above both.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Date, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.ads import groups
from mos.ads.models import AdCampaign, AdLead, Advertisement
from mos.audit import service as audit
from mos.connectors import ads as ad_rules
from mos.connectors.sdk import InboundMessage, LeadRead, PermanentError
from mos.contacts import service as contacts
from mos.contacts.models import Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.ids import uuid7
from mos.integrations.models import IntegrationAccount
from mos.outbox import service as outbox

logger = logging.getLogger(__name__)

RECEIVED: Final = "ads.lead.received"
FORM: Final = "form"
CHAT: Final = "chat"
# Answers that are the contact's own details (kept on the contact, not on the lead).
CONTACT_ANSWERS: Final = frozenset({"full_name", "email", "phone"})
MAX_ANSWER: Final = 500
MAX_ANSWERS: Final = 10


@dataclass(frozen=True)
class Kept:
    """A lead kept for the first time: its row and the campaign's name (None: an ad made
    outside the product)."""

    lead: AdLead
    campaign_name: str | None


def _answers(read: Mapping[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in read.items():
        if key in CONTACT_ANSWERS or len(out) >= MAX_ANSWERS:
            continue
        text = " ".join(str(value).split())[:MAX_ANSWER]
        if text:
            out[str(key)[:80]] = text
    return out


async def _keep(session: AsyncSession, ctx: OrgContext, row: dict[str, Any]) -> AdLead | None:
    """Inserts the lead unless its platform id is already kept on this account."""
    made = await session.scalar(
        insert(AdLead)
        .values(id=uuid7(), organization_id=ctx.org_id, **row)
        .on_conflict_do_nothing(index_elements=["integration_account_id", "platform_lead_id"])
        .returning(AdLead.id)
    )
    if made is None:
        return None
    return await session.get(AdLead, made)


async def _record(session: AsyncSession, ctx: OrgContext, lead: AdLead) -> None:
    data = {
        "kind": lead.kind,
        "ad_campaign_id": str(lead.ad_campaign_id) if lead.ad_campaign_id else None,
        "contact_id": str(lead.contact_id) if lead.contact_id else None,
        "consented": lead.consented,
    }
    await audit.record(session, ctx, RECEIVED, "ad_lead", lead.id, data)
    await outbox.emit(session, ctx, RECEIVED, "ad_lead", lead.id, data, brand_id=lead.brand_id)


async def _form_ads(
    session: AsyncSession, account: IntegrationAccount, form_refs: set[str]
) -> dict[str, tuple[Advertisement, AdCampaign]]:
    """The product's ads (on this ad account) whose form is one of these, by form id."""
    if not form_refs:
        return {}
    rows = await session.execute(
        select(Advertisement, AdCampaign)
        .join(AdCampaign, AdCampaign.id == Advertisement.ad_campaign_id)
        .where(
            Advertisement.brand_id == account.brand_id,
            AdCampaign.integration_account_id == account.id,
            Advertisement.lead_form_ref.in_(sorted(form_refs)),
        )
        .order_by(Advertisement.created_at, Advertisement.id)
    )
    out: dict[str, tuple[Advertisement, AdCampaign]] = {}
    for ad, campaign in rows:
        assert ad.lead_form_ref is not None  # noqa: S101 (filtered above)
        out.setdefault(ad.lead_form_ref, (ad, campaign))
    return out


def _form_of(campaign: AdCampaign) -> ad_rules.LeadForm | None:
    if campaign.destination_kind != ad_rules.FORM:
        return None
    try:
        return ad_rules.read_destination(groups.destination_of(campaign)).form
    except PermanentError:
        return None


async def _consent(
    session: AsyncSession,
    ctx: OrgContext,
    contact: Contact,
    form: ad_rules.LeadForm,
    read: LeadRead,
    campaign: AdCampaign,
) -> bool:
    """Records the ticked consent box as an opt-in on the form's channel, when the contact
    has that address and it is not suppressed. True when it was recorded."""
    channel = form.consent_channel
    address_hash = contact.email_hash if channel == "email" else contact.phone_hash
    if not form.consent or address_hash is None:
        return False
    if await contacts.suppressed(session, channel, [address_hash]):
        return False
    when = min(read.created_at, datetime.now(read.created_at.tzinfo))
    await contacts.record_consent(
        session,
        ctx,
        contact,
        contacts.ConsentIn(
            channel=channel,
            status="opted_in",
            method="form",
            evidence=(f'Ticked "{form.consent}" on the form in the ad campaign "{campaign.name}".')[
                : contacts.MAX_EVIDENCE
            ],
            occurred_at=when,
            notice_version=f"ad-form:{form.key}"[: contacts.MAX_NOTICE],
        ),
        methods=("form",),
        source_ref=f"meta_lead:{read.platform_lead_id}"[:100],
    )
    return True


async def keep_form_leads(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    leads: Sequence[LeadRead],
) -> list[Kept]:
    """Keeps the leads an ad account's sync read (each once), oldest first, and returns
    the ones kept for the first time."""
    ads = await _form_ads(session, account, {x.form_ref for x in leads if x.form_ref})
    kept: list[Kept] = []
    for read in sorted(leads, key=lambda x: (x.created_at, x.platform_lead_id)):
        found = ads.get(read.form_ref)
        campaign = found[1] if found is not None else None
        contact = await contacts.of_ad_lead(
            session,
            ctx,
            account.brand_id,
            email=read.answers.get("email"),
            phone=read.answers.get("phone"),
            name=read.answers.get("full_name"),
            realm=account.data_realm,
        )
        lead = await _keep(
            session,
            ctx,
            {
                "brand_id": account.brand_id,
                "integration_account_id": account.id,
                "kind": FORM,
                "platform_lead_id": read.platform_lead_id[:200],
                "ad_campaign_id": campaign.id if campaign is not None else None,
                "ad_ref": (read.ad_ref or "")[:300] or None,
                "form_ref": read.form_ref[:300] or None,
                "contact_id": contact.id if contact is not None else None,
                "answers": _answers(read.answers),
                "consented": read.consented,
                "received_at": read.created_at,
                "data_realm": account.data_realm,
            },
        )
        if lead is None:
            continue
        form = _form_of(campaign) if campaign is not None else None
        if read.consented and contact is not None and form is not None and campaign is not None:
            await _consent(session, ctx, contact, form, read, campaign)
        await _record(session, ctx, lead)
        kept.append(Kept(lead, campaign.name if campaign is not None else None))
    return kept


async def _chat_ads(
    session: AsyncSession, brand_id: UUID, ad_refs: set[str]
) -> dict[str, AdCampaign]:
    """The brand's campaigns by the platform id of their chat ads."""
    if not ad_refs:
        return {}
    rows = await session.execute(
        select(Advertisement.platform_ref, AdCampaign)
        .join(AdCampaign, AdCampaign.id == Advertisement.ad_campaign_id)
        .where(
            Advertisement.brand_id == brand_id,
            Advertisement.platform_ref.in_(sorted(ad_refs)),
            AdCampaign.destination_kind == ad_rules.CHAT,
        )
    )
    return {ref: campaign for ref, campaign in rows}


async def keep_chat_starts(
    session: AsyncSession,
    ctx: OrgContext,
    account: IntegrationAccount,
    messages: Sequence[InboundMessage],
) -> list[Kept]:
    """Keeps one lead per ad and person among the WhatsApp messages a sync read that came
    through a click-to-WhatsApp ad (``account``: the WhatsApp number's account), and
    returns the ones kept for the first time. The contact is the sender's (the WhatsApp
    ingest made it first)."""
    through_ads = [m for m in messages if m.ad_ref]
    if not through_ads:
        return []
    campaigns = await _chat_ads(session, account.brand_id, {m.ad_ref or "" for m in through_ads})
    kept: list[Kept] = []
    for m in sorted(through_ads, key=lambda x: (x.sent_at, x.platform_message_id)):
        ad_ref = m.ad_ref or ""
        who = m.wa_id or m.user_id
        if who is None:
            continue
        contact = None
        if m.wa_id is not None:
            contact = await contacts.of_whatsapp_sender(
                session, ctx, account.brand_id, m.wa_id, m.profile_name, realm=account.data_realm
            )
        campaign = campaigns.get(ad_ref)
        lead = await _keep(
            session,
            ctx,
            {
                "brand_id": account.brand_id,
                "integration_account_id": account.id,
                "kind": CHAT,
                "platform_lead_id": f"{ad_ref}:{who}"[:200],
                "ad_campaign_id": campaign.id if campaign is not None else None,
                "ad_ref": ad_ref[:300],
                "form_ref": None,
                "contact_id": contact.id if contact is not None else None,
                "answers": {},
                "consented": None,
                "received_at": m.sent_at,
                "data_realm": account.data_realm,
            },
        )
        if lead is None:
            continue
        await _record(session, ctx, lead)
        kept.append(Kept(lead, campaign.name if campaign is not None else None))
    return kept


# Lead Hunter's ``note_contact_signal(session, ctx, brand_id, *, contact_id, kind,
# source_id, reason, now)``, handed in by the caller (``mos.leads`` sits above ads).
Note = Callable[..., Awaitable[object]]
SIGNALS: Final = {FORM: "ad_form", CHAT: "ad_chat"}


async def hand_over(
    session: AsyncSession, ctx: OrgContext, kept: Sequence[Kept], note: Note | None
) -> int:
    """Gives Lead Hunter each new lead that has a contact, in the caller's transaction
    (idempotent there on the lead's id). A refusal is logged and the rest go on: the lead
    is kept either way. Returns how many were given."""
    if note is None:
        return 0
    given = 0
    for k in kept:
        lead = k.lead
        if lead.contact_id is None:
            continue
        words = "Sent the form in" if lead.kind == FORM else "Started a WhatsApp chat from"
        where = f'the ad campaign "{k.campaign_name}"' if k.campaign_name else "an ad"
        try:
            async with session.begin_nested():
                await note(
                    session,
                    ctx,
                    lead.brand_id,
                    contact_id=lead.contact_id,
                    kind=SIGNALS[lead.kind],
                    source_id=lead.id,
                    reason=f"{words} {where}"[:200],
                    now=datetime.now(UTC),
                )
            given += 1
        except ProblemError as problem:
            logger.warning("ad lead %s not given to Lead Hunter (%s)", lead.id, problem.code)
    return given


@dataclass(frozen=True)
class Shown:
    """One lead as the campaign page shows it: who (the contact's name, when there is
    one), when, and the form's answers."""

    lead: AdLead
    name: str | None
    has_phone: bool
    has_email: bool


@dataclass(frozen=True)
class OfCampaign:
    """A campaign's leads: the newest (``shown``), how many of each kind it has, and how
    many came each day (in the campaign's time zone; a day with none is left out)."""

    shown: list[Shown]
    counts: dict[str, int]
    days: list[tuple[date, str, int]]


async def of_campaign(
    session: AsyncSession, campaign: AdCampaign, *, limit: int = 50
) -> OfCampaign:
    """The campaign's newest leads (at most ``limit``), counts by kind and by day."""
    mine = (AdLead.brand_id == campaign.brand_id, AdLead.ad_campaign_id == campaign.id)
    rows = await session.execute(
        select(AdLead, Contact)
        .outerjoin(Contact, Contact.id == AdLead.contact_id)
        .where(*mine)
        .order_by(AdLead.received_at.desc(), AdLead.id.desc())
        .limit(limit)
    )
    shown = [
        Shown(
            lead,
            contact.name if contact is not None else None,
            contact is not None and contact.phone is not None,
            contact is not None and contact.email is not None,
        )
        for lead, contact in rows
    ]
    counts = {
        kind: n
        for kind, n in await session.execute(
            select(AdLead.kind, func.count()).where(*mine).group_by(AdLead.kind)
        )
    }
    day = cast(func.timezone(campaign.time_zone, AdLead.received_at), Date)
    days = [
        (d, kind, n)
        for d, kind, n in await session.execute(
            select(day, AdLead.kind, func.count())
            .where(*mine)
            .group_by(day, AdLead.kind)
            .order_by(day, AdLead.kind)
        )
    ]
    return OfCampaign(shown, counts, days)
