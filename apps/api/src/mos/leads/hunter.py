"""Lead Hunter part 1 (owner, 2026-12-28): find leads among the people who already talk to
the brand, check them, and sort them by stage.

- A hunt reads the comments and messages stored since the last hunt (``buying-signal@1``)
  and the sign-ups recorded since then, and keeps each person who showed a signal as one
  ``lead`` with the signals that found it. It reads; it never writes a comment.
- A person checks a lead (what they need, when, whether the budget fits) and can set its
  stage; ``lead-stage@1`` works out the stage of every lead no person has staged.
- Other modules note a signal after they answer a message (``note_signal``: First Hello).

Nothing here reaches a customer, so nothing goes through the Action Gateway: following up
and booking calls do, in later parts. Every write is audited.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from mos.alerts import service as alerts
from mos.audit import service as audit
from mos.community.models import CommunityComment
from mos.community.whatsapp import CONTACT, STOPPED, STOPPED_NO_NUMBER
from mos.contacts.models import ConsentEvent, Contact
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.iam.models import Membership
from mos.leads import signals, stages
from mos.leads.booking_models import LeadBooking
from mos.leads.hunter_models import (
    BUDGETS,
    CONTACT_NOTE_KINDS,
    MAX_FOLLOW_UP,
    MAX_NEED,
    MAX_NOTE,
    STAGES,
    TIMINGS,
    Lead,
    LeadHunt,
    LeadSignal,
)
from mos.leads.service import contact_orders
from mos.tenancy.models import Brand

# The first hunt looks this far back; later ones start where the last one stopped.
FIRST_LOOK: Final = timedelta(days=30)
# Rows one hunt reads; the next hunt goes on from there.
MAX_READ: Final = 2_000
# Channels where a lead can be answered in private, so the brand can reach them.
CHAT_CHANNELS: Final = frozenset({"whatsapp", "instagram_dm", "messenger"})
# Stages a person may set. booked comes from a booked call (part 3).
PERSON_STAGES: Final = tuple(s for s in STAGES if s != "booked")
AUTO: Final = "auto"
MAX_LISTED: Final = 200
# Follow-up alerts one scheduled pass sends at most, per organization.
MAX_ALERTS: Final = 200


@dataclass(frozen=True)
class Seen:
    """One signal read from a row, before it is kept."""

    person_ref: str
    contact_id: UUID | None
    channel: str
    display_name: str
    kind: str
    source: str
    source_id: UUID
    publication_id: UUID | None
    at: datetime
    rule: str
    matched: tuple[str, ...]
    excerpt: str | None
    data_realm: str


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person checks and stages leads")
    return ctx.user_id


def person_ref_of(channel: str, author_ref: str) -> tuple[str, UUID | None]:
    """A comment author's lead identity: the contact for a WhatsApp sender, otherwise the
    channel and the platform's id for them."""
    if author_ref.startswith(CONTACT):
        try:
            contact_id = UUID(author_ref.removeprefix(CONTACT))
        except ValueError:
            return f"{channel}:{author_ref}", None
        return f"{CONTACT}{contact_id}", contact_id
    return f"{channel}:{author_ref}", None


def _from_comment(
    comment: CommunityComment, kind: str, rule: str, matched: tuple[str, ...]
) -> Seen:
    ref, contact_id = person_ref_of(comment.channel, comment.author_ref)
    return Seen(
        person_ref=ref,
        contact_id=contact_id,
        channel=comment.channel,
        display_name=(comment.author_name or "Customer")[:200],
        kind=kind,
        source="comment",
        source_id=comment.id,
        publication_id=comment.publication_id,
        at=comment.commented_at,
        rule=rule,
        matched=matched,
        excerpt=signals.excerpt(comment.text),
        data_realm=comment.data_realm,
    )


def _readable(comment: CommunityComment) -> bool:
    # Spam and a "stop" are not interest.
    return comment.category != "spam" and comment.note not in (STOPPED, STOPPED_NO_NUMBER)


