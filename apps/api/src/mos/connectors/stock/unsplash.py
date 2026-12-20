"""Unsplash photos (API v1; docs and API guidelines read 2026-12-20, see README.md).

Guidelines followed: results show the image addresses the API returns (``urls``), with
their ``ixid`` kept; a chosen photo is reported to ``links.download_location``; credit
names the photographer and Unsplash, linking both with
``utm_source=<app>&utm_medium=referral``.
"""

from typing import Final
from urllib.parse import urlencode, urlsplit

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

API: Final = "https://api.unsplash.com"
# The widest file kept: Unsplash resizes ``urls.raw`` on its own servers (``w``, ``fm``).
FILE_WIDTH: Final = 2400
UNSPLASH_PER_PAGE: Final = min(PAGE_SIZE, 30)


def with_utm(url: str, app: str) -> str:
    glue = "&" if urlsplit(url).query else "?"
    return f"{url}{glue}{urlencode({'utm_source': app, 'utm_medium': 'referral'})}"


class Unsplash:
    name = "unsplash"
    label = "Unsplash"
    kinds: tuple[Kind, ...] = ("photo",)
    home_url = "https://unsplash.com"
    file_hosts: tuple[str, ...] = ("images.unsplash.com",)

    def __init__(self, key: str, app: str) -> None:
        self._headers = {"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}
        self._app = app

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        if kind != "photo":
            return StockPage([], page, False)
        body = await get_json(
            http,
            f"{API}/search/photos",
            params={
                "query": query,
                "page": page,
                "per_page": UNSPLASH_PER_PAGE,
                "content_filter": "high",
            },
            headers=self._headers,
        )
        if not isinstance(body, dict):
            return StockPage([], page, False)
        rows = body.get("results")
        found = [self.parse(r) for r in rows] if isinstance(rows, list) else []
        pages = as_int(body.get("total_pages")) or 0
        return StockPage([i for i in found if i is not None], page, page < pages)

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if kind != "photo" or not item_id.replace("-", "").replace("_", "").isalnum():
            return None
        return self.parse(await get_json(http, f"{API}/photos/{item_id}", headers=self._headers))

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """The guideline's "trigger a download" (it only counts the download)."""
        where = item.extra.get("download_location")
        if where and where.startswith(f"{API}/"):
            await get_json(http, where, headers=self._headers)

    def parse(self, row: object) -> StockItem | None:
        if not isinstance(row, dict) or as_str(row.get("id")) is None:
            return None
        urls, links = row.get("urls"), row.get("links")
        if not isinstance(urls, dict) or not isinstance(links, dict):
            return None
        raw, page_url = as_str(urls.get("raw")), as_str(links.get("html"))
        if raw is None or page_url is None:
            return None
        user = row.get("user") if isinstance(row.get("user"), dict) else {}
        assert isinstance(user, dict)  # noqa: S101
        user_links = user.get("links") if isinstance(user.get("links"), dict) else {}
        assert isinstance(user_links, dict)  # noqa: S101
        creator = as_str(user.get("name"))
        profile = as_str(user_links.get("html"))
        width, height = as_int(row.get("width")), as_int(row.get("height"))
        if width and height and width > FILE_WIDTH:
            height, width = round(height * FILE_WIDTH / width), FILE_WIDTH
        glue = "&" if urlsplit(raw).query else "?"
        file = StockFile(f"{raw}{glue}w={FILE_WIDTH}&fm=jpg&q=85", "image/jpeg", width, height)
        extra: dict[str, str] = {}
        download = as_str(links.get("download_location"))
        if download is not None:
            extra["download_location"] = download
        title = as_str(row.get("alt_description")) or as_str(row.get("description"))
        return StockItem(
            source="unsplash",
            id=str(row["id"]),
            kind="photo",
            title=(title or "Unsplash photo")[:200],
            preview_url=as_str(urls.get("small")) or as_str(urls.get("thumb")),
            file=file,
            page_url=with_utm(page_url, self._app),
            creator=creator,
            creator_url=with_utm(profile, self._app) if profile else None,
            licence="unsplash",
            licence_url=LICENCE_URLS["unsplash"],
            credit=f"Photo by {credit_line(creator, 'Unsplash')}"
            if creator
            else "Photo on Unsplash",
            credit_required=True,
            extra=extra,
        )
