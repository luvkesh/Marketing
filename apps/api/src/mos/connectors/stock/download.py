"""Fetching one chosen stock file, from its library's own hosts only.

The address is the one the library's API gave when the item was read again by id. It
must be ``https`` on a host the library serves files from; redirects are followed by hand,
at most three, and each target is checked the same way. The body stops at ``max_bytes``.
"""

from typing import Final

import httpx

from mos.connectors.stock import USER_AGENT, StockError, host_allowed

MAX_REDIRECTS: Final = 3
REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
DOWNLOAD_TIMEOUT: Final = httpx.Timeout(60.0, connect=5.0)


async def fetch(http: httpx.AsyncClient, url: str, hosts: tuple[str, ...], max_bytes: int) -> bytes:
    """The file's bytes. ``StockError`` codes: ``file_host_refused``, ``file_too_large``,
    ``file_unavailable``."""
    for _ in range(MAX_REDIRECTS + 1):
        if not host_allowed(url, hosts):
            raise StockError("file_host_refused", url.split("?", 1)[0][:200])
        try:
            async with http.stream(
                "GET",
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=DOWNLOAD_TIMEOUT,
                follow_redirects=False,
            ) as response:
                if response.status_code in REDIRECTS:
                    location = response.headers.get("location", "")
                    url = str(response.url.join(location))
                    continue
                if response.status_code != 200:
                    raise StockError("file_unavailable", f"status {response.status_code}")
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > max_bytes:
                    raise StockError("file_too_large", declared)
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise StockError("file_too_large", str(size))
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as exc:
            raise StockError("file_unavailable", type(exc).__name__) from None
    raise StockError("file_unavailable", "too many redirects")
