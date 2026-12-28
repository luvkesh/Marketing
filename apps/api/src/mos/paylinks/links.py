"""Tracked links and the brand's link page (backlog P.1.5).

A tracked link points at a page of the business's own (HTTPS only). Its public address
(``<go base>/<token>``) counts the click and sends the visitor on, with UTM values added
that name the link: its placement as the source, ``link`` as the medium, its campaign when
it has one, and its code as the content. Orders the brand's systems then report with those
values are attributed to the link like any other touchpoint, so no second count of money is
kept here.

The link page (``<bio base>/<token>``) lists the links the brand chose, for the one link an
Instagram bio allows. Both addresses carry a signed token that names the organization and
the link or brand: there is no table that spans organizations, which is also why the
addresses are long rather than short.

A click is counted when the address is asked for, so link previews made by messaging apps
count too: clicks are a ceiling, said so wherever they are shown. A link's destination and
placement never change (old posts keep pointing at it); it is archived instead, and an
archived link sends nobody on.
"""

import ipaddress
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from urllib.parse import unquote_plus, urlencode, urlsplit, urlunsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.commerce import utm
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.paylinks import upi
from mos.paylinks.models import MAX_NAME, MAX_URL, STAFF, TrackedLink, TrackedLinkClickDay
from mos.paylinks.service import Placement, Status, new_code
from mos.tenancy.models import Brand

MEDIUM: Final = "link"
MAX_ON_BIO: Final = 12


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=MAX_NAME, description="Shown on the link page.")
    placement: Placement
    url: str = Field(min_length=12, max_length=MAX_URL, description="An HTTPS address.")
    campaign_id: UUID | None = None
    calendar_entry_id: UUID | None = Field(
        default=None,
        description="The planned post it is for: orders that come through it are that post's "
        '(the morning page\'s "what each post brought in").',
    )
    on_bio: bool = Field(default=False, description="Show it on the brand's link page.")


class BioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on_bio: bool


def _ip_literal(host: str) -> bool:
    """True for an address written as numbers (IPv4, IPv6, or forms such as 0x7f.1 that a
    browser still reads as an IP address): a public website has a name."""
    try:
        ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
    except ValueError:
        # Every label numeric (or hex): a browser reads "2130706433" or "0x7f.0.0.1" as an IP.
        labels = host.split(".")
        return all(re.fullmatch(r"(0x[0-9a-f]*|[0-9]+)", label, re.I) for label in labels)
    return True


def _local_name(host: str) -> bool:
    name = host.lower().rstrip(".")
    return name == "localhost" or name.endswith((".localhost", ".local", ".internal"))


def safe_destination(url: str) -> bool:
    """True when a stored address still passes :func:`destination` (one saved before the
    checks it now fails is not followed)."""
    try:
        destination(url)
    except ProblemError:
        return False
    return True


def destination(value: str) -> str:
    """The address as stored: HTTPS, a real host, no sign-in details, no fragment-only or
    script addresses. Raises ``ProblemError`` 422 ``invalid_url``."""
    text = value.strip()
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        raise ProblemError(422, "invalid_url", "that is not a web address") from None
    if parts.scheme != "https":
        raise ProblemError(422, "invalid_url", "the address must start with https://")
    if parts.username is not None or parts.password is not None:
        raise ProblemError(422, "invalid_url", "the address must not hold a name or password")
    if "." not in host or host.startswith(".") or host.endswith(".") or port not in (None, 443):
        raise ProblemError(422, "invalid_url", "the address needs a public website name")
    if _ip_literal(host) or _local_name(host):
        # 169.254.169.254, 10.0.0.1, ::1 or localhost: our short link must never send a
        # visitor to an inside or metadata address (bug t6-8).
        raise ProblemError(422, "invalid_url", "the address needs a public website name")
    if any(ord(c) < 0x21 or ord(c) == 0x7F for c in text):
        raise ProblemError(422, "invalid_url", "the address must not hold spaces")
    return text


def tagged(link: TrackedLink) -> str:
    """Where the link sends a visitor: its address with our UTM values in place of the same
    keys it had. Keys we do not write (the business's own ``utm_term``, or ``utm_campaign``
    when no campaign is chosen) stay, and the rest of the query is kept exactly as written
    (no ``%20`` turned into ``+``, no ``=`` added to a bare flag: bug t2-12)."""
    parts = urlsplit(link.url)
    ours = [("utm_source", link.placement), ("utm_medium", MEDIUM)]
    if link.campaign_id is not None:
        ours.append(("utm_campaign", utm.ref(link.campaign_id)))
    ours.append(("utm_content", link.code))
    written = {key for key, _ in ours}
    kept = [
        piece
        for piece in parts.query.split("&")
        if piece and unquote_plus(piece.split("=", 1)[0]) not in written
    ]
    return urlunsplit(parts._replace(query="&".join([*kept, urlencode(ours)])))