async def _keep(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, seen: Sequence[Seen]
) -> tuple[list[Lead], int]:
    """Keeps each signal once, making the lead of a person seen for the first time.
    Returns the leads touched and how many were new."""
    if not seen:
        return [], 0
    refs = sorted({s.person_ref for s in seen})
    existing = {
        lead.person_ref: lead
        for lead in await session.scalars(
            select(Lead).where(Lead.brand_id == brand_id, Lead.person_ref.in_(refs))
        )
    }
    new = 0
    for s in sorted(seen, key=lambda x: x.at):
        if s.person_ref in existing:
            continue
        lead = Lead(
            id=uuid7(),
            organization_id=ctx.org_id,
            brand_id=brand_id,
            person_ref=s.person_ref,
            contact_id=s.contact_id,
            channel=s.channel,
            display_name=s.display_name,
            first_publication_id=s.publication_id,
            first_seen_at=s.at,
            last_signal_at=s.at,
            signals=1,
            stage="watching",
            stage_by="rule",
            stage_reason=f"{stages.RULE}: only showed interest so far",
            staged_at=s.at,
            timing="unknown",
            budget="unknown",
            data_realm=s.data_realm,
        )
        session.add(lead)
        existing[s.person_ref] = lead
        new += 1
    await session.flush()
    rows = [
        {
            "id": uuid7(),
            "organization_id": ctx.org_id,
            "brand_id": brand_id,
            "lead_id": existing[s.person_ref].id,
            "kind": s.kind,
            "source": s.source,
            "source_id": s.source_id,
            "publication_id": s.publication_id,
            "at": s.at,
            "rule": s.rule,
            "matched": list(s.matched),
            "excerpt": s.excerpt,
        }
        for s in seen
    ]
    for start in range(0, len(rows), 1_000):
        await session.execute(
            insert(LeadSignal)
            .values(rows[start : start + 1_000])
            .on_conflict_do_nothing(
                index_elements=[
                    LeadSignal.lead_id,
                    LeadSignal.kind,
                    LeadSignal.source,
                    LeadSignal.source_id,
                ]
            )
        )
    touched = list({lead.id: lead for lead in existing.values()}.values())
    ids = [lead.id for lead in touched]
    counts = {
        lead_id: (n, first, last)
        for lead_id, n, first, last in await session.execute(
            select(
                LeadSignal.lead_id,
                func.count(),
                func.min(LeadSignal.at),
                func.max(LeadSignal.at),
            )
            .where(LeadSignal.lead_id.in_(ids))
            .group_by(LeadSignal.lead_id)
        )
    }
    for lead in touched:
        n, first, last = counts[lead.id]
        lead.signals, lead.last_signal_at = n, last
        if first < lead.first_seen_at:
            lead.first_seen_at = first
    return touched, new


async def restage(
    session: AsyncSession,
    brand_id: UUID,
    leads: Sequence[Lead],
    now: datetime,
    *,
    order_key: bytes | None = None,
) -> int:
    """Works out the stage of each lead no person staged; returns how many changed."""
    # A booked call stays booked until they buy (or the call is cancelled).
    ruled = [lead for lead in leads if lead.stage_by == "rule"]
    if not ruled:
        return 0
    ids = [lead.id for lead in ruled]
    kinds: dict[UUID, set[str]] = {i: set() for i in ids}
    for lead_id, kind in await session.execute(
        select(LeadSignal.lead_id, LeadSignal.kind).where(LeadSignal.lead_id.in_(ids)).distinct()
    ):
        kinds[lead_id].add(kind)
    contact_ids = [lead.contact_id for lead in ruled if lead.contact_id is not None]
    people = {
        c.id: c
        for c in (
            await session.scalars(
                select(Contact).where(Contact.brand_id == brand_id, Contact.id.in_(contact_ids))
            )
            if contact_ids
            else []
        )
    }
    orders = await contact_orders(session, brand_id, order_key, list(people.values()))
    changed = 0
    for lead in ruled:
        person = people.get(lead.contact_id) if lead.contact_id else None
        bought = orders.get(person.id, []) if person else []
        reachable = lead.channel in CHAT_CHANNELS or bool(person and (person.email or person.phone))
        decided = stages.decide(
            stages.Facts(
                signal_kinds=frozenset(kinds[lead.id]),
                need=lead.need,
                timing=lead.timing,
                budget=lead.budget,
                reachable=reachable,
                # Newest first: the newest order says whether they bought after.
                bought_at=bought[0].ordered_at if bought else None,
                first_seen_at=lead.first_seen_at,
            )
        )
        if lead.stage == "booked" and decided.stage != "won":
            continue
        if (decided.stage, decided.reason) != (lead.stage, lead.stage_reason):
            if decided.stage != lead.stage:
                changed += 1
                lead.staged_at = now
            lead.stage, lead.stage_reason = decided.stage, decided.reason[:MAX_NOTE]
    return changed


