"""What a brand scan reads from one stored page or style sheet of the brand's own site
(backlog 1.4.7), in a resource-limited child process.

Pages come from the open web, so as with ``mos.website.page_facts`` the parser never runs
inside the worker: the parent starts ``python -I -m mos.research.brand_facts <mode> <url>``
with an empty environment, sends the stored bytes on stdin and reads JSON from stdout. The
child caps its own memory, CPU time, file writes and process creation before it reads a
byte. Nothing is fetched here and no script on the page runs.

From an HTML page (mode ``html``) it reads: the site's name (``og:site_name``,
``application-name``, a JSON-LD Organization's ``name``), the title, the descriptions, the
``<h1>`` headings, theme colours (``theme-color``, ``msapplication-TileColor``), the colours
and font families written in ``<style>`` elements and ``style`` attributes, the style sheets
the page links, Google Fonts families named in link addresses, logo candidates (a JSON-LD
``logo``, an ``<img>`` whose address, alt text, class or id says "logo", touch icons and
icons), images (``og:image``, ``twitter:image`` and ``<img>`` elements, without app store
badges, social media icons and small icons: ``mos.research.badges``), products from JSON-LD
``Product`` items (also inside ``@graph`` and ``ItemList``) and from product Open Graph
tags, links to the brand's social profiles, WhatsApp and app store pages, the languages the
page declares (``<html lang>``, ``hreflang``), the schema.org types of the business (JSON-LD
``@type``, minus types that only describe the page) and the countries its JSON-LD address or
``areaServed`` names as two-letter codes. From a style sheet (mode ``css``) it reads the
colours and font families only. An address written in the page is read the way a browser
reads it (``mos.core.page_refs``), so a picture written with escaped slashes or backslashes
gets the address a visitor's browser loads.

Sources: schema.org Product, Offer and Organization (read 2026-12-19,
https://schema.org/Product, https://schema.org/Offer, https://schema.org/Organization,
https://schema.org/addressCountry, https://schema.org/areaServed); HTML ``lang`` and
``hreflang`` (https://html.spec.whatwg.org/multipage/dom.html#the-lang-and-xml:lang-attributes,
https://developers.google.com/search/docs/specialty/international/localized-versions);
Open Graph protocol (https://ogp.me/); Google Fonts CSS API addresses
(https://developers.google.com/fonts/docs/css2, ``family=Name:wght@...``).
"""

import asyncio
import contextlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit

from mos.core import page_refs
from mos.research import badges

MAX_TEXT = 500
MAX_URL = 2000
MAX_EACH = 10
MAX_IMAGES = 60
MAX_PRODUCTS = 60
MAX_COLORS = 40
MAX_FONTS = 20
MAX_JSONLD = 512 * 1024
MEMORY_LIMIT = 1024 * 1024 * 1024
CPU_SECONDS = 30
WALL_SECONDS = 60

SOCIAL_HOSTS = {
    "instagram.com": "instagram",
    "facebook.com": "facebook",
    "linkedin.com": "linkedin",
    "youtube.com": "youtube",
    "x.com": "x",
    "twitter.com": "x",
    "tiktok.com": "tiktok",
    "pinterest.com": "pinterest",
    "threads.net": "threads",
    "wa.me": "whatsapp",
    "api.whatsapp.com": "whatsapp",
    "apps.apple.com": "app_store",
    "play.google.com": "google_play",
}
# JSON-LD types that say how a page is built, not what kind of business runs the site.
STRUCTURAL_TYPES = frozenset(
    {
        "website", "webpage", "webpageelement", "breadcrumblist", "listitem", "itemlist",
        "imageobject", "searchaction", "entrypoint", "offer", "aggregateoffer", "product",
        "aggregaterating", "rating", "review", "person", "postaladdress", "contactpoint",
        "thing", "sitenavigationelement", "collectionpage", "faqpage", "question", "answer",
        "article", "blogposting", "newsarticle", "videoobject", "propertyvalue", "brand",
        "geocoordinates", "openinghoursspecification", "readaction", "potentialaction",
        "quantitativevalue", "monetaryamount", "pricespecification", "howto", "event",
    }
)  # fmt: skip
_LANGUAGE = re.compile(r"^([a-zA-Z]{2,3})(?:[-_][a-zA-Z0-9]{1,8})*$")
_COUNTRY = re.compile(r"^[A-Za-z]{2}$")
_TYPE = re.compile(r"^[A-Za-z]{2,60}$")
# Not the brand's own fonts.
GENERIC_FONTS = frozenset(
    {
        "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif",
        "ui-sans-serif", "ui-monospace", "ui-rounded", "emoji", "math", "fangsong", "inherit",
        "initial", "unset", "revert", "-apple-system", "blinkmacsystemfont", "segoe ui",
        "roboto", "helvetica neue", "helvetica", "arial", "noto sans", "liberation sans",
        "apple color emoji", "segoe ui emoji", "segoe ui symbol", "noto color emoji",
        "times new roman", "times", "courier new", "courier", "var", "icons", "fontawesome",
        "font awesome 5 free", "font awesome 6 free", "font awesome 5 brands",
        "font awesome 6 brands", "material icons", "material symbols outlined", "dashicons",
    }
)  # fmt: skip
_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
_RGB = re.compile(
    r"rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})\s*(?:[,/]\s*([\d.]+%?))?\s*\)"
)
_FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;}{]+)", re.IGNORECASE)
_FONT_FACE = re.compile(r"@font-face\s*{[^}]*?font-family\s*:\s*([^;}]+)", re.IGNORECASE)
_PRICE = re.compile(r"^\s*\d{1,12}(?:\.\d{1,4})?\s*$")


