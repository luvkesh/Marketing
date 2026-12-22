"""Addresses written in a page, read the way a browser reads them. Pure functions.

A page's ``src`` or ``href`` is not always tidy. Some sites write their picture addresses
with escaped slashes (``\\/\\/cdn.example.com/a.png``, as in a JSON string), with extra
slashes, or broken over lines. A browser still loads them, because the URL Standard reads a
backslash before the query as a slash, ignores extra slashes before the host of an ``http``
or ``https`` address and drops tabs and line breaks. ``urllib.parse.urljoin`` follows the
older RFC 3986 and does none of that: it made ``https://site/\\/\\/cdn.example.com/a.png``
from the address above, a page of the site itself, so a scan offered pictures nobody could
see. ``join`` applies those three rules first, so a scan reads the address a visitor's
browser would load.

Source: URL Standard, https://url.spec.whatwg.org/#url-parsing (read 2026-12-22): leading
and trailing C0 controls and spaces are removed, ASCII tabs and newlines are removed, and
for special schemes ``\\`` is read as ``/`` in the relative, authority and path states (not
in the query or fragment); the "special authority ignore slashes" state skips further ``/``
and ``\\`` before the host.
"""

import re
from typing import Final
from urllib.parse import urljoin

_EDGES: Final = "".join(chr(c) for c in range(0x21))  # C0 controls and space
_BREAKS: Final = {0x09: None, 0x0A: None, 0x0D: None}
_HOST_SLASHES: Final = re.compile(r"^((?:https?:)?)/{2,}", re.IGNORECASE)


def tidy(ref: str) -> str:
    """The reference with a browser's reading applied: no outer spaces, no tabs or line
    breaks, backslashes before the query read as slashes, and exactly two slashes before a
    host."""
    ref = ref.strip(_EDGES).translate(_BREAKS)
    cut = min((at for at in (ref.find("?"), ref.find("#")) if at >= 0), default=len(ref))
    head = _HOST_SLASHES.sub(r"\1//", ref[:cut].replace("\\", "/"))
    return head + ref[cut:]


def join(base: str, ref: str) -> str:
    """The absolute address a browser on the page ``base`` would load for ``ref``. Raises
    ``ValueError`` for an address that cannot be read, as ``urljoin`` does."""
    return urljoin(base, tidy(ref))


def reread(url: str) -> str:
    """An absolute address that an earlier read made with ``urljoin`` alone, as a browser
    would have loaded it. Such an address still holds the backslashes of the reference it
    came from (``https://site/\\/\\/cdn.example.com/a.png``): the part from the path segment
    with the first backslash on is that reference, and what stands before it is the page's
    folder, so joining the two again gives the address the page meant. An address with no
    backslash before its query comes back as it is."""
    cut = min((at for at in (url.find("?"), url.find("#")) if at >= 0), default=len(url))
    first = url.find("\\", 0, cut)
    host = url.find("://")
    if first < 0 or host < 0:
        return url
    start = url.rfind("/", 0, first) + 1
    if start <= host + 3:  # the backslash is in the host itself: not ours to guess at
        return url
    try:
        return join(url[:start], url[start:])
    except ValueError:
        return url
