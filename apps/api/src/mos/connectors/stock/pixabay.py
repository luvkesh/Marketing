"""Pixabay photos and videos (API docs read 2026-12-20, see README.md).

Pixabay asks that search answers be kept for 24 hours (the caller caches them), that its
image addresses be used only to show results (a chosen file is copied to our storage),
and that people see where results come from (every result names Pixabay).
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
    credit_line,
    get_json,
)

API: Final = "https://pixabay.com/api/"
VIDEO_SIZES: Final = ("medium", "large", "small", "tiny")


class Pixabay:
    name = "pixabay"
    label = "Pixabay"
    kinds: tuple[Kind, ...] = ("photo", "video")
    home_url = "https://pixabay.com"
    file_hosts: tuple[str, ...] = ("pixabay.com", "cdn.pixabay.com")

    def __init__(self, key: str) -> None:
        self._key = key

    def _url(self, kind: Kind) -> str:
        return API if kind == "photo" else f"{API}videos/"

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        params: dict[str, str | int] = {
            "key": self._key,
            "q": query,
            "page": page,
            "per_page": PAGE_SIZE,
            "safesearch": "true",
        }
        if kind == "photo":
            params["image_type"] = "photo"
        body = await get_json(http, self._url(kind), params=params)
        if not isinstance(body, dict):
            return StockPage([], page, False)
        rows = body.get("hits")
        found = [parse(kind, r) for r in rows] if isinstance(rows, list) else []
        total = as_int(body.get("totalHits")) or 0
        return StockPage([i for i in found if i is not None], page, page * PAGE_SIZE < total)

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if not item_id.isdigit():
            return None
        body = await get_json(http, self._url(kind), params={"key": self._key, "id": item_id})
        rows = body.get("hits") if isinstance(body, dict) else None
        return parse(kind, rows[0]) if isinstance(rows, list) and rows else None

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Pixabay asks for nothing when a file is used."""


def parse(kind: Kind, row: object) -> StockItem | None:
    if not isinstance(row, dict) or as_int(row.get("id")) is None:
        return None
    page_url = as_str(row.get("pageURL"))
    if page_url is None:
        return None
    if kind == "photo":
        big = as_str(row.get("largeImageURL"))
        if big is None:
            return None
        width, height = as_int(row.get("imageWidth")), as_int(row.get("imageHeight"))
        if width and height and width >= height and width > 1280:
            width, height = 1280, round(height * 1280 / width)
        elif width and height and height > 1280:
            width, height = round(width * 1280 / height), 1280
        file = StockFile(big, "image/jpeg", width, height)
        preview = as_str(row.get("webformatURL")) or as_str(row.get("previewURL"))
        duration = None
    else:
        videos = row.get("videos")
        if not isinstance(videos, dict):
            return None
        pick = next(
            (
                videos[s]
                for s in VIDEO_SIZES
                if isinstance(videos.get(s), dict) and as_str(videos[s].get("url"))
            ),
            None,
        )
        if pick is None:
            return None
        file = StockFile(
            str(pick["url"]),
            "video/mp4",
            as_int(pick.get("width")),
            as_int(pick.get("height")),
            as_int(pick.get("size")),
        )
        preview = as_str(pick.get("thumbnail"))
        seconds = as_int(row.get("duration"))
        duration = None if seconds is None else seconds * 1000
    creator = as_str(row.get("user"))
    tags = as_str(row.get("tags"))
    return StockItem(
        source="pixabay",
        id=str(row["id"]),
        kind=kind,
        title=(tags or f"Pixabay {kind}")[:200],
        preview_url=preview,
        file=file,
        page_url=page_url,
        creator=creator,
        # The API gives no profile address, and we do not make one up.
        creator_url=None,
        licence="pixabay",
        licence_url=LICENCE_URLS["pixabay"],
        credit=credit_line(creator, "Pixabay"),
        credit_required=False,
        duration_ms=duration,
    )
