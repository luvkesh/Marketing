"""A scan of the brand's own website for its business profile (backlog 1.4.7).

When a read of the brand's own site finishes (``research.site_read_finished``, the read an
owner asked for during setup or with Refresh), the ``BrandScan`` workflow calls ``scan``:
it parses each page the read stored (``mos.research.brand_facts``, in a child process) and
at most ``MAX_STYLESHEETS`` style sheets that the home page links on the same site (fetched
once, with the same robots.txt rules and limits as any page), and records what it found:

- the business's name, tagline (the home page's first heading) and description;
- its colours (theme colours first, then the colours its styles use most; greys apart);
- its fonts (Google Fonts families and the families its styles name, generic ones left out);
- its logos (a JSON-LD ``logo``, images that say "logo", touch icons and icons);
- its images (share images first, then the images on its pages; app store badges, social
  media icons and small icons are left out, ``mos.research.badges``);
- its products (JSON-LD ``Product`` items and product Open Graph tags, prices as minor
  units in code, never by a model);
- its social profiles.

Every item names the page it came from. A scan is compared with the brand's previous one
(``changes``: what was added or removed, and the texts that changed), so a person sees what
changed on the site since. Nothing found here is brand knowledge: it is shown for a person
to pick what to keep (``keep``). During setup a finished scan also asks the business profiler
for setup answers (``mos.research.business_drafts``). Reading public pages changes nothing
outside, so this is not an Action Gateway action. Every scan is audited.
"""

import colorsys
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.brand import service as brand_service
from mos.catalog.models import Product
from mos.core import page_refs
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError, not_found
from mos.core.money import to_minor
from mos.core.storage import ObjectStore
from mos.outbox import service as outbox
from mos.research import badges, brand_facts, business_drafts
from mos.research import service as svc
from mos.research.brand_facts import BrandFacts, FactsError
from mos.research.fetch import MAX_BYTES, FetchRefusedError, FetchUnavailableError, PageFetcher
from mos.research.models import BrandScan, ResearchCapture, ResearchSiteRead, ResearchSource
from mos.research.site import same_site

CSS_TYPES: Final = {"text/css": "text/css"}
MAX_STYLESHEETS: Final = 3
MAX_COLORS: Final = 8
MAX_NEUTRALS: Final = 2
MAX_FONTS: Final = 4
MAX_LOGOS: Final = 6
MAX_IMAGES: Final = 24
MAX_PRODUCTS: Final = 50
# Theme colours count for this many uses of a colour in the styles.
THEME_WEIGHT: Final = 1000
_LOGO_RANK: Final = {"jsonld": 0, "img": 1, "touch_icon": 2, "icon": 3}
_IMAGE_RANK: Final = {"og_image": 0, "twitter_image": 1, "img": 2}
NO_PAGES: Final = "no_pages"
MEDIA_REQUESTED: Final = "research.brand_scan_media_requested"

ReadFacts = Callable[[bytes, str, str], Awaitable[BrandFacts]]


def _system(org_id: UUID) -> OrgContext:
    return OrgContext(org_id=org_id, actor_type="system", actor_id=None)


async def _read_facts(data: bytes, url: str, mode: str) -> BrandFacts:
    return await brand_facts.read(data, url, mode)


@dataclass
class _Page:
    url: str
    facts: BrandFacts


# --- what a scan found, from parsed pages (pure) --------------------------------------------


def is_neutral(hex_color: str) -> bool:
    """Greys, near white and near black: kept apart from the brand's colours."""
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    _, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    return saturation < 0.15 or lightness > 0.95 or lightness < 0.06


def _colors(pages: list[_Page], sheets: list[BrandFacts]) -> list[dict[str, Any]]:
    uses: Counter[str] = Counter()
    theme: list[str] = []
    for facts in [p.facts for p in pages] + sheets:
        uses.update(facts.colors)
        theme.extend(c for c in facts.theme_colors if c not in theme)
    ranked = sorted(
        set(uses) | set(theme),
        key=lambda c: (-(uses[c] + (THEME_WEIGHT if c in theme else 0)), c),
    )
    brand = [c for c in ranked if not is_neutral(c)][:MAX_COLORS]
    neutral = [c for c in ranked if is_neutral(c)][:MAX_NEUTRALS]
    return [
        {"hex": c, "uses": uses[c], "role": "theme" if c in theme else "brand"} for c in brand
    ] + [{"hex": c, "uses": uses[c], "role": "neutral"} for c in neutral]