async def _on_bio(session: AsyncSession, brand_id: UUID) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(TrackedLink)
        .where(
            TrackedLink.brand_id == brand_id,
            TrackedLink.status == "active",
            TrackedLink.on_bio.is_(True),
        )
    )
    return int(count or 0)


def _bio_full() -> ProblemError:
    return ProblemError(
        409, "bio_full", f"the link page shows at most {MAX_ON_BIO} links; take one off first"
    )


async def create(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, body: LinkIn
) -> TrackedLink:
    try:
        name = upi.words(body.name, MAX_NAME)
    except upi.UpiError as exc:
        raise ProblemError(422, "invalid_text", str(exc)) from None
    url = destination(body.url)
    if body.on_bio and await _on_bio(session, brand_id) >= MAX_ON_BIO:
        raise _bio_full()
    return await _made(
        session,
        ctx,
        brand_id,
        name=name,
        placement=body.placement,
        url=url,
        campaign_id=body.campaign_id,
        calendar_entry_id=body.calendar_entry_id,
        on_bio=body.on_bio,
    )


async def create_for_person(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, *, name: str, url: str
) -> TrackedLink:
    """One person's own link (placement ``staff``) for a post the team shares
    (``mos.advocacy``): counted and tagged like any tracked link, kept off the brand's list
    of links and its link page. ``ctx`` is that person's."""
    return await _made(
        session,
        ctx,
        brand_id,
        name=name[:MAX_NAME],
        placement=STAFF,
        url=destination(url),
        campaign_id=None,
        calendar_entry_id=None,
        on_bio=False,
    )


