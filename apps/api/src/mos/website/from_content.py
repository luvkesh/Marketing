"""New pages from approved content (backlog 6.4.1).

An approved website adaptation (``website/blog_post`` or ``website/landing_page``) whose
newest creative QA passed becomes a draft new-page site change, named by the change
(``site_change.adaptation_id``). From there it is any other site change: its own checks
run when it is sent for review (``mos.website.checks``), a person who did not draft it
approves it, and publishing goes through the Action Gateway with verification. So the
content passes both the creative checks and the change checks before it reaches the site.

The adaptation's fields become the page's: ``title`` its title, ``text`` its body and
``description`` its meta description (and a post's excerpt), each only where the CMS takes
that field. The text is plain: blank lines part paragraphs, a line starting ``#`` is a
heading (H2, or H3 for ``###``; the CMS shows the title as the H1) and a block whose lines
all start ``- `` is a list. Everything else is escaped, so the body never carries markup the
writer did not see. A blog post becomes a CMS ``post`` and a landing page a ``page``, unless
the person picks another kind; the slug comes from the title unless given. The claims are
the master content's, so the change's figure check reads the same approved claims.

One piece of content has one page: drafting it again replaces its open draft at the same
address and is refused (409 ``already_on_site``) while another of its changes is open
elsewhere, on its way to a site, or published. A rejected, failed or rolled back change
frees it.

The calendar (6.4.2) reads the pages of its entries (:func:`of_entries`): each website
placement links to its page's change and shows its state, verified once published.
"""

import re
import unicodedata
from datetime import date
from html import escape
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors.sdk import Website
from mos.core.db import OrgContext
from mos.core.errors import ProblemError, not_found
from mos.creative import qa as creative_qa
from mos.creative.models import ChannelAdaptation, MasterContent
from mos.planning import calendar
from mos.planning.models import CalendarEntry
from mos.tenancy.models import Brand
from mos.website import changes
from mos.website.models import CHANGE_OPEN, MAX_CHANGE_CLAIMS, Site, SiteChange

CHANNEL: Final = "website"
# The creative format and the kind of CMS page it becomes by default.
FORMAT_KINDS: Final = {"blog_post": "post", "landing_page": "page"}
# Changes that no longer hold the content's page.
_FREED: Final = ("rejected", "superseded", "failed", "rolled_back")
_HEADING: Final = re.compile(r"^(#{1,6})\s+(.+)$")
_LIST_ITEM: Final = re.compile(r"^[-*]\s+(.+)$")


def body_html(text: str) -> str:
    """The plain text of an adaptation as page HTML (see the module docstring)."""
    blocks = re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip())
    out: list[str] = []
    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        items = [_LIST_ITEM.match(line) for line in lines]
        heading = _HEADING.match(lines[0]) if len(lines) == 1 else None
        if all(items):
            out.append(
                "<ul>" + "".join(f"<li>{escape(m.group(1))}</li>" for m in items if m) + "</ul>"
            )
        elif heading:
            level = 3 if len(heading.group(1)) >= 3 else 2
            out.append(f"<h{level}>{escape(heading.group(2).strip())}</h{level}>")
        else:
            out.append("<p>" + "<br>".join(escape(line) for line in lines) + "</p>")
    return "\n".join(out)


def slug_of(title: str) -> str:
    """Lower-case ASCII letters and digits joined by -, cut at a word within the slug limit;
    empty when the title has none (the person then gives one)."""
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z0-9]+", plain)
    slug = ""
    for word in words:
        longer = f"{slug}-{word}" if slug else word
        if len(longer) > changes.MAX_SLUG:
            break
        slug = longer
    return slug or (words[0][: changes.MAX_SLUG] if words else "")


def page_fields(website: Website, copy: dict[str, object], page_kind: str) -> dict[str, str]:
    """The page's fields from the adaptation's copy, only those the CMS takes."""

    def text(name: str) -> str:
        value = copy.get(name)
        return value.strip() if isinstance(value, str) else ""

    title, body, description = text("title"), text("text"), text("description")
    if not title or not body:
        raise ProblemError(
            422, "content_incomplete", "a page from content needs its title and its text"
        )
    fields = {"title": title, "body": body_html(body)}
    if description:
        if "meta_description" in website.fields:
            fields["meta_description"] = description
        if page_kind == "post" and "excerpt" in website.fields:
            fields["excerpt"] = description
    return fields


