"""Deterministic checks of a site change (backlog 6.1.3): code, versioned, offline.

Each check reads a :class:`Material` (the change's fields, the site's domain, the brand's
prohibited terms and the claims the change names) and returns findings naming the field
and the rule, in the shape of the creative checks (``mos.creative.checks``). A check of
``severity`` error with findings fails the change; a warning is shown and does not.

- ``html_allowed@1``: the body uses only an allowlist of tags and attributes: no script,
  iframe, style, form or embedded objects, no ``style`` or event (``on…``) attributes.
- ``links_safe@1``: every link and image address is HTTPS or a path on the site; no
  ``javascript:``, ``data:`` or plain HTTP. Whether the links to the site's own pages
  answer is checked when the change is published (:func:`site_links`, read through the CMS
  connector's public address); links to other sites are never fetched.
- ``one_h1@1``: at most one H1 in the body (the CMS shows the title as the page's H1).
- ``images_alt@1``: every image has alt text.
- ``canonical_same_site@1``: a canonical address, when given, is HTTPS on the site.
- ``prohibited_terms@1``: the brand's prohibited terms nowhere in the text (title, body
  text, image alt text, excerpt, meta title and description), matched as the creative check
  does.
- ``claims_usable@1`` and ``figures_from_claims@1``: the claims named are the brand's,
  approved and valid today; every percentage, multiplier and price appears in one of them.
- ``meta_lengths@1`` (warning): meta title at most 60 characters, meta description 50 to
  160, as search engines show them.

A new page made for a trend opportunity (backlog 6.9.2, :class:`TrendFacts`) is checked
further, against scaled content abuse:

- ``not_near_duplicate@1``: at most half of the page's 5-word phrases are on any one page
  of the site (its newest site read) or in another page the product made for it; the page
  it repeats is named. The site must have been read.
- ``not_cannibalizing@1``: the site's average position for the trend's search over the
  newer week is worse than 10: a page that already shows on the first page of results for
  it should be updated instead. An unknown position fails.
- ``trend_quota@1``: fewer than 3 trend pages of the site asked to publish in the last 24
  hours.
"""

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from typing import Any, Final, Literal
from urllib.parse import urlsplit
from uuid import UUID

from mos.agents.hybrid import banned_matches, excerpt, normal, unapproved_figures
from mos.creative.checks import REASONS, Finding

Severity = Literal["error", "warning"]

ALLOWED_TAGS: Final[Mapping[str, frozenset[str]]] = {
    **{t: frozenset() for t in (
        "p", "h2", "h3", "h4", "h5", "h6", "h1", "ul", "ol", "li", "strong", "em", "b", "i",
        "u", "br", "hr", "blockquote", "figure", "figcaption", "code", "pre", "span", "div",
        "table", "thead", "tbody", "tr", "small", "sup", "sub",
    )},
    "a": frozenset({"href", "title", "rel", "target"}),
    "img": frozenset({"src", "alt", "width", "height", "loading"}),
    "th": frozenset({"colspan", "rowspan", "scope"}),
    "td": frozenset({"colspan", "rowspan"}),
}  # fmt: skip
# Any tag may carry these.
GLOBAL_ATTRIBUTES: Final = frozenset({"class", "id", "lang", "dir"})
URL_ATTRIBUTES: Final = frozenset({"href", "src"})
META_TITLE_MAX: Final = 60
META_DESCRIPTION_RANGE: Final = (50, 160)
# Trend pages (6.9.2).
SHINGLE: Final = 5
NEAR_DUPLICATE: Final = Decimal("0.5")
PAGE_ONE: Final = Decimal(10)
TREND_QUOTA: Final = 3
_WORDS: Final = re.compile(r"\w+")


@dataclass(frozen=True)
class TrendFacts:
    """What a trend page is checked against (``mos.website.trend_pages``)."""

    term: str
    # The site's average position for the term over the trend's newer week; None unknown.
    position: Decimal | None
    window: str
    # (address, text) of the site's pages as last read and of other pages made for it;
    # None: the site has not been read.
    pages: Sequence[tuple[str, str]] | None
    # Trend pages of the site asked to publish in the last 24 hours, this one left out.
    recent: int