async def _forget_unsent(session: AsyncSession, brand_id: UUID) -> int:
    """A message the customer took back (an unsent Instagram message: First Hello keeps its
    row dismissed with no text) is no longer kept here either: the piece of it a signal kept
    is cleared. The signal itself stays, so the lead's history and stage do not change."""
    gone = select(CommunityComment.id).where(
        CommunityComment.brand_id == brand_id,
        CommunityComment.status == "dismissed",
        CommunityComment.text == "",
    )
    done = await session.execute(
        sql_update(LeadSignal)
        .where(
            LeadSignal.brand_id == brand_id,
            LeadSignal.source == "comment",
            LeadSignal.excerpt.is_not(None),
            LeadSignal.source_id.in_(gone),
        )
        .values(excerpt=None)
    )
    return int(getattr(done, "rowcount", 0) or 0)


async def hunt(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    now: datetime,
    *,
    order_key: bytes | None = None,
) -> LeadHunt:
    """One pass over what was stored since the last hunt."""
    last = await session.scalar(
        select(LeadHunt)
        .where(LeadHunt.brand_id == brand_id)
        .order_by(LeadHunt.created_at.desc(), LeadHunt.id.desc())
        .limit(1)
    )
    comments_stmt = select(CommunityComment).where(
        CommunityComment.brand_id == brand_id,
        CommunityComment.status != "dismissed",
    )
    if last is not None and last.read_until is not None:
        comments_stmt = comments_stmt.where(CommunityComment.created_at > last.read_until)
    else:
        comments_stmt = comments_stmt.where(CommunityComment.commented_at >= now - FIRST_LOOK)
    comments = list(
        await session.scalars(
            comments_stmt.order_by(CommunityComment.created_at, CommunityComment.id).limit(MAX_READ)
        )
    )
    seen: list[Seen] = []
    for comment in comments:
        if not _readable(comment):
            continue
        found = signals.read(comment.text)
        if found is None:
            continue
        kind = "buying_words" if found.strength == "buying" else "interest_words"
        seen.append(_from_comment(comment, kind, signals.RULE, found.matched))

    consent_stmt = (
        select(ConsentEvent, Contact)
        .join(Contact, Contact.id == ConsentEvent.contact_id)
        .where(
            ConsentEvent.brand_id == brand_id,
            ConsentEvent.status == "opted_in",
            ConsentEvent.method.in_(("form", "double_opt_in")),
        )
    )
    if last is not None and last.consent_until is not None:
        consent_stmt = consent_stmt.where(ConsentEvent.recorded_at > last.consent_until)
    else:
        consent_stmt = consent_stmt.where(ConsentEvent.occurred_at >= now - FIRST_LOOK)
    consents = list(
        await session.execute(
            consent_stmt.order_by(ConsentEvent.recorded_at, ConsentEvent.id).limit(MAX_READ)
        )
    )
    for event, contact in consents:
        seen.append(
            Seen(
                person_ref=f"{CONTACT}{contact.id}",
                contact_id=contact.id,
                channel=event.channel,
                display_name=(contact.name or contact.email or "Contact")[:200],
                kind="form_signup" if event.method == "form" else "double_opt_in",
                source="consent",
                source_id=event.id,
                publication_id=None,
                at=event.occurred_at,
                rule=signals.RULE,
                matched=(),
                excerpt=None,
                data_realm=contact.data_realm,
            )
        )

    touched, new = await _keep(session, ctx, brand_id, seen)
    changed = await restage(session, brand_id, touched, now, order_key=order_key)
    forgotten = await _forget_unsent(session, brand_id)
    run = LeadHunt(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        rule=signals.RULE,
        read=len(comments) + len(consents),
        found=new,
        updated=max(len(touched) - new, 0),
        read_until=comments[-1].created_at if comments else (last.read_until if last else None),
        consent_until=(
            consents[-1][0].recorded_at if consents else (last.consent_until if last else None)
        ),
        requested_by=ctx.user_id if ctx.actor_type == "user" else None,
        created_at=now,
    )
    session.add(run)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "lead_hunt.ran",
        "lead_hunt",
        run.id,
        {
            "rule": signals.RULE,
            "read": run.read,
            "found": run.found,
            "updated": run.updated,
            "stages_changed": changed,
            "excerpts_forgotten": forgotten,
        },
    )
    return run


