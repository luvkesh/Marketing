"""Pexels photos and videos (API v1; docs read 2026-12-20, see README.md)."""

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

API: Final = "https://api.pexels.com/v1"
# The smallest video file at least this wide is kept (Full HD where there is one).
VIDEO_WIDTH: Final = 1920


class Pexels:
    name = "pexels"
    label = "Pexels"
    kinds: tuple[Kind, ...] = ("photo", "video")
    home_url = "https://www.pexels.com"
    file_hosts: tuple[str, ...] = ("images.pexels.com", "videos.pexels.com")

    def __init__(self, key: str) -> None:
        self._headers = {"Authorization": key}

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        url = f"{API}/search" if kind == "photo" else f"{API}/videos/search"
        body = await get_json(
            http,
            url,
            params={"query": query, "page": page, "per_page": PAGE_SIZE},
            headers=self._headers,
        )
        if not isinstance(body, dict):
            return StockPage([], page, False)
        key = "photos" if kind == "photo" else "videos"
        rows = body.get(key)
        found = [parse(kind, r) for r in rows] if isinstance(rows, list) else []
        items = [i for i in found if i is not None]
        return StockPage(items, page, isinstance(body.get("next_page"), str))

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if not item_id.isdigit():
            return None
        url = f"{API}/photos/{item_id}" if kind == "photo" else f"{API}/videos/videos/{item_id}"
        body = await get_json(http, url, headers=self._headers)
        return parse(kind, body)

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Pexels asks for nothing when a file is used."""


def _video_file(files: object) -> StockFile | None:
    if not isinstance(files, list):
        return None
    mp4 = [
        f
        for f in files
        if isinstance(f, dict)
        and f.get("file_type") == "video/mp4"
        and isinstance(f.get("link"), str)
        and as_int(f.get("width")) is not None
    ]
    if not mp4:
        return None
    wide = [f for f in mp4 if (as_int(f["width"]) or 0) >= VIDEO_WIDTH]
    pick = (
        min(wide, key=lambda f: as_int(f["width"]) or 0)
        if wide
        else max(mp4, key=lambda f: as_int(f["width"]) or 0)
    )
    return StockFile(
        str(pick["link"]), "video/mp4", as_int(pick.get("width")), as_int(pick.get("height"))
    )


def parse(kind: Kind, row: object) -> StockItem | None:
    if not isinstance(row, dict) or as_int(row.get("id")) is None:
        return None
    page_url = as_str(row.get("url"))
    if page_url is None:
        return None
    if kind == "photo":
        src = row.get("src")
        if not isinstance(src, dict) or not isinstance(src.get("original"), str):
            return None
        creator, creator_url = as_str(row.get("photographer")), as_str(row.get("photographer_url"))
        preview = as_str(src.get("medium")) or as_str(src.get("small"))
        file = StockFile(
            str(src["original"]), "image/jpeg", as_int(row.get("width")), as_int(row.get("height"))
        )
        title = as_str(row.get("alt")) or "Pexels photo"
        duration = None
    else:
        video = _video_file(row.get("video_files"))
        if video is None:
            return None
        user = row.get("user") if isinstance(row.get("user"), dict) else {}
        assert isinstance(user, dict)  # noqa: S101
        creator, creator_url = as_str(user.get("name")), as_str(user.get("url"))
        preview = as_str(row.get("image"))
        file = video
        title = "Pexels video"
        seconds = as_int(row.get("duration"))
        duration = None if seconds is None else seconds * 1000
    return StockItem(
        source="pexels",
        id=str(row["id"]),
        kind=kind,
        title=title[:200],
        preview_url=preview,
        file=file,
        page_url=page_url,
        creator=creator,
        creator_url=creator_url,
        licence="pexels",
        licence_url=LICENCE_URLS["pexels"],
        credit=credit_line(creator, "Pexels"),
        credit_required=False,
        duration_ms=duration,
    )
