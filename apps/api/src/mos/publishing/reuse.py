"""Reuse what worked: a new calendar entry and a draft brief made from a post that went out.

Nothing is published or sent here. The new entry is planned on a later day and its brief is
a draft a person edits and sends for review like any other, so every check on the way to a
post (claims, QA, approval by someone else, the gateway) runs again on the new content.

Rules, in code:

- Only a post that went out can be made again: published and verified by the platform, or
  posted by a person with its link (CLAUDE.md constraint 9).
- A person asks (never an agent), with ``planning.write`` and ``creative.write``.
- The new entry takes the old entry's goal, KPI, channel and format, on the day asked for
  (a week from today when none is given) at the time of day the post went out, in the
  brand's time zone. The goal must still be active.
- The new brief takes the old brief's topic, audience, key messages, call to action and
  notes. What no longer holds is left out and named: a finished campaign or one whose dates
  do not cover the day, a content pillar no approved strategy covers that day, an archived
  audience, claims no longer approved or expired by then.
- One new post per old post at a time: while an entry made from the post is still planned
  ahead, a second one is refused.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audience.models import AudienceSegment
from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import briefs, claims
from mos.creative.models import ChannelAdaptation, ContentBrief
from mos.objectives.models import BusinessObjective
from mos.planning import calendar
from mos.planning import strategy as strategies
from mos.planning.models import CalendarEntry, Campaign
from mos.publishing.capabilities import NAMES as CHANNEL_NAMES
from mos.publishing.models import PostReuse, Publication
from mos.tenancy.models import Brand

WENT_OUT = ("published", "posted_by_person")
DEFAULT_DAYS_AHEAD = 7
MAX_DAYS_AHEAD = 365
REASON = "Made from a post that went out"


@dataclass(frozen=True)
class Reused:
    reuse: PostReuse
    entry: CalendarEntry
    brief: ContentBrief


async def open_for(
    session: AsyncSession, brand_id: UUID, publication_ids: list[UUID], *, now: datetime
) -> dict[UUID, tuple[PostReuse, CalendarEntry]]:
    """For each post, the newest entry made from it that is still planned ahead."""
    if not publication_ids:
        return {}
    rows = await session.execute(
        select(PostReuse, CalendarEntry)
        .join(CalendarEntry, CalendarEntry.id == PostReuse.calendar_entry_id)
        .where(
            PostReuse.brand_id == brand_id,
            PostReuse.publication_id.in_(publication_ids),
            CalendarEntry.status != "cancelled",
            CalendarEntry.planned_at > now,
        )
        .order_by(PostReuse.created_at, PostReuse.id)
    )
    return {r.publication_id: (r, e) for r, e in rows}


async def _campaign(
    session: AsyncSession, campaign_id: UUID | None, day: date, left_out: list[str]
) -> UUID | None:
    if campaign_id is None:
        return None
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        return None
    if campaign.status in ("completed", "cancelled"):
        state = "finished" if campaign.status == "completed" else "cancelled"
        left_out.append(f"The campaign “{campaign.name}”: it is {state}.")
        return None
    if day < campaign.start_date or (campaign.end_date is not None and day > campaign.end_date):
        left_out.append(f"The campaign “{campaign.name}”: its dates do not include the new day.")
        return None
    return campaign.id


async def _pillar(
    session: AsyncSession, brand_id: UUID, pillar_key: str | None, day: date, left_out: list[str]
) -> str | None:
    if pillar_key is None:
        return None
    for strategy in await strategies.covering(session, brand_id, day):
        if any(p.get("key") == pillar_key for p in strategy.pillars):
            return pillar_key
    left_out.append("The content theme: no approved strategy has it on the new day.")
    return None


async def _segment(
    session: AsyncSession, brand_id: UUID, segment_id: UUID | None, left_out: list[str]
) -> UUID | None:
    if segment_id is None:
        return None
    segment = await session.get(AudienceSegment, segment_id)
    if segment is None or segment.brand_id != brand_id or segment.status == "archived":
        left_out.append("The audience: it is archived.")
        return None
    return segment.id


def _kind(pub: Publication) -> str:
    """ "LinkedIn post", "Instagram reel": the channel's name and the format in words."""
    name = CHANNEL_NAMES.get(pub.channel, pub.channel.replace("_", " ").title())
    return f"{name} {pub.format.replace('_', ' ')}"