async def note_signal(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    comment_id: UUID,
    reason: str,
    now: datetime,
) -> Lead:
    """Another module's note that a message it answered shows buying intent (First Hello,
    after its reply is decided). One signal among others: code still decides the stage."""
    comment = await session.get(CommunityComment, comment_id)
    if comment is None or comment.brand_id != brand_id:
        raise not_found("comment")
    seen = _from_comment(comment, "reply_note", "reply_note@1", ())
    seen = replace(seen, source="note", excerpt=signals.excerpt(reason))
    touched, _ = await _keep(session, ctx, brand_id, [seen])
    await restage(session, brand_id, touched, now)
    lead = touched[0]
    await audit.record(
        session, ctx, "lead.signal_noted", "lead", lead.id, {"comment_id": str(comment_id)}
    )
    return lead


async def note_contact_signal(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    contact_id: UUID,
    kind: str,
    source_id: UUID,
    reason: str,
    now: datetime,
    publication_id: UUID | None = None,
) -> Lead:
    """Another module's note about one of the brand's contacts: a finished quiz (Quiz Hook)
    or an ad's lead form or chat (Chat-Click Ads). Kept once per kind and ``source_id``,
    so calling again changes nothing."""
    if kind not in CONTACT_NOTE_KINDS:
        raise ProblemError(422, "invalid_kind", f"kind is one of {', '.join(CONTACT_NOTE_KINDS)}")
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.brand_id != brand_id:
        raise not_found("contact")
    seen = Seen(
        person_ref=f"{CONTACT}{contact.id}",
        contact_id=contact.id,
        channel=kind,
        display_name=(contact.name or contact.email or contact.phone or "Contact")[:200],
        kind=kind,
        source="note",
        source_id=source_id,
        publication_id=publication_id,
        at=now,
        rule=f"{kind}@1",
        matched=(),
        excerpt=signals.excerpt(reason) if reason else None,
        data_realm=contact.data_realm,
    )
    touched, _ = await _keep(session, ctx, brand_id, [seen])
    await restage(session, brand_id, touched, now)
    lead = touched[0]
    await audit.record(
        session,
        ctx,
        "lead.signal_noted",
        "lead",
        lead.id,
        {"kind": kind, "source_id": str(source_id), "contact_id": str(contact.id)},
    )
    return lead