@dataclass(frozen=True)
class Product:
    name: str
    description: str | None
    image: str | None
    sku: str | None
    url: str | None
    # As written on the page ("1299.00"); money is made from it by the parent, in code.
    price: str | None
    currency: str | None


@dataclass(frozen=True)
class Image:
    url: str
    alt: str | None
    kind: str  # og_image, twitter_image, img


@dataclass(frozen=True)
class Logo:
    url: str
    kind: str  # jsonld, img, touch_icon, icon


@dataclass(frozen=True)
class BrandFacts:
    site_names: list[str] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    theme_colors: list[str] = field(default_factory=list)
    # "#rrggbb" → how often the page's styles use it.
    colors: dict[str, int] = field(default_factory=dict)
    fonts: dict[str, int] = field(default_factory=dict)
    stylesheets: list[str] = field(default_factory=list)
    logos: list[Logo] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    products: list[Product] = field(default_factory=list)
    socials: dict[str, str] = field(default_factory=dict)
    # Primary language subtags the page declares (``<html lang>``, ``hreflang``), e.g. "en".
    languages: list[str] = field(default_factory=list)
    # schema.org types of the business behind the site (JSON-LD ``@type``), e.g. "TravelAgency".
    kinds: list[str] = field(default_factory=list)
    # ISO 3166-1 alpha-2 codes from JSON-LD ``addressCountry`` and ``areaServed``, upper case.
    countries: list[str] = field(default_factory=list)


class FactsError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- parent side -------------------------------------------------------------------------


async def read(
    data: bytes, url: str, mode: str = "html", timeout_seconds: float = WALL_SECONDS
) -> BrandFacts:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-m",
        "mos.research.brand_facts",
        mode,
        url,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(data), timeout_seconds)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise FactsError("facts_timeout") from exc
    if proc.returncode != 0:
        raise FactsError("facts_crashed")
    try:
        result = json.loads(out)
    except json.JSONDecodeError as exc:
        raise FactsError("facts_crashed") from exc
    if not result.get("ok"):
        raise FactsError(str(result.get("error", "parse_error"))[:80])
    return _from_json(result["facts"])


def _texts(value: Any, limit: int = MAX_EACH, size: int = MAX_TEXT) -> list[str]:
    return [str(v)[:size] for v in (value or [])][:limit]


def _opt(value: Any, size: int = MAX_TEXT) -> str | None:
    return None if value is None else str(value)[:size]


