"""Scheduling publications (backlog 5.3.1).

Only an approved adaptation whose newest QA passed can be scheduled. Scheduling to an
account that publishes the format by API asks the Action Gateway (``content.publish``) right
away, as the person scheduling it: a refusal schedules nothing and is returned with its
reasons, an approval requirement keeps the publication waiting for it, and an ``allow``
schedules it. The publish workflow (5.3.2) runs it at its time; the pause switches and the
pre-publish QA are checked again then. Everything else is assisted mode: a person posts it.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.creative import adaptations
from mos.creative import qa as creative_qa
from mos.creative.models import AssetVersion
from mos.governance import service as gateway
from mos.integrations import service as integrations
from mos.integrations.models import IntegrationAccount
from mos.measurement import posts as post_numbers
from mos.outbox import service as outbox
from mos.planning import api as planning
from mos.planning import calendar
from mos.planning.models import CalendarEntry
from mos.plans import service as plans
from mos.publishing import capabilities
from mos.publishing.models import LIVE, OPEN, Publication
from mos.tenancy.models import Brand

DEPARTMENT = "organic_social"
EARLIEST = timedelta(minutes=-1)
LATEST = timedelta(days=400)
# Rescheduling a held publication releases the hold (after reconnecting, say); QA and the
# gateway are checked again at its new time.
RESCHEDULABLE = ("awaiting_approval", "scheduled", "awaiting_person", "held")
CANCELLABLE = ("awaiting_approval", "scheduled", "held", "awaiting_person")


@dataclass(frozen=True)
class ScheduleIn:
    adaptation_id: UUID
    account_id: UUID | None
    scheduled_at: datetime | None
    idempotency_key: str


@dataclass(frozen=True)
class Scheduled:
    publication: Publication | None
    created: bool = False
    # A gateway refusal, raised by the route after the decision is committed.
    problem: ProblemError | None = None


def attempt_key(publication: Publication, attempt: int) -> str:
    """The idempotency key of one attempt's gateway request."""
    return f"publication:{publication.id}:{attempt}"


