"""Pictures of a website that are page furniture, not photos: app store badges, social media
icons and small icons. Pure functions, no model.

A brand scan offers the pictures of the brand's own site for a person to keep
(``mos.research.brand_scan``). A footer's "Get it on Google Play" badge, its Instagram icon
and a row of 70 pixel icons are ``<img>`` elements too, so they took places in the short list
from the site's real photos. Each rule reads only what the page itself says:

- ``is_icon_size``: the page shows the picture at no more than ``ICON_SIDE`` pixels.
- ``is_store_badge``: it stands in a link to an app store and is not shown large.
- ``names_a_badge``: its file name or alt text says nothing but the badge ("google-play",
  "twitter-black", "Follow us on Instagram"). One word more and it stays: "instagram-feed" or
  "team-on-linkedin" can be a photo.

A real photo left out is worse than a badge left in, which a person just does not tick. So a
JPEG, the format of photographs, is only ever left out for its size ("WhatsApp Image
2026-12-22.jpeg" is how many small businesses' photos are called), and a share image
(``og:image``) is never tested, because "facebook.png" there is the picture made for Facebook.
"""

import re
from typing import Final
from urllib.parse import unquote, urlsplit

ICON_SIDE: Final = 96
BADGE_SIDE: Final = 320
STORE_HOSTS: Final = frozenset(
    {"apps.apple.com", "itunes.apple.com", "play.google.com", "apps.microsoft.com"}
)
_PIXELS: Final = re.compile(r"\s*(\d{1,5})(?:\.\d+)?\s*(?:px)?\s*", re.IGNORECASE)
_BADGE: Final = re.compile(
    r"app[\W_]?store|google[\W_]?play|play[\W_]?store|instagram|facebook|(?<![a-z])fb(?![a-z])"
    r"|twitter|linked[\W_]?in|youtube|whatsapp|tiktok|pinterest|telegram|snapchat"
)
_WORD: Final = re.compile(r"[^\W\d_]+")
# What a badge's name says besides whose badge it is. "image", "photo" and "share" are not
# here on purpose (see above).
_FILLER: Final = frozenset(
    {
        "a", "android", "app", "apple", "apps", "available", "badge", "black", "blue", "btn",
        "button", "channel", "circle", "color", "colored", "colour", "coloured", "dark",
        "download", "en", "filled", "find", "flat", "follow", "footer", "for", "from", "get",
        "google", "gray", "grey", "header", "ico", "icon", "icons", "in", "ios", "it", "join",
        "light", "link", "logo", "media", "now", "on", "our", "outline", "page", "play",
        "profile", "px", "round", "rounded", "social", "solid", "square", "store", "svg",
        "the", "to", "us", "visit", "white", "x",
    }
)  # fmt: skip


def _pixels(value: str) -> int | None:
    """A ``width`` or ``height`` attribute in pixels; None for "100%", "auto" or nothing."""
    match = _PIXELS.fullmatch(value)
    return int(match.group(1)) if match else None


def _is_jpeg(url: str) -> bool:
    return urlsplit(url).path.lower().endswith((".jpg", ".jpeg"))


def is_icon_size(width: str, height: str) -> bool:
    sides = [side for side in (_pixels(width), _pixels(height)) if side is not None]
    if not sides or max(sides) > ICON_SIDE:
        return False
    # width="16" height="9" gives the picture's shape, not its size.
    return not (len(sides) == 2 and sides[0] != sides[1] and max(sides) <= 21)


def is_store_badge(link: str, url: str, width: str) -> bool:
    if (urlsplit(link).hostname or "").lower() not in STORE_HOSTS or _is_jpeg(url):
        return False
    return (_pixels(width) or 0) <= BADGE_SIDE


def _only_a_badge(text: str) -> bool:
    rest, badges = _BADGE.subn(" ", text.lower())
    return badges > 0 and _FILLER.issuperset(_WORD.findall(rest))


def names_a_badge(url: str, alt: str | None) -> bool:
    if _is_jpeg(url):
        return False
    name = unquote(urlsplit(url).path).rsplit("/", 1)[-1]
    return _only_a_badge(name.rsplit(".", 1)[0]) or _only_a_badge(alt or "")