async def add_contact(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    contact_id: UUID,
    now: datetime,
    note: str | None = None,
) -> Lead:
    """A person adds one of the brand's contacts as a lead by hand (asked in a shop, by
    phone). Adding someone already a lead keeps that lead."""
    who = _person(ctx)
    contact = await session.get(Contact, contact_id)
    if contact is None or contact.brand_id != brand_id:
        raise not_found("contact")
    seen = Seen(
        person_ref=f"{CONTACT}{contact.id}",
        contact_id=contact.id,
        channel="team",
        display_name=(contact.name or contact.email or contact.phone or "Contact")[:200],
        kind="person",
        source="person",
        source_id=contact.id,
        publication_id=None,
        at=now,
        rule="added_by_person",
        matched=(),
        excerpt=signals.excerpt(note) if note else None,
        data_realm=contact.data_realm,
    )
    touched, _ = await _keep(session, ctx, brand_id, [seen])
    lead = touched[0]
    await restage(session, brand_id, touched, now)
    await audit.record(
        session, ctx, "lead.added", "lead", lead.id, {"contact_id": str(contact.id), "by": str(who)}
    )
    return lead


async def get(session: AsyncSession, brand_id: UUID, lead_id: UUID) -> Lead:
    lead = await session.get(Lead, lead_id)
    if lead is None or lead.brand_id != brand_id:
        raise not_found("lead")
    return lead


async def signals_of(session: AsyncSession, lead_id: UUID, limit: int = 50) -> list[LeadSignal]:
    return list(
        await session.scalars(
            select(LeadSignal)
            .where(LeadSignal.lead_id == lead_id)
            .order_by(LeadSignal.at.desc(), LeadSignal.id.desc())
            .limit(limit)
        )
    )


async def update(
    session: AsyncSession,
    ctx: OrgContext,
    lead: Lead,
    now: datetime,
    *,
    changes: dict[str, object],
    order_key: bytes | None = None,
) -> Lead:
    """A person's check (need, timing, budget), note, owner or stage. ``stage = "auto"``
    hands the stage back to the rule."""
    who = _person(ctx)
    data: dict[str, object] = {}
    checked = False
    if "need" in changes:
        need = changes["need"]
        lead.need = (str(need).strip()[:MAX_NEED] or None) if need is not None else None
        checked = True
        data["need"] = lead.need is not None
    if "timing" in changes:
        timing = str(changes["timing"])
        if timing not in TIMINGS:
            raise ProblemError(422, "invalid_timing", f"timing is one of {', '.join(TIMINGS)}")
        lead.timing, checked = timing, True
        data["timing"] = timing
    if "budget" in changes:
        budget = str(changes["budget"])
        if budget not in BUDGETS:
            raise ProblemError(422, "invalid_budget", f"budget is one of {', '.join(BUDGETS)}")
        lead.budget, checked = budget, True
        data["budget"] = budget
    if checked:
        lead.checked_by, lead.checked_at = who, now
    if "note" in changes:
        note = changes["note"]
        lead.note = (str(note).strip()[:MAX_NOTE] or None) if note is not None else None
        data["note"] = lead.note is not None
    if "owner_id" in changes:
        owner = changes["owner_id"]
        owner_id = owner if isinstance(owner, UUID) or owner is None else UUID(str(owner))
        if owner_id is not None and not await session.scalar(
            select(Membership.id).where(
                Membership.organization_id == ctx.org_id,
                Membership.user_id == owner_id,
                Membership.status == "active",
            )
        ):
            raise ProblemError(422, "not_a_member", "the lead's owner is an active team member")
        lead.owner_id = owner_id
        data["owner_id"] = str(lead.owner_id) if lead.owner_id else None
    if "follow_up_at" in changes:
        due = changes["follow_up_at"]
        if due is not None and not isinstance(due, datetime):
            due = datetime.fromisoformat(str(due))
        if isinstance(due, datetime) and due.tzinfo is None:
            raise ProblemError(422, "time_zone_required", "a follow-up time names its time zone")
        lead.follow_up_at = due
        if due is None:
            lead.follow_up_note = None
        data["follow_up_at"] = due.isoformat() if isinstance(due, datetime) else None
    if "follow_up_note" in changes:
        note = changes["follow_up_note"]
        text = (str(note).strip()[:MAX_FOLLOW_UP] or None) if note is not None else None
        if text is not None and lead.follow_up_at is None:
            raise ProblemError(422, "follow_up_time_required", "a follow-up note needs a time")
        lead.follow_up_note = text
        data["follow_up_note"] = text is not None
    if "stage" in changes:
        stage = str(changes["stage"])
        reason = changes.get("stage_note")
        if stage == AUTO:
            lead.stage_by, lead.staged_by = "rule", None
            data["stage"] = AUTO
        elif stage in PERSON_STAGES:
            lead.stage, lead.stage_by, lead.staged_by, lead.staged_at = stage, "person", who, now
            lead.stage_reason = (str(reason).strip() if reason else "") or "Set by a person"
            lead.stage_reason = lead.stage_reason[:MAX_NOTE]
            data["stage"] = stage
        else:
            raise ProblemError(
                422, "invalid_stage", f"stage is one of {', '.join((*PERSON_STAGES, AUTO))}"
            )
    await session.flush()
    await restage(session, lead.brand_id, [lead], now, order_key=order_key)
    await session.flush()
    await audit.record(session, ctx, "lead.updated", "lead", lead.id, data)
    return lead


