"""Free stock libraries: search photos, videos and sounds that a business may use in its
marketing, and fetch the file of one it chose (backlog 4.3.4).

Each library is a read-only client of its official API (links, dates and facts in
README.md): ``search`` lists one page of results and ``get`` reads one item again by its
id, so a file is always fetched from what the library itself answers, never from an
address a browser sent. Only items whose licence lets a business use them commercially
and change them (crop, trim, put words over), without sharing its own work under the same
licence, are ever returned: the libraries' own licences (Pexels, Unsplash, Pixabay,
Coverr), CC0, the Public Domain Mark and CC BY (credit needed). Non-commercial (NC),
no-derivatives (ND) and share-alike (SA) works are left out.

The platform's own API keys come from settings and are passed in per call; nothing here
reads the vault or a tenant's credentials.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal, Protocol
from urllib.parse import urlsplit

import httpx

from mos.connectors.sdk import PermanentError, RateLimitedError, TransientError

Kind = Literal["photo", "video", "sound"]
KINDS: Final[tuple[Kind, ...]] = ("photo", "video", "sound")
Licence = Literal["pexels", "unsplash", "pixabay", "coverr", "cc0", "pdm", "cc-by"]
LICENCE_NAMES: Final[dict[Licence, str]] = {
    "pexels": "Pexels licence",
    "unsplash": "Unsplash licence",
    "pixabay": "Pixabay content licence",
    "coverr": "Coverr licence",
    "cc0": "CC0 (no rights reserved)",
    "pdm": "Public domain",
    "cc-by": "Creative Commons Attribution (CC BY)",
}
LICENCE_URLS: Final[dict[Licence, str]] = {
    "pexels": "https://www.pexels.com/license/",
    "unsplash": "https://unsplash.com/license",
    "pixabay": "https://pixabay.com/service/license-summary/",
    "coverr": "https://coverr.co/license",
    "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "pdm": "https://creativecommons.org/publicdomain/mark/1.0/",
    "cc-by": "https://creativecommons.org/licenses/by/4.0/",
}
PAGE_SIZE: Final = 20
MAX_QUERY: Final = 100
TIMEOUT: Final = httpx.Timeout(15.0, connect=5.0)
# Shown in every client's User-Agent; Wikimedia asks for a way to reach the operator.
USER_AGENT: Final = "AutoGrowX-StockSearch/1.0"


@dataclass(frozen=True)
class StockFile:
    """The one file we would keep: its address, type and what the library says of it."""

    url: str
    mime: str
    width: int | None = None
    height: int | None = None
    size_bytes: int | None = None


@dataclass(frozen=True)
class StockItem:
    source: str
    id: str
    kind: Kind
    title: str
    # Shown in search results straight from the library (Unsplash requires its own
    # addresses to be used; Pixabay allows them for showing results).
    preview_url: str | None
    file: StockFile
    page_url: str
    creator: str | None
    creator_url: str | None
    licence: Licence
    licence_url: str
    credit: str
    credit_required: bool
    duration_ms: int | None = None
    # Library-specific facts needed after a choice (Unsplash's download_location).
    extra: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class StockPage:
    items: list[StockItem]
    page: int
    has_more: bool


class StockError(Exception):
    """The library could not answer; ``code`` is stable and shown to people."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail = detail


class Library(Protocol):
    name: str
    label: str
    kinds: tuple[Kind, ...]
    home_url: str
    # Hosts its files are served from; a file anywhere else is never fetched.
    file_hosts: tuple[str, ...]

    async def search(
        self, http: httpx.AsyncClient, query: str, kind: Kind, page: int
    ) -> StockPage: ...

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None: ...

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Tells the library its item was chosen, where its guidelines ask for it."""
        ...


def clean_query(query: str) -> str:
    return " ".join(query.split())[:MAX_QUERY]


def credit_line(creator: str | None, library: str) -> str:
    return f"{creator} on {library}" if creator else library


def host_allowed(url: str, hosts: tuple[str, ...]) -> bool:
    """``https`` on the default port, no user name, and the host is one of ``hosts`` or a
    subdomain of one."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or parts.username or parts.password or port not in {None, 443}:
        return False
    return any(host == h or host.endswith("." + h) for h in hosts)


def as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def as_str(value: object) -> str | None:
    if isinstance(value, str):
        clean = " ".join(value.split())
        return clean or None
    return None


async def get_json(
    http: httpx.AsyncClient,
    url: str,
    *,
    params: Mapping[str, str | int] | None = None,
    headers: Mapping[str, str] | None = None,
) -> object:
    """One GET; 404 is ``None``; 429 ``RateLimitedError``; 401/403 ``PermanentError``
    (key wrong or not allowed); 5xx and network errors ``TransientError``."""
    sent = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    try:
        response = await http.get(url, params=params, headers=sent, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise TransientError(type(exc).__name__) from None
    if response.status_code == 404:
        return None
    if response.status_code == 429:
        retry = response.headers.get("Retry-After", "")
        raise RateLimitedError(float(retry) if retry.isdigit() else 60.0)
    if response.status_code in {401, 403}:
        raise PermanentError(f"refused ({response.status_code})")
    if response.status_code >= 500:
        raise TransientError(f"status {response.status_code}")
    if response.status_code >= 400:
        raise PermanentError(f"status {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise TransientError("not json") from None