async def get(session: AsyncSession, brand_id: UUID, publication_id: UUID) -> Publication:
    row = await session.get(Publication, publication_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("publication")
    return row


async def listed(
    session: AsyncSession,
    brand_id: UUID,
    *,
    adaptation_id: UUID | None = None,
    status: str | None = None,
    calendar_from: date | None = None,
    calendar_to: date | None = None,
    limit: int = 200,
) -> list[Publication]:
    """Newest time first. ``calendar_from`` and ``calendar_to`` (both or neither) keep the
    publications whose calendar entry is planned between those days of the brand's calendar,
    as the calendar lists its entries (backlog 5.4.7)."""
    query = select(Publication).where(Publication.brand_id == brand_id)
    if adaptation_id is not None:
        query = query.where(Publication.adaptation_id == adaptation_id)
    if status is not None:
        query = query.where(Publication.status == status)
    if (calendar_from is None) != (calendar_to is None):
        raise ProblemError(422, "invalid_period", "give both calendar_from and calendar_to")
    if calendar_from is not None and calendar_to is not None:
        brand = await session.get(Brand, brand_id)
        if brand is None:
            raise not_found("brand")
        low, high = calendar.local_range(calendar.zone(brand), calendar_from, calendar_to)
        query = query.join(CalendarEntry, CalendarEntry.id == Publication.calendar_entry_id).where(
            CalendarEntry.planned_at >= low, CalendarEntry.planned_at < high
        )
    query = query.order_by(Publication.scheduled_at.desc(), Publication.id.desc()).limit(limit)
    return list(await session.scalars(query))


def _when(value: datetime, now: datetime) -> datetime:
    if value.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give the time with its UTC offset")
    value = value.astimezone(UTC)
    if value < now + EARLIEST:
        raise ProblemError(422, "scheduled_in_past", "choose a time that has not passed")
    if value > now + LATEST:
        raise ProblemError(422, "scheduled_too_far", "schedule at most 400 days ahead")
    return value


async def _media(session: AsyncSession, version_ids: list[UUID]) -> list[dict[str, Any]]:
    rows = {
        v.id: v
        for v in await session.scalars(select(AssetVersion).where(AssetVersion.id.in_(version_ids)))
    }
    out = []
    for vid in version_ids:
        v = rows[vid]
        out.append(
            {
                "asset_version_id": str(v.id),
                "sha256": v.sha256,
                "mime": v.detected_type or v.declared_type,
            }
        )
    return out


async def _account(
    session: AsyncSession, brand_id: UUID, account_id: UUID, channel: str
) -> IntegrationAccount:
    row = await integrations.get_account(session, brand_id, account_id)
    if row.status == "revoked":
        raise ProblemError(409, "account_revoked", "this account is no longer connected")
    if row.channel != channel:
        raise ProblemError(
            422,
            "channel_mismatch",
            f"the adaptation is for {channel}, the account for {row.channel}",
        )
    return row


async def schedule(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, req: ScheduleIn
) -> Scheduled:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person schedules publications")
    existing = await session.scalar(
        select(Publication).where(Publication.idempotency_key == req.idempotency_key)
    )
    if existing is not None:
        if (existing.brand_id, existing.adaptation_id, existing.integration_account_id) != (
            brand_id,
            req.adaptation_id,
            req.account_id,
        ):
            raise ProblemError(
                409, "idempotency_conflict", "this idempotency key was used for another publication"
            )
        return Scheduled(existing)

    adaptation = await adaptations.get(session, brand_id, req.adaptation_id)
    if adaptation.status != "approved":
        raise ProblemError(409, "adaptation_not_approved", "only an approved adaptation goes out")
    if not await creative_qa.passed(session, "channel_adaptation", adaptation.id):
        raise ProblemError(409, "qa_not_passed", "the adaptation's newest QA has not passed")

    account = None
    if req.account_id is not None:
        account = await _account(session, brand_id, req.account_id, adaptation.channel)
        if adaptation.data_realm == "demo" and account.data_realm != "demo":
            raise ProblemError(
                422, "realm_mismatch", "content made on demo data goes only to demo accounts"
            )
        mode, reason = await capabilities.account_mode(session, account, adaptation.format)
    else:
        mode, reason = "assisted", "No account was chosen; a person posts it."

    live = (
        await session.execute(
            select(Publication.id, Publication.status).where(
                Publication.adaptation_id == adaptation.id,
                Publication.integration_account_id.is_(None)
                if account is None
                else Publication.integration_account_id == account.id,
                Publication.status.in_(LIVE),
            )
        )
    ).first()
    if live is not None:
        if live.status in {"published", "posted_by_person"}:
            # Already out: it has nothing to cancel, only a delete or an update.
            raise ProblemError(
                409, "already_posted", "this adaptation is already posted there", [str(live.id)]
            )
        raise ProblemError(
            409, "already_scheduled", "this adaptation is already going out there", [str(live.id)]
        )

    entry = await session.get(CalendarEntry, adaptation.calendar_entry_id)
    assert entry is not None  # noqa: S101 (composite FK)
    now = datetime.now(UTC)
    if req.scheduled_at is not None:
        when = _when(req.scheduled_at, now)
    elif entry.planned_at >= now + EARLIEST:
        when = _when(entry.planned_at, now)
    else:
        raise ProblemError(
            422, "scheduled_in_past", "the calendar time has passed; choose a new time"
        )

    realm = account.data_realm if account is not None else adaptation.data_realm
    if mode == "api" and realm == "live":
        await plans.check(
            session, ctx.org_id, "posts_month", await posts_in_month(session, ctx, when)
        )

    publication_id = uuid7()
    content = {
        "publication_id": str(publication_id),
        "format": adaptation.format,
        "copy": dict(adaptation.copy),
        "media": await _media(session, list(adaptation.asset_version_ids)),
    }
    row = Publication(
        id=publication_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        adaptation_id=adaptation.id,
        calendar_entry_id=adaptation.calendar_entry_id,
        integration_account_id=account.id if account is not None else None,
        channel=adaptation.channel,
        format=adaptation.format,
        mode=mode,
        mode_reason=reason or None,
        status="awaiting_person" if mode == "assisted" else "scheduled",
        scheduled_at=when,
        timezone=entry.timezone,
        idempotency_key=req.idempotency_key,
        content=content,
        attempts=0,
        data_realm=realm,
        scheduled_by=ctx.user_id,
    )
    if mode == "api":
        assert account is not None  # noqa: S101 (api mode needs an account)
        submitted = await gateway.submit(
            session,
            ctx,
            gateway.ActionRequestIn(
                brand_id=brand_id,
                action_type="content.publish",
                department=DEPARTMENT,
                idempotency_key=attempt_key(row, 1),
                payload=content,
                channel=adaptation.channel,
                target_ref={
                    "publication_id": str(publication_id),
                    "integration_account_id": str(account.id),
                    "platform": account.platform,
                    # The time it is asked for: the post may be moved later (r2-N2).
                    "scheduled_at": when.astimezone(UTC).isoformat(),
                },
            ),
            gateway.user_requester(ctx),
            integrations=integrations.AccountIntegrations(),
        )
        request = submitted.request
        if request.decision == "deny":
            return Scheduled(
                None,
                problem=ProblemError(
                    403,
                    "action_not_allowed",
                    "the Action Gateway refused it",
                    {"action_request_id": str(request.id), "reasons": request.reasons},
                ),
            )
        row.action_request_id = request.id
        if request.decision == "needs_approval":
            row.status = "awaiting_approval"
    session.add(row)
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(
            409, "already_scheduled", "this adaptation is already going out there"
        ) from None
    data = {
        "adaptation_id": str(adaptation.id),
        "integration_account_id": str(account.id) if account is not None else None,
        "mode": mode,
        "status": row.status,
        "scheduled_at": when.isoformat(),
        "action_request_id": str(row.action_request_id) if row.action_request_id else None,
    }
    await audit.record(
        session, ctx, "publishing.publication.scheduled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.scheduled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    await planning.work_moved_on(
        session,
        ctx,
        row.calendar_entry_id,
        "made",
        channel=row.channel,
        reason="Its post was scheduled.",
    )
    await _entry_follows(session, ctx, row, "Its post was scheduled for this time.")
    return Scheduled(row, created=True)


async def reschedule(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, publication_id: UUID, when: datetime
) -> Publication:
    row = await get(session, brand_id, publication_id)
    await session.refresh(row, with_for_update=True)
    if row.status not in RESCHEDULABLE:
        raise ProblemError(409, "not_reschedulable", f"a {row.status} publication keeps its time")
    before, held = row.scheduled_at, row.status == "held"
    row.scheduled_at = _when(when, datetime.now(UTC))
    if held:
        row.status, row.reason = "scheduled", None
    await session.flush()
    await session.refresh(row)
    data = {
        "from": before.isoformat(),
        "to": row.scheduled_at.isoformat(),
        "released": held,
        "mode": row.mode,
    }
    await audit.record(
        session, ctx, "publishing.publication.rescheduled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.rescheduled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    await _entry_follows(session, ctx, row, "Its post was moved to this time.")
    return row


async def follow_entry(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    entry_id: UUID,
    *,
    channel: str,
    was: datetime,
    now: datetime,
) -> list[Publication]:
    """The calendar entry moved from ``was`` to ``now``: its posts on the entry's channel that
    still go out at the entry's old time, and can still be moved, move with it (each one a
    reschedule with its own audit event). A post given a time of its own keeps it; one that is
    going out, out already or cancelled is never touched."""
    rows = await session.scalars(
        select(Publication).where(
            Publication.brand_id == brand_id,
            Publication.calendar_entry_id == entry_id,
            Publication.channel == channel,
            # A held post waits for a person's "Try again": moving the plan never releases it.
            Publication.status.in_([s for s in RESCHEDULABLE if s != "held"]),
            Publication.scheduled_at == was,
        )
    )
    return [await reschedule(session, ctx, brand_id, row.id, now) for row in list(rows)]


async def went_out(
    session: AsyncSession, brand_id: UUID, entry_id: UUID, *, channel: str
) -> Publication | None:
    """The entry's first post on its own channel that already went out (published, or posted
    by hand), if any: the entry stays on the day it went out (r2-N1)."""
    row: Publication | None = await session.scalar(
        select(Publication)
        .where(
            Publication.brand_id == brand_id,
            Publication.calendar_entry_id == entry_id,
            Publication.channel == channel,
            Publication.status.in_(["published", "posted_by_person"]),
        )
        .order_by(Publication.published_at.asc().nulls_last(), Publication.id)
        .limit(1)
    )
    return row


async def _entry_follows(
    session: AsyncSession, ctx: OrgContext, row: Publication, reason: str
) -> None:
    """The calendar entry moves to its post's time when all its posts on the entry's channel
    go out at one time (``planning.api.post_time_set``)."""
    times = await session.scalars(
        select(Publication.scheduled_at).where(
            Publication.calendar_entry_id == row.calendar_entry_id,
            Publication.channel == row.channel,
            Publication.status.in_(LIVE),
        )
    )
    await planning.post_time_set(
        session, ctx, row.calendar_entry_id, channel=row.channel, times=list(times), reason=reason
    )


async def cancel(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, publication_id: UUID
) -> Publication:
    row = await get(session, brand_id, publication_id)
    await session.refresh(row, with_for_update=True)
    if row.status == "cancelled":
        return row
    if row.status not in CANCELLABLE:
        raise ProblemError(
            409, "not_cancellable", f"a {row.status} publication cannot be cancelled"
        )
    previous = row.status
    row.status = "cancelled"
    row.cancelled_by = ctx.user_id
    row.cancelled_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    data = {"from": previous}
    await audit.record(
        session, ctx, "publishing.publication.cancelled", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.cancelled",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    return row


# What a link to a post looks like on each channel (assisted mode), from each platform's
# own link forms: Discord's message link (discord.com/channels/<server>/<channel>/<message>),
# Telegram's message links (t.me/<channel>/<id>, t.me/c/<id>/<id>; core.telegram.org/api/
# links), Bluesky's post address (bsky.app/profile/<handle>/post/<id>) and a Mastodon
# status's url on its server (<server>/@<user>/<id>; docs.joinmastodon.org, Status). Email,
# the website, Viber and LINE have no public link form for a post: any https address
# (a "view in browser" page, the page itself).
POST_LINKS: dict[str, re.Pattern[str]] = {
    "instagram": re.compile(
        r"^https://(www\.)?instagram\.com/(p|reel|reels|stories/[\w.]+)/[\w-]+/?(\?.*)?$"
    ),
    "facebook": re.compile(r"^https://(www\.|m\.)?facebook\.com/.+$"),
    "linkedin": re.compile(
        r"^https://(www\.)?linkedin\.com/(posts|feed/update|pulse|events)/[^\s]+$"
    ),
    "x": re.compile(r"^https://(www\.)?(x|twitter)\.com/\w{1,15}/status/\d+/?(\?.*)?$"),
    "youtube": re.compile(
        r"^https://((www\.|m\.)?youtube\.com/(watch\?v=|shorts/|live/)|youtu\.be/)[\w-]{6,}.*$"
    ),
    "whatsapp": re.compile(r"^https://(www\.)?whatsapp\.com/channel/[\w-]+.*$"),
    "discord": re.compile(
        r"^https://((ptb|canary)\.)?discord(app)?\.com/channels/\d+/\d+/\d+/?(\?.*)?$"
    ),
    "telegram": re.compile(r"^https://(t\.me|telegram\.me)/(c/\d+|\w{4,32})/\d+/?(\?.*)?$"),
    "bluesky": re.compile(r"^https://bsky\.app/profile/[\w.:-]+/post/\w+/?(\?.*)?$"),
    "mastodon": re.compile(
        r"^https://[^\s/]+\.[^\s/]+/(@[\w.-]+(@[^\s/]+)?/\d+|users/[\w.-]+/statuses/\d+)/?(\?.*)?$"
    ),
}
ANY_LINK = re.compile(r"^https://[^\s/]+\.[^\s/]+(/[^\s]*)?$")


def link_fits(channel: str, url: str) -> bool:
    return bool(POST_LINKS.get(channel, ANY_LINK).match(url))


async def posted(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    publication_id: UUID,
    url: str,
    posted_at: datetime | None = None,
) -> Publication:
    """A person posted an assisted publication and gives its link (backlog 5.3.5). It stays
    unverified: only a connected account's read can verify a post."""
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person says it was posted")
    row = await get(session, brand_id, publication_id)
    await session.refresh(row, with_for_update=True)
    if row.status == "posted_by_person" and row.url == url:
        return row
    if row.status != "awaiting_person":
        raise ProblemError(
            409, "not_awaiting_person", f"a {row.status} publication is not posted by hand"
        )
    if not link_fits(row.channel, url):
        raise ProblemError(
            422, "link_not_for_channel", f"that is not a link to a {row.channel} post", [url]
        )
    now = datetime.now(UTC)
    when = posted_at.astimezone(UTC) if posted_at is not None else now
    if posted_at is not None and posted_at.tzinfo is None:
        raise ProblemError(422, "validation_failed", "give the time with its UTC offset")
    if when > now + timedelta(minutes=5):
        raise ProblemError(422, "posted_in_future", "it cannot have been posted later than now")
    row.status = "posted_by_person"
    row.url = url
    row.posted_by = ctx.user_id
    row.published_at = when
    await session.flush()
    await session.refresh(row)
    data = {"url": url, "posted_at": when.isoformat()}
    await audit.record(
        session, ctx, "publishing.publication.posted_by_person", "publication", row.id, data
    )
    await outbox.emit(
        session,
        ctx,
        "publishing.publication.posted_by_person",
        "publication",
        row.id,
        data,
        brand_id=brand_id,
    )
    await planning.work_moved_on(
        session,
        ctx,
        row.calendar_entry_id,
        "made",
        channel=row.channel,
        reason="Its post was posted by hand.",
    )
    return row


async def metrics(
    session: AsyncSession, brand_id: UUID, publication_id: UUID, *, today: date
) -> post_numbers.PostMetrics:
    """A published post's numbers (backlog 5.5.1), from the account's measurement source.
    A post a person made, or one not verified yet, has none: each says why."""
    row = await get(session, brand_id, publication_id)
    if row.status == "posted_by_person":
        return post_numbers.none_read(
            "A person posted it, so no connected account reads its numbers."
        )
    if row.status != "published" or row.external_id is None:
        return post_numbers.none_read("Numbers are read once the post is published and verified.")
    account = (
        await session.get(IntegrationAccount, row.integration_account_id)
        if row.integration_account_id is not None
        else None
    )
    if account is None or account.data_source_id is None:
        return post_numbers.none_read("This account does not report post numbers.")
    return await post_numbers.post_metrics(
        session,
        brand_id,
        data_source_id=account.data_source_id,
        post_ref=row.external_id,
        today=today,
    )


__all__ = [
    "OPEN",
    "Publication",
    "ScheduleIn",
    "Scheduled",
    "cancel",
    "get",
    "link_fits",
    "listed",
    "metrics",
    "posted",
    "reschedule",
    "schedule",
]


async def posts_in_month(session: AsyncSession, ctx: OrgContext, when: datetime) -> int:
    """Live posts going out by API in the UTC month of ``when`` (plan limit ``posts_month``):
    every one not failed, cancelled or deleted."""
    start = when.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    count = await session.scalar(
        select(func.count())
        .select_from(Publication)
        .where(
            Publication.organization_id == ctx.org_id,
            Publication.data_realm == "live",
            Publication.mode == "api",
            Publication.status.in_(LIVE),
            Publication.scheduled_at >= start,
            Publication.scheduled_at < end,
        )
    )
    return int(count or 0)