def _from_json(raw: dict[str, Any]) -> BrandFacts:
    """Reads the child's answer as untrusted: every value is cut to size and retyped."""
    colors = {
        str(k)[:7]: int(v) for k, v in dict(raw.get("colors") or {}).items() if _is_hex(str(k))
    }
    fonts = {str(k)[:100]: int(v) for k, v in dict(raw.get("fonts") or {}).items()}
    return BrandFacts(
        site_names=_texts(raw.get("site_names")),
        titles=_texts(raw.get("titles")),
        descriptions=_texts(raw.get("descriptions")),
        headings=_texts(raw.get("headings")),
        theme_colors=[c for c in _texts(raw.get("theme_colors"), size=7) if _is_hex(c)],
        colors=dict(list(colors.items())[:MAX_COLORS]),
        fonts=dict(list(fonts.items())[:MAX_FONTS]),
        stylesheets=_texts(raw.get("stylesheets"), size=MAX_URL),
        logos=[
            Logo(url=str(x["url"])[:MAX_URL], kind=str(x["kind"])[:20])
            for x in (raw.get("logos") or [])[:MAX_EACH]
        ],
        images=[
            Image(url=str(x["url"])[:MAX_URL], alt=_opt(x.get("alt")), kind=str(x["kind"])[:20])
            for x in (raw.get("images") or [])[:MAX_IMAGES]
        ],
        products=[
            Product(
                name=str(x["name"])[:300],
                description=_opt(x.get("description"), 2000),
                image=_opt(x.get("image"), MAX_URL),
                sku=_opt(x.get("sku"), 100),
                url=_opt(x.get("url"), MAX_URL),
                price=_opt(x.get("price"), 20),
                currency=_opt(x.get("currency"), 3),
            )
            for x in (raw.get("products") or [])[:MAX_PRODUCTS]
        ],
        socials={
            str(k)[:20]: str(v)[:MAX_URL]
            for k, v in dict(raw.get("socials") or {}).items()
            if str(k) in SOCIAL_HOSTS.values()
        },
        languages=[x.lower() for x in _texts(raw.get("languages"), size=3) if x.isalpha()],
        kinds=[x for x in _texts(raw.get("kinds"), size=60) if _TYPE.match(x)],
        countries=[x.upper() for x in _texts(raw.get("countries"), size=2) if _COUNTRY.match(x)],
    )


def _is_hex(value: str) -> bool:
    return re.fullmatch(r"#[0-9a-f]{6}", value) is not None


# --- shared helpers (child side, pure) -----------------------------------------------------


def normal_color(value: str) -> str | None:
    """ "#ABC" / "#aabbcc" / "rgb(170, 187, 204)" → "#aabbcc"; None for anything else or
    for a colour that is mostly transparent."""
    text = value.strip().lower()
    hexed = _HEX.fullmatch(text)
    if hexed:
        digits = hexed.group(1)
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        return f"#{digits}"
    rgb = _RGB.fullmatch(text)
    if rgb:
        return _rgb(rgb)
    return None


def _rgb(match: re.Match[str]) -> str | None:
    parts = [int(match.group(i)) for i in (1, 2, 3)]
    if any(p > 255 for p in parts):
        return None
    alpha = match.group(4)
    if alpha is not None:
        try:
            level = float(alpha[:-1]) / 100 if alpha.endswith("%") else float(alpha)
        except ValueError:
            return None
        if level < 0.5:
            return None
    return "#" + "".join(f"{p:02x}" for p in parts)