async def adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_id: UUID, *, lock: bool = False
) -> ChannelAdaptation:
    """The brand's website adaptation, approved and with its newest QA passed."""
    query = select(ChannelAdaptation).where(ChannelAdaptation.id == adaptation_id)
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None or row.brand_id != brand_id:
        raise not_found("adaptation")
    if row.channel != CHANNEL or row.format not in FORMAT_KINDS:
        raise ProblemError(
            422, "not_a_page", "only a blog post or a landing page becomes a site page"
        )
    if row.status != "approved":
        raise ProblemError(
            409, "adaptation_not_approved", "only approved content becomes a site page"
        )
    if not await creative_qa.passed(session, "channel_adaptation", row.id):
        raise ProblemError(409, "qa_not_passed", "the content's newest QA has not passed")
    return row


async def of_adaptation(
    session: AsyncSession, brand_id: UUID, adaptation_ids: list[UUID]
) -> list[SiteChange]:
    """The site changes drafted from these adaptations, newest first."""
    if not adaptation_ids:
        return []
    rows = await session.scalars(
        select(SiteChange)
        .where(SiteChange.brand_id == brand_id, SiteChange.adaptation_id.in_(adaptation_ids))
        .order_by(SiteChange.created_at.desc(), SiteChange.id)
    )
    return list(rows)


MAX_LISTED: Final = 500


async def of_entries(
    session: AsyncSession,
    brand_id: UUID,
    *,
    calendar_entry_id: UUID | None = None,
    calendar_from: date | None = None,
    calendar_to: date | None = None,
) -> list[tuple[UUID, SiteChange]]:
    """The pages drafted from the content of calendar entries (backlog 6.4.2), with the entry
    each serves, newest first; superseded drafts left out. ``calendar_from`` and
    ``calendar_to`` (both or neither) keep the entries planned between those days of the
    brand's calendar, as the calendar lists them."""
    query = (
        select(ChannelAdaptation.calendar_entry_id, SiteChange)
        .join(ChannelAdaptation, ChannelAdaptation.id == SiteChange.adaptation_id)
        .where(SiteChange.brand_id == brand_id, SiteChange.status != "superseded")
    )
    if calendar_entry_id is not None:
        query = query.where(ChannelAdaptation.calendar_entry_id == calendar_entry_id)
    if (calendar_from is None) != (calendar_to is None):
        raise ProblemError(422, "invalid_period", "give both calendar_from and calendar_to")
    if calendar_from is not None and calendar_to is not None:
        brand = await session.get(Brand, brand_id)
        if brand is None:
            raise not_found("brand")
        low, high = calendar.local_range(calendar.zone(brand), calendar_from, calendar_to)
        query = query.join(
            CalendarEntry, CalendarEntry.id == ChannelAdaptation.calendar_entry_id
        ).where(CalendarEntry.planned_at >= low, CalendarEntry.planned_at < high)
    rows = await session.execute(
        query.order_by(SiteChange.created_at.desc(), SiteChange.id).limit(MAX_LISTED)
    )
    return [(entry_id, change) for entry_id, change in rows]


async def draft(
    session: AsyncSession,
    ctx: OrgContext,
    site: Site,
    adaptation_id: UUID,
    *,
    page_kind: str | None = None,
    slug: str | None = None,
) -> SiteChange:
    """Drafts the adaptation as a new page of the site (see the module docstring)."""
    row = await adaptation(session, site.brand_id, adaptation_id, lock=True)
    if row.data_realm == "demo" and site.data_realm != "demo":
        raise ProblemError(
            422, "realm_mismatch", "content made on demo data goes only to a demo site"
        )
    _, website = await changes.cms(session, site)
    kind = (page_kind or FORMAT_KINDS[row.format]).strip().lower()
    copy = dict(row.copy)
    fields = page_fields(website, copy, kind)
    chosen = (slug or "").strip() or slug_of(fields["title"])
    if not chosen:
        raise ProblemError(
            422, "slug_needed", "the title has no letters a web address can use; give a slug"
        )
    for other in await of_adaptation(session, site.brand_id, [row.id]):
        if other.status in _FREED:
            continue
        replaced = (
            other.status in CHANGE_OPEN
            and other.site_id == site.id
            and other.page_kind == kind
            and other.slug == chosen
        )
        if not replaced:
            raise ProblemError(
                409,
                "already_on_site",
                f"this content already has a page change at {other.path} ({other.status})",
            )
    master = await session.get(MasterContent, row.master_content_id)
    claim_ids = tuple(master.claim_ids)[:MAX_CHANGE_CLAIMS] if master else ()
    return await changes.draft(
        session,
        ctx,
        site,
        changes.ChangeIn(
            fields=fields,
            page_kind=kind,
            slug=chosen,
            claim_ids=claim_ids,
            adaptation_id=row.id,
        ),
    )