async def _made(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    *,
    name: str,
    placement: str,
    url: str,
    campaign_id: UUID | None,
    calendar_entry_id: UUID | None,
    on_bio: bool,
) -> TrackedLink:
    for _ in range(5):
        row = TrackedLink(
            organization_id=ctx.org_id,
            brand_id=brand_id,
            code=new_code(),
            name=name,
            placement=placement,
            url=url,
            campaign_id=campaign_id,
            calendar_entry_id=calendar_entry_id,
            on_bio=on_bio,
            status="active",
            created_by=ctx.user_id,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError as exc:
            if "calendar_entry" in str(exc.orig):
                raise ProblemError(
                    422, "unknown_calendar_entry", "the brand has no planned post with this id"
                ) from None
            if "campaign" in str(exc.orig):
                raise ProblemError(
                    422, "unknown_campaign", "the brand has no campaign with this id"
                ) from None
            continue  # the code was taken: draw another
        await audit.record(
            session,
            ctx,
            "tracked_link.created",
            "tracked_link",
            row.id,
            {
                "brand_id": str(brand_id),
                "code": row.code,
                "placement": row.placement,
                "url": row.url,
                "on_bio": row.on_bio,
                "campaign_id": None if row.campaign_id is None else str(row.campaign_id),
                "calendar_entry_id": None
                if row.calendar_entry_id is None
                else str(row.calendar_entry_id),
            },
        )
        await session.refresh(row)
        return row
    raise ProblemError(503, "code_unavailable", "no free code was found; try again")


def _theirs() -> ColumnElement[bool]:
    """The brand's own links: not the ones its people made for themselves (``staff``), which
    Team Megaphone shows and only their makers hand out."""
    return TrackedLink.placement != STAFF


async def listed(
    session: AsyncSession, brand_id: UUID, *, status: Status | None, limit: int, offset: int
) -> list[TrackedLink]:
    stmt = select(TrackedLink).where(TrackedLink.brand_id == brand_id, _theirs())
    if status is not None:
        stmt = stmt.where(TrackedLink.status == status)
    rows = await session.scalars(
        stmt.order_by(TrackedLink.created_at.desc(), TrackedLink.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def counted(session: AsyncSession, brand_id: UUID, *, status: Status | None) -> int:
    """How many links ``listed`` pages through."""
    stmt = (
        select(func.count())
        .select_from(TrackedLink)
        .where(TrackedLink.brand_id == brand_id, _theirs())
    )
    if status is not None:
        stmt = stmt.where(TrackedLink.status == status)
    return int(await session.scalar(stmt) or 0)


async def _locked(session: AsyncSession, brand_id: UUID, link_id: UUID) -> TrackedLink:
    row: TrackedLink | None = await session.scalar(
        select(TrackedLink)
        .where(TrackedLink.brand_id == brand_id, TrackedLink.id == link_id, _theirs())
        .with_for_update()
    )
    if row is None:
        raise not_found("tracked link")
    return row


async def get(session: AsyncSession, brand_id: UUID, link_id: UUID) -> TrackedLink:
    row: TrackedLink | None = await session.scalar(
        select(TrackedLink).where(
            TrackedLink.brand_id == brand_id, TrackedLink.id == link_id, _theirs()
        )
    )
    if row is None:
        raise not_found("tracked link")
    return row


async def archive(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, link_id: UUID, *, now: datetime
) -> TrackedLink:
    """The link sends nobody on any more and leaves the link page; again changes nothing."""
    row = await _locked(session, brand_id, link_id)
    if row.status == "archived":
        return row
    row.status, row.archived_at, row.archived_by = "archived", now, ctx.user_id
    row.on_bio = False
    row.updated_at = func.now()
    await session.flush()
    await audit.record(
        session,
        ctx,
        "tracked_link.archived",
        "tracked_link",
        row.id,
        {"brand_id": str(brand_id), "code": row.code},
    )
    await session.refresh(row)
    return row


async def set_bio(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, link_id: UUID, on_bio: bool
) -> TrackedLink:
    """Puts a link on the brand's link page or takes it off. 409 ``link_archived``,
    ``bio_full``."""
    row = await _locked(session, brand_id, link_id)
    if row.on_bio == on_bio:
        return row
    if row.status != "active":
        raise ProblemError(409, "link_archived", "an archived link cannot be shown")
    if on_bio and await _on_bio(session, brand_id) >= MAX_ON_BIO:
        raise _bio_full()
    row.on_bio = on_bio
    row.updated_at = func.now()
    await session.flush()
    await audit.record(
        session,
        ctx,
        "tracked_link.bio_changed",
        "tracked_link",
        row.id,
        {"brand_id": str(brand_id), "code": row.code, "on_bio": on_bio},
    )
    await session.refresh(row)
    return row


async def clicks(session: AsyncSession, brand_id: UUID, link_ids: list[UUID]) -> dict[UUID, int]:
    """Clicks per link, all days; a link never clicked is absent."""
    if not link_ids:
        return {}
    rows = await session.execute(
        select(TrackedLinkClickDay.link_id, func.sum(TrackedLinkClickDay.clicks))
        .where(TrackedLinkClickDay.brand_id == brand_id, TrackedLinkClickDay.link_id.in_(link_ids))
        .group_by(TrackedLinkClickDay.link_id)
    )
    return {link_id: int(total) for link_id, total in rows}


# --- the public addresses -------------------------------------------------------------------


async def follow(
    session: AsyncSession, org_id: UUID, link_id: UUID, *, now: datetime, count: bool = True
) -> str | None:
    """Counts one click of an active link and gives where it leads; None for an archived or
    unknown link (the session is its organization's). ``count=False`` (a HEAD request or a
    link-preview bot, not a person) gives where it leads and counts nothing."""
    link: TrackedLink | None = await session.scalar(
        select(TrackedLink).where(TrackedLink.id == link_id, TrackedLink.status == "active")
    )
    if link is None or not safe_destination(link.url):
        return None
    if not count:
        return tagged(link)
    await session.execute(
        insert(TrackedLinkClickDay)
        .values(
            organization_id=org_id,
            brand_id=link.brand_id,
            link_id=link.id,
            day=now.date(),
            clicks=1,
        )
        .on_conflict_do_update(
            index_elements=["link_id", "day"], set_={"clicks": TrackedLinkClickDay.clicks + 1}
        )
    )
    return tagged(link)


@dataclass(frozen=True)
class BioPage:
    brand: str
    links: list[TrackedLink]


async def bio(session: AsyncSession, brand_id: UUID) -> BioPage | None:
    """The brand's link page: its name and the active links it chose, oldest first (the
    order they were added). None for an unknown brand."""
    brand = await session.scalar(select(Brand.name).where(Brand.id == brand_id))
    if brand is None:
        return None
    rows = await session.scalars(
        select(TrackedLink)
        .where(
            TrackedLink.brand_id == brand_id,
            TrackedLink.status == "active",
            TrackedLink.on_bio.is_(True),
        )
        .order_by(TrackedLink.created_at, TrackedLink.id)
    )
    return BioPage(brand, list(rows))
