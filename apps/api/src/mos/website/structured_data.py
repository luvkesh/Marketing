"""Structured data for new pages (backlog 6.10.4): JSON-LD built in code, checked before
the page goes out.

Built from the page and the brand, never by a model: ``Article`` for a blog post (headline,
description, url, ``datePublished`` with its time zone, the brand as author and publisher),
``BreadcrumbList`` from the site's home to the page, and the brand's ``Organization`` (name,
url). Checked against what schema.org's types expect and what Google's structured data
pages name (read 2026-12-17):

- Article (https://developers.google.com/search/docs/appearance/structured-data/article):
  "There are no required properties"; recommended ``headline``, ``image``,
  ``datePublished``, ``dateModified``, ``author`` (a Person or Organization with ``name``
  and ``url``); dates in ISO 8601 with time zone information. We require ``headline``,
  ``datePublished``, ``author.name`` and ``publisher.name`` (our own rule: an Article
  without them says nothing a reader or a search engine can use), and do not set ``image``
  (the page's images are not known as files here).
- Breadcrumb (https://developers.google.com/search/docs/appearance/structured-data/breadcrumb):
  ``itemListElement`` with at least two ``ListItem``s, each with ``position`` (1 is the
  start of the trail), ``name`` and ``item`` (not required on the last item).
- Organization (https://developers.google.com/search/docs/appearance/structured-data/organization):
  no required properties; ``name`` and ``url`` are among those it says to focus on, and we
  require both.

Anything else is refused: an unknown ``@type``, a property of the wrong kind, an address
that is not HTTPS on the site, a date without a zone. The block is serialized with ``<``
escaped, so it cannot close the script element it is served in. Invalid structured data
blocks the page (the change fails before it is sent).
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from urllib.parse import urlsplit

CONTEXT: Final = "https://schema.org"
DOCS: Final = (
    "https://developers.google.com/search/docs/appearance/structured-data/article",
    "https://developers.google.com/search/docs/appearance/structured-data/breadcrumb",
    "https://developers.google.com/search/docs/appearance/structured-data/organization",
)
MAX_TEXT: Final = 300
# The first breadcrumb: the site's home page.
HOME: Final = "Home"
MAX_DESCRIPTION: Final = 500


class StructuredDataError(ValueError):
    pass


@dataclass(frozen=True)
class PageFacts:
    """What the JSON-LD is built from."""

    kind: str
    url: str
    title: str
    description: str
    published_at: datetime
    site_url: str
    brand_name: str


def _text(value: object, where: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StructuredDataError(f"{where} needs a text")
    if len(value) > limit:
        raise StructuredDataError(f"{where} is longer than {limit} characters")
    return value


def _url(value: object, where: str, host: str) -> str:
    if not isinstance(value, str):
        raise StructuredDataError(f"{where} needs an address")
    parts = urlsplit(value)
    if parts.scheme != "https" or parts.hostname != host:
        raise StructuredDataError(f"{where} is not an HTTPS address on the site")
    return value


def _date(value: object, where: str) -> None:
    if not isinstance(value, str):
        raise StructuredDataError(f"{where} needs a date")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise StructuredDataError(f"{where} is not an ISO 8601 date and time") from None
    if parsed.tzinfo is None:
        raise StructuredDataError(f"{where} has no time zone")


def _keys(node: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = set(node) - allowed - {"@type", "@context", "@id"}
    if extra:
        raise StructuredDataError(f"{where} has properties we do not set: {sorted(extra)}")


def _named(node: object, types: set[str], where: str, host: str) -> None:
    if not isinstance(node, dict) or node.get("@type") not in types:
        raise StructuredDataError(f"{where} must be one of {sorted(types)}")
    _keys(node, {"name", "url"}, where)
    _text(node.get("name"), f"{where}.name")
    if "url" in node:
        _url(node["url"], f"{where}.url", host)


def _organization(node: dict[str, Any], host: str) -> None:
    _keys(node, {"name", "url"}, "Organization")
    _text(node.get("name"), "Organization.name")
    _url(node.get("url"), "Organization.url", host)


def _article(node: dict[str, Any], host: str) -> None:
    _keys(
        node,
        {
            "headline",
            "description",
            "url",
            "mainEntityOfPage",
            "datePublished",
            "author",
            "publisher",
        },
        "Article",
    )
    _text(node.get("headline"), "Article.headline")
    if "description" in node:
        _text(node["description"], "Article.description", MAX_DESCRIPTION)
    _url(node.get("url"), "Article.url", host)
    if "mainEntityOfPage" in node:
        _url(node["mainEntityOfPage"], "Article.mainEntityOfPage", host)
    _date(node.get("datePublished"), "Article.datePublished")
    _named(node.get("author"), {"Organization", "Person"}, "Article.author", host)
    _named(node.get("publisher"), {"Organization"}, "Article.publisher", host)


def _breadcrumbs(node: dict[str, Any], host: str) -> None:
    _keys(node, {"itemListElement"}, "BreadcrumbList")
    items = node.get("itemListElement")
    if not isinstance(items, list) or len(items) < 2:
        raise StructuredDataError("BreadcrumbList needs at least two items")
    for n, item in enumerate(items, start=1):
        where = f"BreadcrumbList item {n}"
        if not isinstance(item, dict) or item.get("@type") != "ListItem":
            raise StructuredDataError(f"{where} is not a ListItem")
        _keys(item, {"position", "name", "item"}, where)
        position = item.get("position")
        if isinstance(position, bool) or position != n:
            raise StructuredDataError(f"{where} has position {position!r}, not {n}")
        _text(item.get("name"), f"{where}.name")
        if "item" in item or n < len(items):
            _url(item.get("item"), f"{where}.item", host)


CHECKS: Final = {"Article": _article, "BreadcrumbList": _breadcrumbs, "Organization": _organization}


def validate(blocks: list[dict[str, Any]], site_url: str) -> None:
    """Raises ``StructuredDataError`` naming the first problem."""
    host = urlsplit(site_url).hostname or ""
    if not blocks:
        raise StructuredDataError("there is no structured data")
    for block in blocks:
        if not isinstance(block, dict) or block.get("@context") != CONTEXT:
            raise StructuredDataError(f"each block names its context {CONTEXT}")
        check = CHECKS.get(str(block.get("@type")))
        if check is None:
            raise StructuredDataError(f"we do not set {block.get('@type')!r} structured data")
        check(block, host)


def build(facts: PageFacts) -> list[dict[str, Any]]:
    """The page's JSON-LD blocks, before they are checked."""
    organization = {"@type": "Organization", "name": facts.brand_name, "url": facts.site_url}
    blocks: list[dict[str, Any]] = []
    if facts.kind == "post":
        article: dict[str, Any] = {
            "@context": CONTEXT,
            "@type": "Article",
            "headline": facts.title,
            "url": facts.url,
            "mainEntityOfPage": facts.url,
            "datePublished": facts.published_at.isoformat(timespec="seconds"),
            "author": organization,
            "publisher": organization,
        }
        if facts.description:
            article["description"] = facts.description
        blocks.append(article)
    blocks.append(
        {
            "@context": CONTEXT,
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": HOME, "item": facts.site_url},
                {"@type": "ListItem", "position": 2, "name": facts.title, "item": facts.url},
            ],
        }
    )
    blocks.append({"@context": CONTEXT, **organization})
    return blocks


def serialize(blocks: list[dict[str, Any]]) -> str:
    """One JSON array for one script element, ``<`` escaped so it cannot end the element."""
    return json.dumps(blocks, ensure_ascii=False, sort_keys=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )


def parse(value: str) -> list[dict[str, Any]]:
    try:
        blocks = json.loads(value)
    except ValueError:
        raise StructuredDataError("the structured data is not JSON") from None
    if not isinstance(blocks, list):
        raise StructuredDataError("the structured data is not a list of blocks")
    return blocks