def _fonts(pages: list[_Page], sheets: list[BrandFacts]) -> list[dict[str, Any]]:
    uses: Counter[str] = Counter()
    shown: dict[str, str] = {}
    for facts in [p.facts for p in pages] + sheets:
        for name, count in facts.fonts.items():
            uses[name.lower()] += count
            shown.setdefault(name.lower(), name)
    return [
        {"family": shown[k], "uses": n}
        for k, n in sorted(uses.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_FONTS]
    ]


def _first(pages: list[_Page], pick: Callable[[BrandFacts], list[str]]) -> dict[str, Any] | None:
    for page in pages:
        values = pick(page.facts)
        if values:
            return {"text": values[0], "page": page.url}
    return None


def _logos(pages: list[_Page]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for page in pages:
        for logo in page.facts.logos:
            seen.setdefault(logo.url, {"url": logo.url, "kind": logo.kind, "page": page.url})
    ranked = sorted(seen.values(), key=lambda x: _LOGO_RANK.get(str(x["kind"]), 9))
    return ranked[:MAX_LOGOS]


def _images(pages: list[_Page], logos: Iterable[str]) -> list[dict[str, Any]]:
    skip = set(logos)
    seen: dict[str, dict[str, Any]] = {}
    for at, page in enumerate(pages):
        for image in page.facts.images:
            path = urlsplit(image.url).path.lower()
            if image.url in skip or path.endswith((".svg", ".ico", ".gif")):
                continue
            seen.setdefault(
                image.url,
                {
                    "url": image.url,
                    "alt": image.alt,
                    "kind": image.kind,
                    "page": page.url,
                    "_at": at,
                },
            )
    ranked = sorted(seen.values(), key=lambda x: (_IMAGE_RANK.get(x["kind"], 9), x["_at"]))
    return [{k: v for k, v in x.items() if k != "_at"} for x in ranked[:MAX_IMAGES]]


def _price(price: str | None, currency: str | None) -> int | None:
    if price is None or currency is None:
        return None
    try:
        return to_minor(price, currency)
    except ValueError:
        return None


def _products(pages: list[_Page]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for page in pages:
        for p in page.facts.products:
            key = product_key(p.url, p.name)
            seen.setdefault(
                key,
                {
                    "key": key,
                    "name": p.name,
                    "description": p.description,
                    "image": p.image,
                    "sku": p.sku,
                    "url": p.url,
                    "price_minor": _price(p.price, p.currency),
                    "currency": p.currency,
                    "page": page.url,
                },
            )
    return list(seen.values())[:MAX_PRODUCTS]


def product_key(url: str | None, name: str) -> str:
    return url or " ".join(name.lower().split())


def _socials(pages: list[_Page]) -> list[dict[str, Any]]:
    seen: dict[str, str] = {}
    for page in pages:
        for platform, url in page.facts.socials.items():
            seen.setdefault(platform, url)
    return [{"platform": k, "url": v} for k, v in sorted(seen.items())]


def _union(pages: list[_Page], pick: Callable[[BrandFacts], list[str]]) -> list[str]:
    """Each value once, in the order the pages (home page first) give them."""
    seen: dict[str, None] = {}
    for page in pages:
        for value in pick(page.facts):
            seen.setdefault(value, None)
    return list(seen)[:10]


def assemble(pages: list[_Page], sheets: list[BrandFacts]) -> dict[str, Any]:
    """What a scan found, from its parsed pages (the home page first) and style sheets."""
    logos = _logos(pages)
    return {
        "name": _first(pages, lambda f: f.site_names),
        "tagline": _first(pages[:1], lambda f: f.headings) or _first(pages[:1], lambda f: f.titles),
        "description": _first(pages, lambda f: f.descriptions),
        "colors": _colors(pages, sheets),
        "fonts": _fonts(pages, sheets),
        "logos": logos,
        "images": _images(pages, (x["url"] for x in logos)),
        "products": _products(pages),
        "socials": _socials(pages),
        "languages": _union(pages, lambda f: f.languages),
        "kinds": _union(pages, lambda f: f.kinds),
        "countries": _union(pages, lambda f: f.countries),
        "stylesheets_read": len(sheets),
    }


# What identifies an item of each listed kind, to tell what was added or removed.
LISTS: Final = {
    "colors": "hex",
    "fonts": "family",
    "logos": "url",
    "images": "url",
    "products": "key",
    "socials": "url",
}
TEXTS: Final = ("name", "tagline", "description")


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What changed between two scans: per listed kind the items added and removed; per
    text its value before and after. Kinds without a change are left out."""
    changes: dict[str, Any] = {}
    for kind in TEXTS:
        old = (before.get(kind) or {}).get("text")
        new = (after.get(kind) or {}).get("text")
        if old != new:
            changes[kind] = {"before": old, "after": new}
    for kind, key in LISTS.items():
        old_items = {str(x[key]).lower(): x for x in before.get(kind) or []}
        new_items = {str(x[key]).lower(): x for x in after.get(kind) or []}
        added = [x for k, x in new_items.items() if k not in old_items]
        removed = [x for k, x in old_items.items() if k not in new_items]
        changed: list[dict[str, Any]] = []
        if kind == "products":
            for k, x in new_items.items():
                old = old_items.get(k)
                if old is not None and (old.get("price_minor"), old.get("currency")) != (
                    x.get("price_minor"),
                    x.get("currency"),
                ):
                    changed.append({"before": old, "after": x})
        if added or removed or changed:
            entry: dict[str, Any] = {"added": added, "removed": removed}
            if kind == "products":
                entry["changed"] = changed
            changes[kind] = entry
    return changes


def found_of(scan: BrandScan) -> dict[str, Any]:
    """What a scan found, with each logo and photo at the address a browser loads. Scans
    made before 2026-12-22 read a picture written with escaped slashes
    (``\\/\\/cdn.example.com/a.png``) as a path of the site itself, an address that answers
    with a web page; setup then showed "Can't show this one". Such a stored address is read
    again here (``page_refs.reread``), so those scans show and keep their pictures without
    a new scan. Those scans also offered app store badges and social media icons as photos
    and logos: the ones their name or alt text gives away are left out (``badges``; how large
    the page showed a picture was not stored, so small icons stay until the next scan). A
    photo stored with its ``kind`` was sorted when it was read. Everything else comes back as
    stored."""
    found = dict(scan.found or {})
    for kind in ("logos", "images"):
        seen: dict[str, dict[str, Any]] = {}
        for item in found.get(kind) or []:
            url = page_refs.reread(str(item["url"]))
            on_page = item.get("kind") == "img" if kind == "logos" else "kind" not in item
            if on_page and badges.names_a_badge(url, item.get("alt")):
                continue
            seen.setdefault(url, {**item, "url": url})
        found[kind] = list(seen.values())
    return found


# --- the scan -------------------------------------------------------------------------------


async def _pages(
    session: AsyncSession, site_read_id: UUID
) -> list[tuple[str, str]]:  # (url, stored html key)
    rows = await session.execute(
        select(ResearchSource.url, ResearchSource.snapshot_storage_key, ResearchCapture.url)
        .join(
            ResearchSource,
            (ResearchSource.organization_id == ResearchCapture.organization_id)
            & (ResearchSource.id == ResearchCapture.source_id),
        )
        .where(ResearchCapture.site_read_id == site_read_id, ResearchCapture.status == "captured")
        .order_by(ResearchCapture.created_at, ResearchCapture.id)
    )
    return [
        (source_url or capture_url, key)
        for source_url, key, capture_url in rows
        if key and key.endswith(".html")
    ]


async def _stylesheets(
    fetcher: PageFetcher | None, home: _Page | None, domain: str, read_facts: ReadFacts
) -> list[BrandFacts]:
    """The home page's style sheets on the site itself, each fetched once."""
    if fetcher is None or home is None:
        return []
    sheets: list[BrandFacts] = []
    wanted = [
        u for u in home.facts.stylesheets if same_site((urlsplit(u).hostname or "").lower(), domain)
    ]
    for url in wanted[:MAX_STYLESHEETS]:
        try:
            page = await fetcher.fetch(url, types=CSS_TYPES)
            sheets.append(await read_facts(page.body, page.url, "css"))
        except (FetchRefusedError, FetchUnavailableError, FactsError):
            continue
    return sheets


async def scan(
    maker: async_sessionmaker[AsyncSession],
    store: ObjectStore,
    fetcher: PageFetcher | None,
    org_id: UUID,
    site_read_id: UUID,
    *,
    read_facts: ReadFacts = _read_facts,
    beat: Callable[[], None] | None = None,
) -> BrandScan | None:
    """Scans a finished read of the brand's site. Run again for the same read, it returns
    the scan it made. None when the read is not finished."""
    ctx = _system(org_id)
    async with tenant_session(ctx, maker) as session:
        read = await session.get(ResearchSiteRead, site_read_id)
        if read is None:
            raise not_found("site read")
        if read.status != "read":
            return None
        done = await session.scalar(select(BrandScan).where(BrandScan.site_read_id == read.id))
        if done is not None:
            return done
        brand_id, domain = read.brand_id, read.domain
        stored = await _pages(session, site_read_id)
    pages: list[_Page] = []
    for url, key in stored:
        if beat is not None:
            beat()
        try:
            body = await store.read(key, MAX_BYTES)
            pages.append(_Page(url, await read_facts(body, url, "html")))
        except FactsError:
            continue
    sheets = await _stylesheets(fetcher, pages[0] if pages else None, domain, read_facts)
    found = assemble(pages, sheets) if pages else {}
    async with tenant_session(ctx, maker) as session:
        done = await session.scalar(select(BrandScan).where(BrandScan.site_read_id == site_read_id))
        if done is not None:
            return done
        previous = await session.scalar(
            select(BrandScan)
            .where(BrandScan.brand_id == brand_id, BrandScan.status == "scanned")
            .order_by(BrandScan.created_at.desc(), BrandScan.id.desc())
            .limit(1)
        )
        row = BrandScan(
            organization_id=org_id,
            brand_id=brand_id,
            site_read_id=site_read_id,
            domain=domain,
            status="scanned" if pages else "failed",
            reason=None if pages else NO_PAGES,
            pages_scanned=len(pages),
            found=found,
            previous_scan_id=previous.id if previous is not None and pages else None,
            changes=compare(found_of(previous), found) if previous is not None and pages else None,
            applied={},
            data_realm=await svc.org_realm(session, ctx),
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:  # scanned at the same moment by a retry
            again = await session.scalar(
                select(BrandScan).where(BrandScan.site_read_id == site_read_id)
            )
            if again is None:
                raise
            return again
        await audit.record(
            session,
            ctx,
            "research.brand_scan_finished",
            "brand_scan",
            row.id,
            {
                "brand_id": str(brand_id),
                "site_read_id": str(site_read_id),
                "status": row.status,
                "pages": len(pages),
                "found": {k: len(found.get(k) or []) for k in LISTS},
                "changed": sorted(row.changes or {}),
            },
        )
        # During setup, the AI team writes the setup answers from the same pages.
        await business_drafts.after_scan(session, ctx, row)
        return row


# --- reading scans ---------------------------------------------------------------------------


async def latest(session: AsyncSession, brand_id: UUID) -> BrandScan | None:
    return await session.scalar(
        select(BrandScan)
        .where(BrandScan.brand_id == brand_id)
        .order_by(BrandScan.created_at.desc(), BrandScan.id.desc())
        .limit(1)
    )


async def get(session: AsyncSession, brand_id: UUID, scan_id: UUID) -> BrandScan:
    row = await session.get(BrandScan, scan_id)
    if row is None or row.brand_id != brand_id:
        raise not_found("brand scan")
    return row


async def history(session: AsyncSession, brand_id: UUID, limit: int) -> list[BrandScan]:
    rows = await session.scalars(
        select(BrandScan)
        .where(BrandScan.brand_id == brand_id)
        .order_by(BrandScan.created_at.desc(), BrandScan.id.desc())
        .limit(limit)
    )
    return list(rows)


# --- keeping what a scan found (backlog 1.4.7 part 2) ---------------------------------------


@dataclass(frozen=True)
class Picks:
    """What a person keeps from a scan, by the keys the scan shows: colours by hex, fonts
    by family, logos by address, products by key."""

    colors: list[str]
    fonts: list[str]
    logos: list[str]
    products: list[str]
    # Photos to copy into the media library, by address (logos kept are copied too).
    images: list[str] = field(default_factory=list)
    # The person says the pictures are the business's own: they get an "owned" licence.
    pictures_owned: bool = False


@dataclass(frozen=True)
class Kept:
    scan: BrandScan
    sections: list[str]
    products_added: int
    products_updated: int
    pictures: int = 0


def _picked(found: dict[str, Any], kind: str, wanted: list[str]) -> list[dict[str, Any]]:
    key = LISTS[kind]
    items = {str(x[key]).lower(): x for x in found.get(kind) or []}
    missing = [w for w in wanted if w.lower() not in items]
    if missing:
        raise ProblemError(
            422, "not_in_scan", f"the scan did not find these {kind}", {"missing": missing[:10]}
        )
    seen: dict[str, dict[str, Any]] = {}
    for w in wanted:
        seen.setdefault(w.lower(), items[w.lower()])
    return list(seen.values())


def _from(scan: BrandScan) -> str:
    return f"From {scan.domain} (website scan of {scan.created_at:%d %b %Y})"


def colors_text(scan: BrandScan, colors: list[dict[str, Any]]) -> str:
    named = {"theme": " (the site's theme colour)", "neutral": " (neutral)"}
    rows = [f"- {c['hex']}{named.get(str(c['role']), '')}" for c in colors]
    return f"{_from(scan)}:\n" + "\n".join(rows)


def fonts_text(scan: BrandScan, fonts: list[dict[str, Any]]) -> str:
    return f"{_from(scan)}:\n" + "\n".join(f"- {f['family']}" for f in fonts)


def logos_text(scan: BrandScan, logos: list[dict[str, Any]]) -> str:
    return f"{_from(scan)}:\n" + "\n".join(f"- {x['url']}" for x in logos)


_SKU = re.compile(r"[^a-z0-9]+")


def sku_of(product: dict[str, Any]) -> str:
    """The product's own SKU when the site gives one, else one made from its address (the
    last part of its path) or its name: "https://x.com/trips/goa-5-days/" → "web-goa-5-days"."""
    if product.get("sku"):
        return str(product["sku"])[:100]
    path = urlsplit(str(product.get("url") or "")).path.rstrip("/").rsplit("/", 1)[-1]
    base = _SKU.sub("-", (path or str(product["name"])).lower()).strip("-")
    return f"web-{base or 'product'}"[:100]


# A picture refused for these may be ticked again: robots.txt no longer stops a picture a
# person ticked (ADR-040), and a site that was down may be back. Every other outcome stands.
ASK_AGAIN: Final = frozenset({"robots_txt", "unavailable"})


def _may_ask_again(line: dict[str, Any]) -> bool:
    return line.get("status") == "refused" and line.get("reason") in ASK_AGAIN


async def keep(
    session: AsyncSession,
    ctx: OrgContext,
    brand_id: UUID,
    scan_id: UUID,
    picks: Picks,
    default_currency: str,
) -> Kept:
    """Keeps what a person picked from a scan: colours, fonts and logos become the brand's
    confirmed guideline sections (``color_palettes``, ``typography``, ``logos``; each
    replaces the confirmed one, as any confirmation does), and products are added to the
    catalog or, when one with the same SKU is there, updated (name, description, price).
    Only a person keeps; every write is audited."""
    if ctx.actor_type != "user":
        raise ProblemError(403, "person_required", "a person keeps what a scan found")
    if picks.products and "catalog.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "keeping products needs catalog.write")
    row = await session.get(BrandScan, scan_id, with_for_update=True)
    if row is None or row.brand_id != brand_id:
        raise not_found("brand scan")
    if row.status != "scanned":
        raise ProblemError(409, "scan_failed", "this scan found nothing to keep")
    found = found_of(row)
    colors = _picked(found, "colors", picks.colors)
    fonts = _picked(found, "fonts", picks.fonts)
    logos = _picked(found, "logos", picks.logos)
    products = _picked(found, "products", picks.products)
    images = _picked(found, "images", picks.images)
    if (images or logos) and "creative.write" not in ctx.permissions:
        raise ProblemError(403, "forbidden", "copying pictures needs creative.write")
    if not (colors or fonts or logos or products or images):
        raise ProblemError(422, "nothing_picked", "pick at least one thing to keep")
    sections: list[str] = []
    for section, items, text in (
        ("color_palettes", colors, colors_text),
        ("typography", fonts, fonts_text),
        ("logos", logos, logos_text),
    ):
        if items:
            await brand_service.confirm_section(
                session, ctx, brand_id, section, {"text": text(row, items)}
            )
            sections.append(section)
    added = updated = 0
    if products:
        existing = {
            p.sku: p
            for p in await session.scalars(select(Product).where(Product.brand_id == brand_id))
        }
        for p in products:
            sku = sku_of(p)
            price = p.get("price_minor")
            currency = str(p.get("currency") or default_currency)
            fields: dict[str, Any] = {
                "name": str(p["name"])[:300],
                "description": p.get("description"),
            }
            if price is not None:
                fields |= {"price_minor": int(price), "currency": currency}
            product = existing.get(sku)
            if product is None:
                product = Product(
                    organization_id=ctx.org_id,
                    brand_id=brand_id,
                    sku=sku,
                    **({"currency": currency} | fields),
                )
                session.add(product)
                await session.flush()
                existing[sku] = product
                added += 1
                action = "product.created"
            else:
                for name, value in fields.items():
                    setattr(product, name, value)
                await session.flush()
                updated += 1
                action = "product.updated"
            await audit.record(
                session,
                ctx,
                action,
                "product",
                product.id,
                {"brand_id": str(brand_id), "from_brand_scan": str(row.id), "sku": sku},
            )
    kept = dict(row.applied)
    for kind, items in (
        ("colors", colors),
        ("fonts", fonts),
        ("logos", logos),
        ("products", products),
    ):
        if items:
            key = LISTS[kind]
            previous = [str(v) for v in kept.get(kind) or []]
            kept[kind] = previous + [str(x[key]) for x in items if str(x[key]) not in previous]
    asked = {str(m.get("url")) for m in kept.get("media") or [] if not _may_ask_again(m)}
    media = [
        {"url": x["url"], "kind": kind, "alt": x.get("alt"), "owned": picks.pictures_owned}
        for kind, items in (("logo", logos), ("image", images))
        for x in items
        if str(x["url"]) not in asked
    ]
    for m in media:
        m["status"] = "requested"
    if media:
        again = {str(m["url"]) for m in media}
        # A picture asked for again replaces its earlier, refused line.
        kept["media"] = [
            *(m for m in kept.get("media") or [] if str(m.get("url")) not in again),
            *media,
        ]
    row.applied = kept
    row.applied_by = ctx.user_id or ctx.actor_id
    row.applied_at = datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "research.brand_scan_kept",
        "brand_scan",
        row.id,
        {
            "brand_id": str(brand_id),
            "sections": sections,
            "products_added": added,
            "products_updated": updated,
            "pictures": len(media),
        },
    )
    if media:
        # Copied into the media library by the BrandScanMedia workflow (mos.creative.site_media).
        await outbox.emit(
            session,
            ctx,
            MEDIA_REQUESTED,
            "brand_scan",
            row.id,
            {"pictures": len(media)},
            brand_id=brand_id,
        )
    return Kept(row, sections, added, updated, len(media))
