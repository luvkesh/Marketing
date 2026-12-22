"""A competitor's logo, as its own website declares it (setup and the Competitors page show it
beside the name). The home page is read the way research reads pages (``PageFetcher``: public
addresses only, robots.txt obeyed) and parsed in the sandboxed parser the setup scan uses
(``brand_facts``). Only the picture's address is kept, in this process for a day: nothing is
stored and nothing is copied. A site with no logo, or that cannot be read, gives ``None`` and the
page shows its stand-in picture.
"""

import time
from collections.abc import Awaitable, Callable
from typing import Final, Protocol

from mos.research import brand_facts
from mos.research.brand_facts import BrandFacts, FactsError
from mos.research.fetch import FetchRefusedError, FetchUnavailableError, Page

# A square icon reads best on the small tile; a JSON-LD logo is often a wide wordmark.
RANK: Final = {"touch_icon": 0, "jsonld": 1, "icon": 2, "img": 3}
FOUND_SECONDS: Final = 24 * 3600
# A site that could not be read is asked again sooner.
MISSED_SECONDS: Final = 3600
MAX_KEPT: Final = 2000

ReadFacts = Callable[[bytes, str, str], Awaitable[BrandFacts]]


class Fetcher(Protocol):
    async def fetch(self, url: str) -> Page: ...


_kept: dict[str, tuple[float, str | None]] = {}


def best(facts: BrandFacts) -> str | None:
    """The logo to show: by kind (``RANK``), first found first; https only, so the page never
    loads a picture over plain http."""
    usable = [x for x in facts.logos if x.url.startswith("https://") and x.kind in RANK]
    if not usable:
        return None
    return min(enumerate(usable), key=lambda p: (RANK[p[1].kind], p[0]))[1].url


async def _read_facts(data: bytes, url: str, mode: str) -> BrandFacts:
    return await brand_facts.read(data, url, mode)


async def find(
    fetcher: Fetcher,
    domain: str,
    *,
    read_facts: ReadFacts = _read_facts,
    now: Callable[[], float] = time.monotonic,
) -> str | None:
    """The logo address for ``domain`` (a stored competitor domain, such as "rival.com")."""
    at = now()
    kept = _kept.get(domain)
    if kept and kept[0] > at:
        return kept[1]
    url: str | None = None
    try:
        page = await fetcher.fetch(f"https://{domain}/")
        if page.media_type == "text/html":
            url = best(await read_facts(page.body, page.url, "html"))
    except (FetchRefusedError, FetchUnavailableError, FactsError):
        url = None
    if len(_kept) >= MAX_KEPT:
        _kept.clear()
    _kept[domain] = (at + (FOUND_SECONDS if url else MISSED_SECONDS), url)
    return url


def forget() -> None:
    """Tests start with nothing kept."""
    _kept.clear()
