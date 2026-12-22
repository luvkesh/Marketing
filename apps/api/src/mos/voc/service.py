"""Voice of customer (growth backlog G.8.1): the brand's themes and the ``voc@1`` counts.

Themes are edited by a person (``knowledge.write``); counting reads comments, WhatsApp
messages and reviews already stored by their syncs, in one data realm. Nothing here calls
a model: a summary in words (G.8.2) is a later agent that reads these counts.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.community.models import CommunityComment
from mos.community.whatsapp import CHANNEL as WHATSAPP
from mos.community.whatsapp import STOPPED, STOPPED_NO_NUMBER
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.core.ids import uuid7
from mos.reputation.models import Review
from mos.voc import themes as voc
from mos.voc.models import MAX_TERM, MAX_TERMS, MAX_THEMES, VocTheme

MAX_DAYS: Final = 365
MAX_LISTED: Final = 50


def _person(ctx: OrgContext) -> UUID:
    if ctx.user_id is None:
        raise ProblemError(403, "person_required", "a person edits the themes")
    return ctx.user_id


def _clean(name: str, terms: Sequence[str]) -> tuple[str, list[str]]:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 60:
        raise ProblemError(422, "validation_failed", "a theme's name is 1 to 60 characters")
    if name.casefold() in {v.casefold() for v in voc.FLAG_THEMES.values()}:
        # A built-in theme (review flags) is always counted: a second one of that name confuses.
        raise ProblemError(409, "theme_exists", "a theme with this name exists")
    cleaned: list[str] = []
    for term in terms:
        t = voc.normalize(term)
        if not t:
            continue
        if len(t) > MAX_TERM:
            raise ProblemError(422, "validation_failed", f"a term is at most {MAX_TERM} characters")
        if t not in cleaned:
            cleaned.append(t)
    if not 1 <= len(cleaned) <= MAX_TERMS:
        raise ProblemError(422, "validation_failed", f"a theme has 1 to {MAX_TERMS} terms")
    return name, cleaned


def _facts(row: VocTheme) -> dict[str, Any]:
    return {"name": row.name, "terms": list(row.terms)}


async def listed(session: AsyncSession, brand_id: UUID) -> list[VocTheme]:
    q = select(VocTheme).where(VocTheme.brand_id == brand_id, VocTheme.archived_at.is_(None))
    return list(await session.scalars(q.order_by(VocTheme.created_at, VocTheme.id)))


async def get(session: AsyncSession, brand_id: UUID, theme_id: UUID) -> VocTheme:
    row = await session.get(VocTheme, theme_id)
    if row is None or row.brand_id != brand_id or row.archived_at is not None:
        raise not_found("theme")
    return row


async def add(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, name: str, terms: Sequence[str]
) -> VocTheme:
    user = _person(ctx)
    name, cleaned = _clean(name, terms)
    active = await session.scalar(
        select(func.count()).where(VocTheme.brand_id == brand_id, VocTheme.archived_at.is_(None))
    )
    if (active or 0) >= MAX_THEMES:
        raise ProblemError(422, "too_many_themes", f"at most {MAX_THEMES} themes per brand")
    row = VocTheme(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        name=name,
        terms=cleaned,
        created_by=user,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "theme_exists", "a theme with this name exists") from None
    await audit.record(session, ctx, "voc.theme.added", "voc_theme", row.id, _facts(row))
    return row


async def change(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    theme_id: UUID,
    name: str,
    terms: Sequence[str],
) -> VocTheme:
    _person(ctx)
    name, cleaned = _clean(name, terms)
    row = await get(session, brand_id, theme_id)
    before = _facts(row)
    row.name, row.terms = name, cleaned
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError:
        raise ProblemError(409, "theme_exists", "a theme with this name exists") from None
    await session.refresh(row)
    await audit.record(
        session,
        ctx,
        "voc.theme.changed",
        "voc_theme",
        row.id,
        {"before": before, "after": _facts(row)},
    )
    return row


async def archive(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, theme_id: UUID, now: datetime
) -> None:
    user = _person(ctx)
    row = await get(session, brand_id, theme_id)
    row.archived_at, row.archived_by = now, user
    await session.flush()
    await audit.record(session, ctx, "voc.theme.archived", "voc_theme", row.id, _facts(row))


async def messages(
    session: AsyncSession, brand_id: UUID, realm: str, start: datetime, end: datetime
) -> list[voc.Message]:
    """Customers' messages from ``start`` (inclusive) to ``end`` (exclusive), oldest first."""
    found: list[voc.Message] = []
    comments = select(CommunityComment).where(
        CommunityComment.brand_id == brand_id,
        CommunityComment.data_realm == realm,
        CommunityComment.commented_at >= start,
        CommunityComment.commented_at < end,
        CommunityComment.category.is_distinct_from("spam"),
        CommunityComment.note.is_distinct_from(STOPPED),
        CommunityComment.note.is_distinct_from(STOPPED_NO_NUMBER),
    )
    for c in await session.scalars(comments):
        source = "whatsapp" if c.channel == WHATSAPP else "comment"
        found.append(voc.Message(source, c.id, c.channel, c.text, c.commented_at))
    reviews = select(Review).where(
        Review.brand_id == brand_id,
        Review.data_realm == realm,
        Review.reviewed_at >= start,
        Review.reviewed_at < end,
    )
    for r in await session.scalars(reviews):
        found.append(voc.Message("review", r.id, r.channel, r.text, r.reviewed_at, tuple(r.flags)))
    found.sort(key=lambda m: (m.at, str(m.ref)))
    return found


async def counted(
    session: AsyncSession, brand_id: UUID, realm: str, end: datetime, days: int
) -> voc.Result:
    if not 1 <= days <= MAX_DAYS:
        raise ProblemError(422, "validation_failed", f"days is 1 to {MAX_DAYS}")
    start = end - timedelta(days=days)
    current = await messages(session, brand_id, realm, start, end)
    before = await messages(session, brand_id, realm, start - timedelta(days=days), start)
    themes = [voc.Theme(str(t.id), t.name, tuple(t.terms)) for t in await listed(session, brand_id)]
    return voc.count(themes, current, before)


async def theme_messages(
    session: AsyncSession, brand_id: UUID, realm: str, key: str, end: datetime, days: int
) -> list[voc.Message]:
    """The messages a theme counted in the period, newest first (at most ``MAX_LISTED``)."""
    if not 1 <= days <= MAX_DAYS:
        raise ProblemError(422, "validation_failed", f"days is 1 to {MAX_DAYS}")
    if key.startswith("flag:"):
        if key.removeprefix("flag:") not in voc.FLAG_THEMES:
            raise not_found("theme")
        theme = voc.Theme(key, voc.FLAG_THEMES[key.removeprefix("flag:")], ())
    else:
        try:
            row = await get(session, brand_id, UUID(key))
        except ValueError:
            raise not_found("theme") from None
        theme = voc.Theme(key, row.name, tuple(row.terms))
    found = await messages(session, brand_id, realm, end - timedelta(days=days), end)
    return [m for m in reversed(found) if voc.matches(theme, m)][:MAX_LISTED]