@dataclass(frozen=True)
class Tag:
    name: str
    attributes: tuple[tuple[str, str | None], ...]


class _Reader(HTMLParser):
    """Reads tags and text without running or fetching anything."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[Tag] = []
        self.text: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(Tag(tag.lower(), tuple((k.lower(), v) for k, v in attrs)))
        if tag.lower() in ("script", "style"):
            self._skipping += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(Tag(tag.lower(), tuple((k.lower(), v) for k, v in attrs)))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style") and self._skipping:
            self._skipping -= 1

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.text.append(data)

    def handle_comment(self, data: str) -> None:
        self.tags.append(Tag("!--", ()))


@dataclass(frozen=True)
class Parsed:
    tags: tuple[Tag, ...]
    text: str


def parse(body: str) -> Parsed:
    reader = _Reader()
    reader.feed(body)
    reader.close()
    return Parsed(tuple(reader.tags), " ".join(" ".join(reader.text).split()))


@dataclass(frozen=True)
class Material:
    fields: Mapping[str, str]
    domain: str
    banned_terms: Sequence[str] = ()
    claim_ids: Sequence[UUID] = ()
    claim_texts: Mapping[UUID, str] = field(default_factory=dict)
    # Claims that may not be used, with the reason (mos.creative.claims.unusable).
    unusable: Mapping[UUID, str] = field(default_factory=dict)
    # Set for a new page made for a trend opportunity.
    trend: TrendFacts | None = None

    @property
    def body(self) -> Parsed:
        return parse(self.fields.get("body", ""))

    def texts(self) -> list[tuple[str, str]]:
        """The text people read, by field (the body without its tags)."""
        body = self.body
        out = [
            (k, self.fields[k]) for k in ("title", "excerpt", "meta_title") if self.fields.get(k)
        ]
        out.append(("body", body.text))
        out.extend(
            ("body.img.alt", value)
            for tag in body.tags
            if tag.name == "img"
            for name, value in tag.attributes
            if name == "alt" and value
        )
        if self.fields.get("meta_description"):
            out.append(("meta_description", self.fields["meta_description"]))
        return out


def _html_allowed(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for tag in m.body.tags:
        if tag.name == "!--":
            found.append(Finding("body", "HTML comments are not allowed", "<!-- -->"))
            continue
        allowed = ALLOWED_TAGS.get(tag.name)
        if allowed is None:
            found.append(Finding("body", f"<{tag.name}> is not allowed", f"<{tag.name}>"))
            continue
        for name, _ in tag.attributes:
            if name not in allowed and name not in GLOBAL_ATTRIBUTES:
                found.append(
                    Finding("body", f'"{name}" is not allowed on <{tag.name}>', f"<{tag.name}>")
                )
    return found


def _safe_url(value: str, *, relative: bool = True) -> bool:
    text = value.strip()
    if relative and ((text.startswith("/") and not text.startswith("//")) or text.startswith("#")):
        return True
    parts = urlsplit(text)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username


def site_links(body: str, domain: str) -> list[str]:
    """The paths on the site that the body links to (``<a href>``), in order, once each:
    site-relative paths and HTTPS addresses on the site's domain, without their query or
    fragment."""
    found: dict[str, None] = {}
    for tag in parse(body).tags:
        if tag.name != "a":
            continue
        href = (dict(tag.attributes).get("href") or "").strip()
        if not href or href.startswith(("#", "//")):
            continue
        parts = urlsplit(href)
        if parts.scheme:
            host = (parts.hostname or "").lower().removeprefix("www.")
            if parts.scheme != "https" or host != domain:
                continue
        found.setdefault(parts.path or "/", None)
    return list(found)


def _links_safe(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for tag in m.body.tags:
        for name, value in tag.attributes:
            if name in URL_ATTRIBUTES and not _safe_url(value or ""):
                found.append(
                    Finding(
                        f"body.{tag.name}.{name}",
                        "Use an HTTPS address or a path on the site",
                        (value or "")[:200],
                    )
                )
    return found


def _one_h1(m: Material) -> list[Finding]:
    count = sum(1 for t in m.body.tags if t.name == "h1")
    if count > 1:
        return [Finding("body", f"{count} H1 headings; a page has one (the title shows as H1)")]
    return []


def _images_alt(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for tag in m.body.tags:
        if tag.name != "img":
            continue
        attributes = dict(tag.attributes)
        if not (attributes.get("alt") or "").strip():
            found.append(Finding("body.img.alt", "Image without alt text", attributes.get("src")))
    return found


def _canonical(m: Material) -> list[Finding]:
    canonical = (m.fields.get("canonical") or "").strip()
    if not canonical:
        return []
    host = (urlsplit(canonical).hostname or "").lower().removeprefix("www.")
    if not _safe_url(canonical, relative=False) or host != m.domain:
        return [Finding("canonical", f"The canonical address is not on {m.domain}", canonical)]
    return []


def _prohibited_terms(m: Material) -> list[Finding]:
    found: list[Finding] = []
    for name, value in m.texts():
        text = normal(value)
        for term, start, end in banned_matches(text, m.banned_terms):
            found.append(Finding(name, f'Prohibited term "{term}"', excerpt(text, start, end)))
    return found


def _claims_usable(m: Material) -> list[Finding]:
    return [
        Finding(f"claim_ids[{i}]", REASONS[m.unusable[c]], str(c))
        for i, c in enumerate(m.claim_ids)
        if c in m.unusable
    ]


def _figures(m: Material) -> list[Finding]:
    named = [m.claim_texts[c] for c in m.claim_ids if c in m.claim_texts and c not in m.unusable]
    found: list[Finding] = []
    for name, value in m.texts():
        text = normal(value)
        for kind, start, end in unapproved_figures(text, named):
            what = "Price" if kind.startswith("money:") else "Figure"
            found.append(
                Finding(
                    name, f"{what} not in the claims this change names", excerpt(text, start, end)
                )
            )
    return found


_JOINERS: Final = frozenset({0x200C, 0x200D, 0x20E3}) | frozenset(range(0xFE00, 0xFE10))


def letters(text: str) -> int:
    """How many characters a person sees: a letter with its marks (the nukta of "ज़", a vowel
    sign, an accent) counts once, as does an emoji with its skin tone or joined parts and a
    flag. Close to Unicode's grapheme clusters without a library; ``len`` would count "ज़",
    written as two code points, twice."""
    count = 0
    joined = False
    flag = False
    for char in text:
        code = ord(char)
        if joined:  # the character a zero-width joiner joined to the one before
            joined = False
            continue
        if code == 0x200D:
            joined = True
            continue
        if (
            code in _JOINERS
            or 0x1F3FB <= code <= 0x1F3FF
            or 0xE0020 <= code <= 0xE007F
            or unicodedata.category(char) in ("Mn", "Mc", "Me")
        ):
            continue
        if 0x1F1E6 <= code <= 0x1F1FF:  # regional indicators: two make one flag
            flag = not flag
            if not flag:
                continue
        else:
            flag = False
        count += 1
    return count


def _meta_lengths(m: Material) -> list[Finding]:
    found: list[Finding] = []
    title = m.fields.get("meta_title") or ""
    if letters(title) > META_TITLE_MAX:
        found.append(
            Finding(
                "meta_title", f"{letters(title)} characters; search shows about {META_TITLE_MAX}"
            )
        )
    description = m.fields.get("meta_description") or ""
    low, high = META_DESCRIPTION_RANGE
    if not description:
        found.append(Finding("meta_description", "No meta description; search makes one up"))
    elif not low <= letters(description) <= high:
        found.append(
            Finding(
                "meta_description",
                f"{letters(description)} characters; search shows {low} to {high}",
            )
        )
    return found


def shingles(text: str) -> set[tuple[str, ...]]:
    words = _WORDS.findall(text.casefold())
    return {tuple(words[i : i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def containment(page: set[tuple[str, ...]], other: set[tuple[str, ...]]) -> Decimal:
    """The share of ``page``'s phrases that are in ``other``, 2 places (0 for an empty page)."""
    if not page:
        return Decimal(0)
    share = Decimal(len(page & other)) / Decimal(len(page))
    return share.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _near_duplicate(m: Material) -> list[Finding]:
    assert m.trend is not None  # noqa: S101 (trend checks run only with trend facts)
    if m.trend.pages is None:
        return [Finding("body", "The site has not been read, so repeats cannot be checked")]
    own = shingles(" ".join(text for _, text in m.texts()))
    worst: tuple[Decimal, str] | None = None
    for address, text in m.trend.pages:
        share = containment(own, shingles(text))
        if share >= NEAR_DUPLICATE and (worst is None or share > worst[0]):
            worst = (share, address)
    if worst is None:
        return []
    share, address = worst
    return [
        Finding(
            "body",
            f"{int(share * 100)}% of its 5-word phrases are on {address[:300]}: update that "
            "page instead",
            address[:300],
        )
    ]