def _notes(pub: Publication, went_out: date, old: str | None) -> str:
    line = (
        f"A new post like the {_kind(pub)} that went out on "
        f"{went_out.day} {went_out:%b %Y}. Change what should be different this time."
    )
    return f"{line}\n\n{old}" if old else line


async def reuse(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    publication_id: UUID,
    *,
    planned_on: date | None,
    now: datetime,
) -> Reused:
    if ctx.actor_type != "user" or ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person asks for a post to be made again")
    pub = await session.get(Publication, publication_id, with_for_update=True)  # one at a time
    if pub is None or pub.brand_id != brand_id:
        raise not_found("publication")
    if pub.status not in WENT_OUT:
        raise ProblemError(
            409,
            "post_not_out",
            "only a post that went out can be made again",
            {"status": pub.status},
        )
    already = (await open_for(session, brand_id, [pub.id], now=now)).get(pub.id)
    if already is not None:
        raise ProblemError(
            409,
            "already_planned",
            "a new post like this one is already planned",
            {
                "calendar_entry_id": str(already[0].calendar_entry_id),
                "brief_id": str(already[0].brief_id),
            },
        )
    brand = await session.get(Brand, brand_id)
    adaptation = await session.get(ChannelAdaptation, pub.adaptation_id)
    old_entry = await session.get(CalendarEntry, pub.calendar_entry_id)
    if brand is None or adaptation is None or old_entry is None:
        raise not_found("publication")
    old_brief = await session.get(ContentBrief, adaptation.brief_id)
    if old_brief is None:
        raise not_found("brief")

    tz = calendar.zone(brand)
    today = now.astimezone(tz).date()
    day = planned_on or today + timedelta(days=DEFAULT_DAYS_AHEAD)
    if day <= today or day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ProblemError(
            422,
            "day_not_ahead",
            "choose a day from tomorrow, at most a year ahead",
            {"today": today.isoformat()},
        )
    went_out = (pub.published_at or pub.scheduled_at).astimezone(tz)
    planned_local = datetime.combine(day, went_out.time().replace(second=0, microsecond=0))

    objective = await session.get(BusinessObjective, old_entry.objective_id)
    if objective is None or objective.status != "active":
        raise ProblemError(
            409,
            "goal_not_active",
            "the goal this post served is no longer active; plan the post from the calendar "
            "with a goal you are working on now",
        )

    left_out: list[str] = []
    campaign_id = await _campaign(session, old_entry.campaign_id, day, left_out)
    pillar_key = await _pillar(session, brand_id, old_entry.pillar_key, day, left_out)
    segment_id = await _segment(session, brand_id, old_brief.audience_segment_id, left_out)
    bad = {
        u.claim_id
        for u in await claims.unusable(
            session, brand_id, list(old_brief.claim_ids), planned_day=day, today=today
        )
    }
    if bad:
        left_out.append(
            "1 claim: it is no longer approved, or expires before the new day."
            if len(bad) == 1
            else f"{len(bad)} claims: they are no longer approved, or expire before the new day."
        )

    entry = await calendar.create(
        session,
        ctx,
        brand_id,
        calendar.Fields(
            topic=old_brief.topic,
            brief=old_entry.brief,
            objective_id=old_entry.objective_id,
            kpi_key=old_entry.kpi_key,
            campaign_id=campaign_id,
            pillar_key=pillar_key,
            audience_segment_id=segment_id,
            opportunity_id=None,
            channel=pub.channel,
            format=pub.format,
            planned_local=planned_local,
        ),
        status="planned",
        reason=REASON,
    )
    brief = await briefs.create(
        session,
        ctx,
        brand_id,
        entry.id,
        values={
            "topic": old_brief.topic,
            "audience_segment_id": segment_id,
            "key_messages": list(old_brief.key_messages),
            "claim_ids": [c for c in old_brief.claim_ids if c not in bad],
            "cta": old_brief.cta,
            "due_on": None,
            "notes": _notes(pub, went_out.date(), old_brief.notes),
        },
    )
    row = PostReuse(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        publication_id=pub.id,
        calendar_entry_id=entry.id,
        brief_id=brief.id,
        left_out=left_out,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "publishing.post_reused",
        "publication",
        pub.id,
        {
            "brand_id": str(brand_id),
            "calendar_entry_id": str(entry.id),
            "brief_id": str(brief.id),
            "from_brief_id": str(old_brief.id),
            "planned_on": day.isoformat(),
            "left_out": left_out,
        },
    )
    return Reused(row, entry, brief)