def css_colors(css: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for m in _HEX.finditer(css):
        color = normal_color(m.group(0))
        if color:
            found[color] += 1
    for m in _RGB.finditer(css):
        color = _rgb(m)
        if color:
            found[color] += 1
    return found


def _family(value: str) -> str | None:
    """The first named family of a font-family value, unless it is a generic one."""
    for part in value.split(","):
        name = part.strip().strip("'\"").strip()
        if not name or name.startswith(("var(", "!")) or "!" in name:
            continue
        if name.lower() in GENERIC_FONTS:
            continue
        if len(name) > 100 or not re.fullmatch(r"[\w .-]+", name):
            continue
        return name
    return None


def css_fonts(css: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for m in _FONT_FAMILY.finditer(css):
        name = _family(m.group(1))
        if name:
            found[name] += 1
    for m in _FONT_FACE.finditer(css):
        name = _family(m.group(1))
        if name:
            found[name] += 1
    return found


def google_font_families(url: str) -> list[str]:
    """Families named by a Google Fonts address (``/css?family=A|B:400`` or
    ``/css2?family=A:wght@400&family=B``)."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() != "fonts.googleapis.com":
        return []
    names: list[str] = []
    for value in parse_qs(parts.query).get("family", []):
        for one in value.split("|"):
            name = one.split(":")[0].replace("+", " ").strip()
            if name and re.fullmatch(r"[\w .-]{1,100}", name):
                names.append(name)
    return names


def social_of(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    platform = SOCIAL_HOSTS.get(host)
    path = parts.path.strip("/")
    # A profile, not the platform's home page or a share link.
    if platform is None or not path or path.startswith(("sharer", "share", "intent", "dialog")):
        return None
    return platform


# --- child side --------------------------------------------------------------------------


def _limit_resources() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def _words(text: str, size: int = MAX_TEXT) -> str:
    return " ".join(text.split())[:size]


class _Facts(HTMLParser):
    def __init__(self, url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = url
        self.base_set = False
        self.svg_depth = 0
        self.capture: str | None = None  # title, h1, style, jsonld
        self.buffer: list[str] = []
        self.site_names: list[str] = []
        self.titles: list[str] = []
        self.descriptions: list[str] = []
        self.headings: list[str] = []
        self.theme_colors: list[str] = []
        self.colors: Counter[str] = Counter()
        self.fonts: Counter[str] = Counter()
        self.stylesheets: list[str] = []
        self.logos: dict[str, str] = {}
        self.images: dict[str, tuple[str | None, str]] = {}
        self.products: dict[str, dict[str, Any]] = {}
        self.socials: dict[str, str] = {}
        self.og: dict[str, str] = {}
        self.link = ""  # the address of the link being read
        self.languages: list[str] = []
        self.kinds: list[str] = []
        self.countries: list[str] = []

    def _language(self, value: str) -> None:
        match = _LANGUAGE.match(value.strip())
        code = match.group(1).lower() if match else None
        if code and code not in self.languages and len(self.languages) < MAX_EACH:
            self.languages.append(code)

    def _country(self, value: Any) -> None:
        if isinstance(value, dict):
            value = value.get("addressCountry") or value.get("identifier") or value.get("name")
        if isinstance(value, str) and _COUNTRY.match(value.strip()):
            code = value.strip().upper()
            if code not in self.countries and len(self.countries) < MAX_EACH:
                self.countries.append(code)

    def _resolve(self, href: str) -> str | None:
        href = page_refs.tidy(href)
        if not href or href.lower().startswith("data:"):
            return None
        try:
            resolved, _ = urldefrag(urljoin(self.base, href))
            scheme = urlsplit(resolved).scheme.lower()
        except ValueError:
            return None
        return resolved if scheme in ("http", "https") and len(resolved) <= MAX_URL else None

    def _logo(self, href: str, kind: str) -> None:
        url = self._resolve(href)
        if url and url not in self.logos and len(self.logos) < MAX_EACH:
            self.logos[url] = kind

    def _image(self, href: str, alt: str | None, kind: str) -> None:
        url = self._resolve(href)
        if url and url not in self.images and len(self.images) < MAX_IMAGES:
            self.images[url] = (_words(alt) if alt else None, kind)

    def _add(self, items: list[str], text: str) -> None:
        text = _words(text)
        if text and text not in items and len(items) < MAX_EACH:
            items.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if values.get("style"):
            self.colors.update(css_colors(values["style"]))
            self.fonts.update(css_fonts(values["style"]))
        if tag == "html" and values.get("lang"):
            self._language(values["lang"])
        if tag == "svg":
            self.svg_depth += 1
        elif self.svg_depth:
            return
        elif tag in ("title", "h1", "style"):
            self.capture, self.buffer = tag, []
        elif tag == "script" and values.get("type", "").strip().lower() == "application/ld+json":
            self.capture, self.buffer = "jsonld", []
        elif tag == "base" and not self.base_set and values.get("href"):
            found = self._resolve(values["href"])
            if found is not None:
                self.base, self.base_set = found, True
        elif tag == "meta":
            self._meta(values)
        elif tag == "link":
            self._link(values)
        elif tag == "img":
            self._img(values)
        elif tag == "a":
            url = self._resolve(values.get("href", ""))
            self.link = url or ""
            platform = social_of(url) if url else None
            if url and platform and platform not in self.socials:
                self.socials[platform] = url

    def _meta(self, values: dict[str, str]) -> None:
        key = (values.get("name") or values.get("property") or "").strip().lower()
        content = values.get("content", "")
        if not key or not content.strip():
            return
        if key in ("description", "og:description"):
            self._add(self.descriptions, content)
        elif key in ("og:site_name", "application-name"):
            self._add(self.site_names, content)
        elif key in ("theme-color", "msapplication-tilecolor"):
            color = normal_color(content)
            if color and color not in self.theme_colors:
                self.theme_colors.append(color)
        elif key in ("og:image", "og:image:url", "og:image:secure_url"):
            self._image(content, None, "og_image")
        elif key in ("twitter:image", "twitter:image:src"):
            self._image(content, None, "twitter_image")
        elif key in ("og:type", "og:title", "og:url", "product:price:amount"):
            self.og.setdefault(key, _words(content))
        elif key in ("product:price:currency", "og:price:currency"):
            self.og.setdefault("product:price:currency", _words(content))

    def _link(self, values: dict[str, str]) -> None:
        rels = values.get("rel", "").lower().split()
        href = values.get("href", "")
        if not href:
            return
        if "alternate" in rels and values.get("hreflang"):
            self._language(values["hreflang"])
        if "stylesheet" in rels:
            url = self._resolve(href)
            if url:
                for name in google_font_families(url):
                    self.fonts[name] += 3
                if url not in self.stylesheets and len(self.stylesheets) < MAX_EACH:
                    self.stylesheets.append(url)
        elif "apple-touch-icon" in rels or "apple-touch-icon-precomposed" in rels:
            self._logo(href, "touch_icon")
        elif "icon" in rels or "mask-icon" in rels:
            self._logo(href, "icon")

    def _img(self, values: dict[str, str]) -> None:
        src = values.get("src") or values.get("data-src") or ""
        if not src:
            return
        if values.get("width", "").strip() in ("0", "1") or values.get("height", "").strip() in (
            "0",
            "1",
        ):
            return  # a tracking pixel
        alt = values.get("alt")
        width, height = values.get("width", ""), values.get("height", "")
        url = self._resolve(src) or ""
        if badges.names_a_badge(url, alt) or badges.is_store_badge(self.link, url, width):
            return  # neither the business's logo nor a photo
        said = " ".join(
            (
                src.lower(),
                (alt or "").lower(),
                values.get("class", "").lower(),
                values.get("id", ""),
            )
        )
        if "logo" in said:
            self._logo(src, "img")
        elif not badges.is_icon_size(width, height):
            self._image(src, alt, "img")

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg" and self.svg_depth:
            self.svg_depth -= 1
            return
        if tag == "a":
            self.link = ""
        expected = "jsonld" if tag == "script" else tag
        if self.capture != expected:
            return
        text = "".join(self.buffer)
        self.capture, self.buffer = None, []
        if tag == "title":
            self._add(self.titles, text)
        elif tag == "h1":
            self._add(self.headings, text)
        elif tag == "style":
            self.colors.update(css_colors(text))
            self.fonts.update(css_fonts(text))
        elif expected == "jsonld" and len(text) <= MAX_JSONLD:
            with contextlib.suppress(ValueError, RecursionError):
                self._jsonld(json.loads(text), 0)

    def handle_data(self, data: str) -> None:
        if self.capture is not None and sum(len(b) for b in self.buffer) < MAX_JSONLD:
            self.buffer.append(data)

    # JSON-LD: Organization (name, logo), Product (with offers), @graph, ItemList.
    def _jsonld(self, node: Any, depth: int) -> None:
        if depth > 6:
            return
        if isinstance(node, list):
            for item in node[:200]:
                self._jsonld(item, depth + 1)
            return
        if not isinstance(node, dict):
            return
        kinds = node.get("@type")
        types = {str(k).lower() for k in (kinds if isinstance(kinds, list) else [kinds])}
        if "@graph" in node:
            self._jsonld(node["@graph"], depth + 1)
        for kind in kinds if isinstance(kinds, list) else [kinds]:
            if (
                isinstance(kind, str)
                and _TYPE.match(kind)
                and kind.lower() not in STRUCTURAL_TYPES
                and kind not in self.kinds
                and len(self.kinds) < MAX_EACH
            ):
                self.kinds.append(kind)
        if not types & STRUCTURAL_TYPES or types & {"organization", "localbusiness"}:
            address = node.get("address")
            for place in address if isinstance(address, list) else [address]:
                self._country(place)
            served = node.get("areaServed")
            for place in served if isinstance(served, list) else [served]:
                self._country(place)
        if types & {"organization", "corporation", "localbusiness", "travelagency", "store"}:
            if isinstance(node.get("name"), str):
                self._add(self.site_names, node["name"])
            logo = node.get("logo")
            if isinstance(logo, dict):
                logo = logo.get("url") or logo.get("contentUrl")
            if isinstance(logo, str):
                self._logo(logo, "jsonld")
            for same in node.get("sameAs") or []:
                url = self._resolve(same) if isinstance(same, str) else None
                platform = social_of(url) if url else None
                if url and platform and platform not in self.socials:
                    self.socials[platform] = url
        if "product" in types:
            self._product(node)
        if "itemlist" in types:
            for element in node.get("itemListElement") or []:
                if isinstance(element, dict):
                    self._jsonld(element.get("item", element), depth + 1)

    def _product(self, node: dict[str, Any]) -> None:
        name = node.get("name")
        if not isinstance(name, str) or not name.strip() or len(self.products) >= MAX_PRODUCTS:
            return
        image = node.get("image")
        if isinstance(image, list):
            image = image[0] if image else None
        if isinstance(image, dict):
            image = image.get("url") or image.get("contentUrl")
        offers = node.get("offers")
        if isinstance(offers, list):
            offers = offers[0] if offers else None
        price = currency = None
        if isinstance(offers, dict):
            raw = offers.get("price", offers.get("lowPrice"))
            if isinstance(raw, int | float | str) and _PRICE.match(str(raw)):
                price = str(raw).strip()
            if isinstance(offers.get("priceCurrency"), str):
                currency = offers["priceCurrency"].strip().upper()[:3]
        url = self._resolve(node["url"]) if isinstance(node.get("url"), str) else None
        description = node.get("description")
        sku = node.get("sku")
        key = url or _words(name, 300).lower()
        if key in self.products:
            return
        self.products[key] = {
            "name": _words(name, 300),
            "description": _words(description, 2000) if isinstance(description, str) else None,
            "image": self._resolve(image) if isinstance(image, str) else None,
            "sku": _words(str(sku), 100) if isinstance(sku, str | int) else None,
            "url": url,
            "price": price,
            "currency": currency if currency and re.fullmatch(r"[A-Z]{3}", currency) else None,
        }

    def facts(self) -> dict[str, Any]:
        # A page that says it is a product (Open Graph) and has no JSON-LD product.
        if self.og.get("og:type", "").lower() == "product" and not self.products:
            price = self.og.get("product:price:amount")
            currency = self.og.get("product:price:currency", "").upper()
            title = self.og.get("og:title") or (self.titles[0] if self.titles else "")
            if title:
                first_image = next(iter(self.images), None)
                self.products[title.lower()] = {
                    "name": title[:300],
                    "description": self.descriptions[0] if self.descriptions else None,
                    "image": first_image,
                    "sku": None,
                    "url": self._resolve(self.og["og:url"]) if self.og.get("og:url") else None,
                    "price": price if price and _PRICE.match(price) else None,
                    "currency": currency if re.fullmatch(r"[A-Z]{3}", currency) else None,
                }
        return {
            "site_names": self.site_names,
            "titles": self.titles,
            "descriptions": self.descriptions,
            "headings": self.headings,
            "theme_colors": self.theme_colors,
            "colors": dict(self.colors.most_common(MAX_COLORS)),
            "fonts": dict(self.fonts.most_common(MAX_FONTS)),
            "stylesheets": self.stylesheets,
            "logos": [{"url": u, "kind": k} for u, k in self.logos.items()],
            "images": [{"url": u, "alt": a, "kind": k} for u, (a, k) in self.images.items()],
            "products": list(self.products.values()),
            "socials": self.socials,
            "languages": self.languages,
            "kinds": self.kinds,
            "countries": self.countries,
        }


def parse(data: bytes, url: str, mode: str) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace")
    if mode == "css":
        return {
            "colors": dict(css_colors(text).most_common(MAX_COLORS)),
            "fonts": dict(css_fonts(text).most_common(MAX_FONTS)),
        }
    parser = _Facts(url)
    parser.feed(text)
    parser.close()
    return parser.facts()


def main() -> None:
    _limit_resources()
    mode, url = sys.argv[1], sys.argv[2]
    data = sys.stdin.buffer.read()
    try:
        result: dict[str, Any] = {"ok": True, "facts": parse(data, url, mode)}
    except Exception as err:
        result = {"ok": False, "error": type(err).__name__}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
