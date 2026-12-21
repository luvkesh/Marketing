"""Inspirations: what a brand's content should take after (owner ask, 2026-12-21).

A person adds one as a link (a competitor's post, a page from another industry), a note
("a GTA 6 style meme") or a picture they upload to the media library (``asset_id``), and
says what to take from it. Or they pick something the app caught (``caught``): a rising
search term, a festival or season ahead, a competitor's change; ``caught_ref`` names it
(``trend:<id>``, ``season:<id>``, ``competitor:<id>``) so the same thing is kept once.

A brief names up to five (``content_brief.inspiration_ids``, checked by
``mos.creative.briefs``), and the writer is given each one with what to take from it
(``for_writer``), so the content covers them. People see on the brief and the content
which inspirations it was asked to cover, and judge that when they approve. A picture is
kept as a reference only: it has no licence, so the checks refuse it in a post. Nothing
here calls a model.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.competitors.models import CompetitorChange
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative.models import (
    INSPIRATION_KINDS,
    INSPIRATION_SOURCES,
    MAX_BRIEF_INSPIRATIONS,
    CreativeAsset,
    Inspiration,
)
from mos.research import trends
from mos.research.models import TrendSignal

MAX_TITLE: Final = 200
MAX_NOTE: Final = 1000
MAX_URL: Final = 2000
MAX_LISTED: Final = 200
# "scout": an item the trend scout named (mos.research.trend_scouts), with no source.
CAUGHT_KINDS: Final = ("trend", "season", "competitor", "scout")
# What the app caught that is still worth a post: signals and changes from the last weeks.
CAUGHT_DAYS: Final = 45
MAX_CAUGHT: Final = 12
SOURCE_LABEL: Final = {
    "competitor": "A competitor's post",
    "other_industry": "From another industry",
    "trend": "Something trending",
    "own": "One of our own",
    "other": "An idea",
    "caught": "Caught by your AI team",
}


@dataclass(frozen=True)
class NewInspiration:
    kind: str
    source: str
    title: str
    note: str | None = None
    url: str | None = None
    asset_id: UUID | None = None
    caught_ref: str | None = None


@dataclass(frozen=True)
class Caught:
    """Something the app found on its own, which a person can use as an inspiration."""

    ref: str
    kind: str
    title: str
    detail: str
    day: date


def _person(ctx: OrgContext) -> UUID:
    if ctx.actor_type != "user" or ctx.actor_id is None:
        raise ProblemError(403, "person_required", "a person adds an inspiration")
    return ctx.actor_id


def _text(value: str | None, limit: int, code: str, what: str) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if len(value) > limit:
        raise ProblemError(422, code, f"keep {what} to {limit} characters")
    return value or None


def _url(value: str | None) -> str | None:
    value = (value or "").strip() or None
    if value is None:
        return None
    if len(value) > MAX_URL or not value.startswith(("https://", "http://")):
        raise ProblemError(422, "url_invalid", "a link starts with https:// or http://")
    return value


def _caught_ref(value: str | None) -> str | None:
    if value is None:
        return None
    kind, _, ident = value.partition(":")
    try:
        UUID(ident)
    except ValueError:
        raise ProblemError(422, "caught_ref_invalid", "unknown caught item") from None
    if kind not in CAUGHT_KINDS:
        raise ProblemError(422, "caught_ref_invalid", "unknown caught item")
    return value


async def get(session: AsyncSession, brand_id: UUID, inspiration_id: UUID) -> Inspiration:
    row = await session.get(Inspiration, inspiration_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("inspiration")
    return row


async def listed(
    session: AsyncSession, brand_id: UUID, *, include_removed: bool = False
) -> list[Inspiration]:
    """Newest first."""
    query = select(Inspiration).where(Inspiration.brand_id == brand_id)
    if not include_removed:
        query = query.where(Inspiration.status == "active")
    rows = await session.scalars(
        query.order_by(Inspiration.created_at.desc(), Inspiration.id.desc()).limit(MAX_LISTED)
    )
    return list(rows)


async def by_id(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, Inspiration]:
    if not ids:
        return {}
    rows = await session.scalars(select(Inspiration).where(Inspiration.id.in_(list(ids))))
    return {r.id: r for r in rows}


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: NewInspiration, *, realm: str
) -> Inspiration:
    who = _person(ctx)
    if "creative.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "adding inspirations needs 'creative.write'")
    if body.kind not in INSPIRATION_KINDS:
        raise ProblemError(422, "kind_invalid", "an inspiration is a picture, a link or a note")
    if body.source not in INSPIRATION_SOURCES:
        raise ProblemError(422, "source_invalid", "unknown kind of inspiration")
    title = _text(body.title, MAX_TITLE, "title_too_long", "the title")
    if title is None:
        raise ProblemError(422, "title_required", "say in a few words what it is")
    note = _text(body.note, MAX_NOTE, "note_too_long", "what to take from it")
    url = _url(body.url)
    caught_ref = _caught_ref(body.caught_ref)
    if (body.source == "caught") != (caught_ref is not None):
        raise ProblemError(422, "caught_ref_invalid", "only a caught item names what was caught")
    if body.kind == "link" and url is None:
        raise ProblemError(422, "url_required", "add the link")
    if body.kind == "picture":
        if body.asset_id is None:
            raise ProblemError(422, "picture_required", "upload the picture first")
        asset = await session.get(CreativeAsset, body.asset_id)
        if asset is None or asset.brand_id != brand_id:
            raise not_found("picture")
        if asset.kind != "image" or asset.status != "active":
            raise ProblemError(422, "not_a_picture", "an inspiration picture is an image")
    elif body.asset_id is not None:
        raise ProblemError(422, "picture_unexpected", "only a picture inspiration keeps a file")
    if caught_ref is not None:
        kept = await session.scalar(
            select(Inspiration).where(
                Inspiration.brand_id == brand_id,
                Inspiration.caught_ref == caught_ref,
                Inspiration.status == "active",
            )
        )
        if kept is not None:
            return kept
    row = Inspiration(
        organization_id=ctx.org_id,
        brand_id=brand_id,
        kind=body.kind,
        source=body.source,
        title=title,
        note=note,
        url=url,
        asset_id=body.asset_id,
        caught_ref=caught_ref,
        status="active",
        created_by=who,
        data_realm=realm,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative.inspiration_added",
        "inspiration",
        row.id,
        {"brand_id": str(brand_id), "kind": row.kind, "source": row.source},
    )
    return row


async def remove(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, inspiration_id: UUID
) -> Inspiration:
    """Out of the list; briefs that name it keep it."""
    _person(ctx)
    if "creative.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "removing inspirations needs 'creative.write'")
    row = await get(session, brand_id, inspiration_id)
    if row.status == "removed":
        return row
    row.status = "removed"
    await session.flush()
    await audit.record(
        session,
        ctx,
        "creative.inspiration_removed",
        "inspiration",
        row.id,
        {"brand_id": str(brand_id)},
    )
    return row


async def check(session: AsyncSession, brand_id: UUID, ids: Sequence[UUID]) -> None:
    """A brief names at most five of the brand's own active inspirations, each once."""
    if len(set(ids)) != len(ids):
        raise ProblemError(422, "duplicate_inspiration", "each inspiration may be named once")
    if len(ids) > MAX_BRIEF_INSPIRATIONS:
        raise ProblemError(
            422, "too_many_inspirations", f"at most {MAX_BRIEF_INSPIRATIONS} inspirations"
        )
    found = await by_id(session, ids)
    bad = [
        str(i)
        for i in ids
        if i not in found or found[i].brand_id != brand_id or found[i].status != "active"
    ]
    if bad:
        raise ProblemError(
            422, "inspiration_not_found", "unknown inspiration for this brand", {"ids": bad}
        )