@dataclass(frozen=True)
class Listed:
    leads: list[Lead]
    counts: dict[str, dict[str, int]]
    last_hunt: LeadHunt | None
    # Follow-ups whose time has come, per realm.
    due: dict[str, int]


def _due(now: datetime) -> Any:
    return Lead.follow_up_at.is_not(None) & (Lead.follow_up_at <= now)


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    stage: str | None,
    realm: str,
    limit: int = 50,
    due_only: bool = False,
    now: datetime | None = None,
) -> Listed:
    """The brand's leads of one realm (demo leads never mix with live ones), newest signal
    first (follow-ups due: soonest first), with the count in each stage of both realms."""
    at = now or datetime.now(UTC)
    stmt = select(Lead).where(Lead.brand_id == brand_id, Lead.data_realm == realm)
    if stage is not None:
        stmt = stmt.where(Lead.stage == stage)
    order: tuple[Any, ...] = (Lead.last_signal_at.desc(), Lead.id.desc())
    if due_only:
        stmt = stmt.where(_due(at))
        order = (Lead.follow_up_at, Lead.id)
    rows = list(await session.scalars(stmt.order_by(*order).limit(min(limit, MAX_LISTED))))
    due = {
        r: n
        for r, n in await session.execute(
            select(Lead.data_realm, func.count())
            .where(Lead.brand_id == brand_id, _due(at))
            .group_by(Lead.data_realm)
        )
    }
    counts: dict[str, dict[str, int]] = {}
    for r, s, n in await session.execute(
        select(Lead.data_realm, Lead.stage, func.count())
        .where(Lead.brand_id == brand_id)
        .group_by(Lead.data_realm, Lead.stage)
    ):
        counts.setdefault(r, {st: 0 for st in STAGES})[s] = n
    last = await session.scalar(
        select(LeadHunt)
        .where(LeadHunt.brand_id == brand_id)
        .order_by(LeadHunt.created_at.desc(), LeadHunt.id.desc())
        .limit(1)
    )
    return Listed(rows, counts, last, due)


@dataclass(frozen=True)
class Round:
    brands: int
    found: int
    alerted: int


