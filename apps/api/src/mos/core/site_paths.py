"""Website paths and the patterns that protect them (backlog 6.1.1). Pure functions, used by
the site's protected zones (``mos.website.zones``) and by CMS connectors, which refuse writes
to their own protected pages again (``mos.connectors.simulated.website``).

A path is compared in one form: lower case, percent-decoded once, no query or fragment, no
empty, ``.`` or ``..`` segments, and no trailing slash (``/`` stays ``/``). A path that
cannot be put in that form is refused rather than guessed at.

A pattern is a path whose segments may hold ``*`` (any characters within one segment); a
segment that is exactly ``**`` matches any number of whole segments, none included. So
``**/cart/**`` matches ``/cart``, ``/en-in/cart`` and ``/cart/items/2``, but not
``/blog/cart-tips``. Patterns are matched against the path as given and, when its first
segment is a locale (``en``, ``en-in``), against the path without it.
"""

import re
from functools import cache
from typing import Final
from urllib.parse import unquote, urlsplit

MAX_PATH: Final = 2000
MAX_PATTERN: Final = 200
_SEGMENT: Final = re.compile(r"^[a-z0-9\-._~!$&'()+,;=:@%]+$")
_PATTERN_SEGMENT: Final = re.compile(r"^(\*\*|[a-z0-9\-._~*]+)$")
_LOCALE: Final = re.compile(r"^[a-z]{2}(-[a-z]{2})?$")


class PathError(ValueError):
    """The path or pattern cannot be read safely."""


def normalize(value: str) -> str:
    """The path in its one compared form (module docstring). Takes a path or a URL."""
    text = value.strip()
    if not text or len(text) > MAX_PATH:
        raise PathError("give a path such as /about")
    if "://" in text:
        text = urlsplit(text).path or "/"
    text = text.split("#", 1)[0].split("?", 1)[0]
    if not text.startswith("/"):
        raise PathError("a path starts with /")
    decoded = unquote(text).lower()
    if "\\" in decoded or any(ord(c) < 0x21 for c in decoded):
        raise PathError("the path holds characters a page address cannot")
    segments = [s for s in decoded.split("/") if s]
    if any(s in (".", "..") for s in segments):
        raise PathError("the path climbs out of the site")
    if any(not _SEGMENT.match(s) for s in segments):
        raise PathError("the path holds characters a page address cannot")
    return "/" + "/".join(segments)


def check_pattern(value: str) -> str:
    """A pattern in its stored form (lower case, no trailing slash), or ``PathError``."""
    text = value.strip().lower()
    if not text or len(text) > MAX_PATTERN or not text.startswith(("/", "**")):
        raise PathError("a pattern starts with / or **, such as /offers/** or **/careers")
    segments = [s for s in text.split("/") if s]
    if not segments:
        raise PathError("protecting / alone would protect the home page only; name the page")
    if any(not _PATTERN_SEGMENT.match(s) for s in segments):
        raise PathError("use letters, digits, - . _ ~ and * in a pattern")
    if any("**" in s and s != "**" for s in segments):
        raise PathError("** stands alone between slashes")
    if all(s == "**" for s in segments):
        raise PathError("that pattern protects the whole site; name the pages")
    return ("" if segments[0] == "**" else "/") + "/".join(segments)


@cache
def _compiled(pattern: str) -> re.Pattern[str]:
    parts: list[str] = []
    for segment in [s for s in pattern.split("/") if s]:
        if segment == "**":
            parts.append("(?:/[^/]+)*")
        else:
            parts.append("/" + "[^/]*".join(re.escape(p) for p in segment.split("*")))
    return re.compile("".join(parts) or "/")


def _forms(path: str) -> tuple[str, ...]:
    segments = path.split("/")[1:]
    if segments and segments[0] and _LOCALE.match(segments[0]):
        return (path, "/" + "/".join(segments[1:]))
    return (path,)


def matches(pattern: str, path: str) -> bool:
    """Whether a normalized path falls under a stored pattern."""
    regex = _compiled(pattern)
    return any(regex.fullmatch(form) for form in _forms(path))
