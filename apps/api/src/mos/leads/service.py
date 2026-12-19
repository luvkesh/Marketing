"""Read a brand's contacts' activity and score it (``lead-score@1``). Computed on read:
nothing is stored, so a score always reflects the facts as they are now."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.community.models import CommunityComment
from mos.community.whatsapp import CHANNEL, CONTACT, STOPPED, STOPPED_NO_NUMBER
from mos.contacts import service as contacts
from mos.contacts.models import ConsentEvent, Contact
from mos.leads.scoring import WINDOW, Fact, FactKind, Score, score
from mos.whatsapp.models import BroadcastMessage

MAX_LISTED = 200


@dataclass(frozen=True)
class Lead:
    contact: Contact
    score: Score


async def _facts(
    session: AsyncSession, brand_id: UUID, since: datetime, ids: Sequence[UUID] | None
) -> dict[UUID, list[Fact]]:
    out: dict[UUID, list[Fact]] = {}

    def add(contact_id: UUID, kind: FactKind, at: datetime) -> None:
        out.setdefault(contact_id, []).append(Fact(kind, at))

    consent = select(ConsentEvent.contact_id, ConsentEvent.method, ConsentEvent.occurred_at).where(
        ConsentEvent.brand_id == brand_id,
        ConsentEvent.status == "opted_in",
        ConsentEvent.method.in_(("form", "double_opt_in")),
        ConsentEvent.occurred_at >= since,
    )
    if ids is not None:
        consent = consent.where(ConsentEvent.contact_id.in_(ids))
    for contact_id, method, at in await session.execute(consent):
        add(contact_id, "form_signup" if method == "form" else "double_opt_in", at)

    messages = select(CommunityComment.author_ref, CommunityComment.commented_at).where(
        CommunityComment.brand_id == brand_id,
        CommunityComment.channel == CHANNEL,
        CommunityComment.author_ref.startswith(CONTACT),
        # Spam and a "stop" are not interest.
        CommunityComment.category.is_distinct_from("spam"),
        CommunityComment.note.is_distinct_from(STOPPED),
        CommunityComment.note.is_distinct_from(STOPPED_NO_NUMBER),
        CommunityComment.commented_at >= since,
    )
    if ids is not None:
        messages = messages.where(CommunityComment.author_ref.in_([f"{CONTACT}{i}" for i in ids]))
    for author_ref, at in await session.execute(messages):
        try:
            add(UUID(author_ref.removeprefix(CONTACT)), "whatsapp_message", at)
        except ValueError:
            continue

    reads = select(BroadcastMessage.contact_id, BroadcastMessage.read_at).where(
        BroadcastMessage.brand_id == brand_id,
        BroadcastMessage.read_at.is_not(None),
        BroadcastMessage.read_at >= since,
    )
    if ids is not None:
        reads = reads.where(BroadcastMessage.contact_id.in_(ids))
    for contact_id, read_at in await session.execute(reads):
        if read_at is not None:
            add(contact_id, "broadcast_read", read_at)
    return out


async def ranked(
    session: AsyncSession, brand_id: UUID, now: datetime, limit: int = 50
) -> list[Lead]:
    """The brand's scored contacts, highest first; contacts with no score are left out."""
    facts = await _facts(session, brand_id, now - WINDOW, None)
    if not facts:
        return []
    rows = await session.scalars(
        select(Contact).where(Contact.brand_id == brand_id, Contact.id.in_(list(facts)))
    )
    leads = [Lead(c, score(facts[c.id], now)) for c in rows]
    leads = [lead for lead in leads if lead.score.value is not None]
    leads.sort(key=lambda lead: (-(lead.score.value or 0), str(lead.contact.id)))
    return leads[: min(limit, MAX_LISTED)]


async def one(session: AsyncSession, brand_id: UUID, contact_id: UUID, now: datetime) -> Lead:
    """One contact's score, or why there is none (404 for another brand's contact)."""
    contact = await contacts.get(session, brand_id, contact_id)
    facts = await _facts(session, brand_id, now - WINDOW, [contact.id])
    return Lead(contact, score(facts.get(contact.id, []), now))
