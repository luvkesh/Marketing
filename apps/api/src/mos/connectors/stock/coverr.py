"""Coverr videos (API docs read 2026-12-20, see README.md).

The key goes in ``x-api-key``. File addresses are signed for our key and change at
midnight UTC, so they are read again by id when a video is chosen. A free (demo) key asks
for a "Videos by Coverr" credit on every post that uses one, so the credit is marked as
needed.
"""

from typing import Final

import httpx

from mos.connectors.stock import (
    LICENCE_URLS,
    PAGE_SIZE,
    Kind,
    StockFile,
    StockItem,
    StockPage,
    as_int,
    as_str,
    get_json,
)

API: Final = "https://api.coverr.co"


class Coverr:
    name = "coverr"
    label = "Coverr"
    kinds: tuple[Kind, ...] = ("video",)
    home_url = "https://coverr.co"
    file_hosts: tuple[str, ...] = ("coverr.co",)

    def __init__(self, key: str) -> None:
        self._headers = {"x-api-key": key}

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        if kind != "video":
            return StockPage([], page, False)
        # Coverr counts pages from 0.
        body = await get_json(
            http,
            f"{API}/videos",
            params={"query": query, "page": page - 1, "page_size": PAGE_SIZE, "urls": "true"},
            headers=self._headers,
        )
        if not isinstance(body, dict):
            return StockPage([], page, False)
        rows = body.get("hits")
        found = [parse(r) for r in rows] if isinstance(rows, list) else []
        pages = as_int(body.get("pages")) or 0
        return StockPage([i for i in found if i is not None], page, page < pages)

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if kind != "video" or not item_id.replace("-", "").replace("_", "").isalnum():
            return None
        return parse(await get_json(http, f"{API}/videos/{item_id}", headers=self._headers))

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """The file is fetched from ``mp4_download``, which Coverr counts as a download."""


def parse(row: object) -> StockItem | None:
    if not isinstance(row, dict) or as_str(row.get("id")) is None:
        return None
    urls = row.get("urls")
    if not isinstance(urls, dict):
        return None
    link = as_str(urls.get("mp4_download")) or as_str(urls.get("mp4"))
    if link is None:
        return None
    seconds = row.get("duration")
    duration = (
        round(float(seconds) * 1000)
        if isinstance(seconds, int | float) and not isinstance(seconds, bool)
        else None
    )
    item_id = str(row["id"])
    return StockItem(
        source="coverr",
        id=item_id,
        kind="video",
        title=(as_str(row.get("title")) or "Coverr video")[:200],
        preview_url=as_str(row.get("thumbnail")) or as_str(row.get("poster")),
        file=StockFile(
            link, "video/mp4", as_int(row.get("max_width")), as_int(row.get("max_height"))
        ),
        # The API gives no page address for a video, and we do not make one up.
        page_url="https://coverr.co",
        creator=None,
        creator_url=None,
        licence="coverr",
        licence_url=LICENCE_URLS["coverr"],
        credit="Videos by Coverr (coverr.co)",
        credit_required=True,
        duration_ms=duration,
    )