def _cannibalizing(m: Material) -> list[Finding]:
    assert m.trend is not None  # noqa: S101 (trend checks run only with trend facts)
    if m.trend.position is None:
        return [
            Finding("body", f"The site's position for “{m.trend.term}” is unknown", m.trend.term)
        ]
    if m.trend.position <= PAGE_ONE:
        return [
            Finding(
                "body",
                f"The site already shows at average position {m.trend.position} for "
                f"“{m.trend.term}” ({m.trend.window}): update the page that ranks instead",
                m.trend.term,
            )
        ]
    return []


def _quota(m: Material) -> list[Finding]:
    assert m.trend is not None  # noqa: S101 (trend checks run only with trend facts)
    if m.trend.recent >= TREND_QUOTA:
        return [
            Finding(
                "body",
                f"The site had {m.trend.recent} trend pages asked to publish in the last 24 "
                f"hours; at most {TREND_QUOTA}",
            )
        ]
    return []


@dataclass(frozen=True)
class Check:
    key: str
    version: int
    severity: Severity
    run: Callable[[Material], list[Finding]]

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}"


REGISTRY: Final[tuple[Check, ...]] = (
    Check("html_allowed", 1, "error", _html_allowed),
    Check("links_safe", 1, "error", _links_safe),
    Check("one_h1", 1, "error", _one_h1),
    Check("images_alt", 1, "error", _images_alt),
    Check("canonical_same_site", 1, "error", _canonical),
    Check("prohibited_terms", 1, "error", _prohibited_terms),
    Check("claims_usable", 1, "error", _claims_usable),
    Check("figures_from_claims", 1, "error", _figures),
    Check("meta_lengths", 1, "warning", _meta_lengths),
)
TREND_REGISTRY: Final[tuple[Check, ...]] = (
    Check("not_near_duplicate", 1, "error", _near_duplicate),
    Check("not_cannibalizing", 1, "error", _cannibalizing),
    Check("trend_quota", 1, "error", _quota),
)


def run(material: Material, stage: str = "draft") -> dict[str, Any]:
    """Every check, in registry order, as stored on the change (``site_change.qa``); a trend
    page's checks after the others."""
    registry = REGISTRY + (TREND_REGISTRY if material.trend is not None else ())
    out: list[dict[str, Any]] = []
    for check in registry:
        findings = check.run(material)
        outcome = (
            "passed" if not findings else ("failed" if check.severity == "error" else "warned")
        )
        out.append(
            {
                "check": check.key,
                "version": check.version,
                "severity": check.severity,
                "outcome": outcome,
                "findings": [f.as_json() for f in findings],
            }
        )
    return {
        "stage": stage,
        "outcome": "failed" if any(c["outcome"] == "failed" for c in out) else "passed",
        "checks": out,
        "registry": sorted(c.ref for c in registry),
        "at": datetime.now(UTC).isoformat(),
    }