async def round_(session: AsyncSession, ctx: OrgContext, now: datetime) -> Round:
    """The scheduled pass for one organization (Lead Hunter part 2): a hunt for each brand
    (without the orders key, so "won" is worked out at the next hunt a person runs or the
    next check), then one alert per follow-up whose time has come, to the lead's owner or,
    without one, to everyone who manages the brand's contacts. Alerts are kept once per lead
    and follow-up time, so running it again sends nothing new."""
    brands = list(
        await session.scalars(select(Brand.id).where(Brand.organization_id == ctx.org_id))
    )
    found = 0
    for brand_id in brands:
        run = await hunt(session, ctx, brand_id, now)
        found += run.found
    alerted = 0
    due = list(
        await session.scalars(
            select(Lead)
            .where(
                Lead.organization_id == ctx.org_id,
                _due(now),
                Lead.stage.not_in(("won", "lost")),
            )
            .order_by(Lead.follow_up_at, Lead.id)
            .limit(MAX_ALERTS)
        )
    )
    for lead in due:
        if lead.follow_up_at is None:
            continue
        title = f"Follow up with {lead.display_name}"
        body = lead.follow_up_note or f"Get back to {lead.display_name}."
        link = f"/o/{ctx.org_id}/b/{lead.brand_id}/leads?due=1"
        key = f"lead-follow-up:{lead.id}:{lead.follow_up_at.isoformat()}"
        if lead.owner_id is not None:
            alerted += await alerts.notify(
                session,
                ctx,
                users=[lead.owner_id],
                kind="lead_follow_up",
                title=title,
                body=body,
                link_path=link,
                source_key=key,
                brand_id=lead.brand_id,
            )
        else:
            alerted += await alerts.notify_permission(
                session,
                ctx,
                "contacts.manage",
                kind="lead_follow_up",
                title=title,
                body=body,
                link_path=link,
                source_key=key,
                brand_id=lead.brand_id,
            )
    return Round(len(brands), found, alerted)


async def due_orgs(session: AsyncSession, limit: int = 5_000) -> list[UUID]:
    """Organizations with comments, messages or sign-ups in the last day, or a follow-up
    due: their ids only, from a function that runs as its owner (migration 0451)."""
    found = await session.scalars(text("SELECT mos_lead_hunt_orgs(:limit)"), {"limit": limit})
    return list(found)


async def last_excerpts(session: AsyncSession, lead_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Each lead's newest signal that has a piece of what they wrote, by lead."""
    if not lead_ids:
        return {}
    rows = await session.execute(
        select(LeadSignal.lead_id, LeadSignal.excerpt)
        .where(LeadSignal.lead_id.in_(lead_ids), LeadSignal.excerpt.is_not(None))
        .distinct(LeadSignal.lead_id)
        .order_by(LeadSignal.lead_id, LeadSignal.at.desc(), LeadSignal.id.desc())
    )
    return {lead_id: excerpt for lead_id, excerpt in rows if excerpt}


ERASED_NAME: Final = "Erased"
ERASED_REASON: Final = "Erased at the person's request."


async def erase_person(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, channel: str, author_ref: str
) -> int:
    """Removes what Lead Hunter keeps about one person (a customer's erase request, First
    Hello): their lead's name, notes, check and follow-up, what their signals kept of their
    words, and their calls' contact details (a booked call is cancelled). Rows are blanked,
    not deleted (the tables have no delete grant), so counts on Results stay right. Runs in
    the caller's transaction and never commits; returns how many leads were erased."""
    ref, _ = person_ref_of(channel, author_ref)
    leads = list(
        await session.scalars(
            select(Lead).where(Lead.brand_id == brand_id, Lead.person_ref == ref).with_for_update()
        )
    )
    now = datetime.now(UTC)
    for lead in leads:
        lead.person_ref = f"erased:{lead.id}"
        lead.display_name = ERASED_NAME
        lead.need = None
        lead.note = None
        lead.follow_up_at = None
        lead.follow_up_note = None
        lead.stage_reason = ERASED_REASON
        await session.execute(
            sql_update(LeadSignal).where(LeadSignal.lead_id == lead.id).values(excerpt=None)
        )
        for call in await session.scalars(
            select(LeadBooking).where(LeadBooking.lead_id == lead.id).with_for_update()
        ):
            call.name = ERASED_NAME
            call.email = None
            # The check wants a way to reach them; an empty one keeps nothing.
            call.phone = ""
            call.note = None
            if call.status == "booked":
                call.status = "cancelled"
                call.cancelled_at = now
            call.cancel_reason = ERASED_REASON if call.status == "cancelled" else None
        await session.flush()
        await audit.record(session, ctx, "lead.erased", "lead", lead.id, {"channel": channel})
    return len(leads)