def line(row: Inspiration) -> str:
    """One inspiration for the writer, in words."""
    what = SOURCE_LABEL.get(row.source, "An idea")
    text = f"{what}: {row.title}"
    if row.url:
        text += f" ({row.url})"
    if row.kind == "picture":
        text += " (a picture the owner uploaded)"
    text += f". Take from it: {row.note}" if row.note else ". Take its idea and tone."
    return text[:700]


async def for_writer(session: AsyncSession, ids: Sequence[UUID]) -> str | None:
    """The notes block that asks the writer to cover each inspiration, or None."""
    found = await by_id(session, ids)
    rows = [found[i] for i in ids if i in found]
    if not rows:
        return None
    lines = "\n".join(f"- {line(r)}" for r in rows)
    return (
        "Inspirations to cover. The owner picked these; the content must clearly take after "
        "each one, in the brand's own voice and without copying anyone's words or claims:\n" + lines
    )


async def caught(session: AsyncSession, brand_id: UUID, today: date) -> list[Caught]:
    """What the app caught for the brand by itself that is still new: rising search terms
    and competitor changes from the last weeks, newest first (festivals and seasons come
    from ``mos.seasons``, which the route adds)."""
    since = today - timedelta(days=CAUGHT_DAYS)
    out: list[Caught] = []
    signals = await session.scalars(
        select(TrendSignal)
        .where(
            TrendSignal.brand_id == brand_id,
            TrendSignal.status == "new",
            TrendSignal.current_end >= since,
        )
        .order_by(TrendSignal.current_end.desc(), TrendSignal.id)
        .limit(MAX_CAUGHT)
    )
    for s in signals:
        out.append(Caught(f"trend:{s.id}", "trend", s.term, trends.sentence(s), s.current_end))
    changes = await session.scalars(
        select(CompetitorChange)
        .where(
            CompetitorChange.brand_id == brand_id,
            CompetitorChange.status == "new",
        )
        .order_by(CompetitorChange.created_at.desc(), CompetitorChange.id)
        .limit(MAX_CAUGHT)
    )
    for c in changes:
        day = c.created_at.date()
        if day < since:
            continue
        out.append(Caught(f"competitor:{c.id}", "competitor", c.summary[:200], c.summary, day))
    out.sort(key=lambda c: (c.day, c.ref), reverse=True)
    return out[:MAX_CAUGHT]
