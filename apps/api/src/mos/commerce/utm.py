"""Tagged links: UTM parameters that name our campaign and content (backlog 7.6.2).

``tag`` adds ``utm_source``, ``utm_medium``, ``utm_campaign`` and ``utm_content`` to a link
the product sends people to, deterministically: the same link, campaign and content always
give the same tagged link, our values replace any UTM values the link had, and every other
parameter keeps its place. Our campaign and content ids are written as ``mos-<uuid>``, so
``read`` can tell our links from anyone else's when a brand's systems send the landing page
of an order back to us.

Click ids: ``gclid`` is Google Ads' and ``fbclid`` Meta's; a touchpoint that has one is a
click on that platform's ad or post, whatever its UTM values say.

As built, no module writes outbound links yet (posts, emails and WhatsApp messages carry
the copy as written, and ad campaigns have no ads with destination links until 7.4.2 part
2), so publishing does not call ``tag`` today; it is the one place to tag links once they do.
"""

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

PREFIX = "mos-"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
CLICK_IDS: dict[str, str] = {"gclid": "google_ads", "fbclid": "meta_ads"}
MAX_VALUE = 200
_OURS = re.compile(r"^mos-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
_SLUG = re.compile(r"[^a-z0-9_.-]+")


def ref(value: UUID) -> str:
    return f"{PREFIX}{value}"


def ours(value: str | None) -> UUID | None:
    """Our id in a UTM value written by ``tag``; None for anything else."""
    if not value:
        return None
    found = _OURS.fullmatch(value.strip().lower())
    return UUID(found.group(1)) if found else None


def tag(
    url: str,
    *,
    source: str,
    medium: str,
    campaign_id: UUID,
    content_id: UUID | None = None,
) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("only http and https links are tagged")
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in UTM_KEYS]
    ours_ = [("utm_source", source), ("utm_medium", medium), ("utm_campaign", ref(campaign_id))]
    if content_id is not None:
        ours_.append(("utm_content", ref(content_id)))
    return urlunsplit(parts._replace(query=urlencode(kept + ours_)))


@dataclass(frozen=True)
class Touch:
    """What one touchpoint says about where the customer came from."""

    source: str | None
    medium: str | None
    campaign: str | None
    content: str | None
    term: str | None
    click_id_kind: Literal["gclid", "fbclid"] | None
    click_id: str | None

    @property
    def campaign_ref(self) -> UUID | None:
        return ours(self.campaign)

    @property
    def content_ref(self) -> UUID | None:
        return ours(self.content)

    @property
    def channel(self) -> str:
        """The platform of a click id, else the UTM source, else ``untagged``."""
        if self.click_id_kind is not None:
            return CLICK_IDS[self.click_id_kind]
        if self.source:
            slug = _SLUG.sub("_", self.source.lower()).strip("_")[:40]
            if slug:
                return slug
        return "untagged"


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text[:MAX_VALUE] if text else None


def read(params: dict[str, str | None], url: str | None = None) -> Touch:
    """A touchpoint from its parameters, those in ``url``'s query filling any not given."""
    merged: dict[str, str | None] = {}
    if url:
        query = urlsplit(url.strip()).query
        merged.update({k: v for k, v in parse_qsl(query) if k in (*UTM_KEYS, *CLICK_IDS)})
    merged.update({k: v for k, v in params.items() if v})
    kind: Literal["gclid", "fbclid"] | None = None
    click: str | None = None
    if merged.get("gclid"):
        kind, click = "gclid", _clean(merged["gclid"])
    elif merged.get("fbclid"):
        kind, click = "fbclid", _clean(merged["fbclid"])
    return Touch(
        _clean(merged.get("utm_source")),
        _clean(merged.get("utm_medium")),
        _clean(merged.get("utm_campaign")),
        _clean(merged.get("utm_content")),
        _clean(merged.get("utm_term")),
        kind,
        click,
    )
