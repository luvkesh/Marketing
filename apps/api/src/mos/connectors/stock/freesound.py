"""Freesound sound effects (API v2; docs read 2026-12-20, see README.md).

Token authentication (``token`` parameter) reads search and sound details, and the
previews; the original files need OAuth2 for each listener, so the kept file is the
high-quality MP3 preview (about 128 kbit/s). Only CC0 and Attribution sounds are asked
for. Freesound's API terms allow free use only for non-commercial purposes: turn it on
(``MOS_STOCK_FREESOUND_KEY``) only once Freesound has agreed to commercial use.
"""

from typing import Final

import httpx

from mos.connectors.stock import (
    LICENCE_URLS,
    PAGE_SIZE,
    Kind,
    Licence,
    StockFile,
    StockItem,
    StockPage,
    as_int,
    as_str,
    get_json,
)

API: Final = "https://freesound.org/apiv2"
FIELDS: Final = "id,name,username,license,duration,previews,url"
FILTER: Final = 'license:("Attribution" OR "Creative Commons 0")'


def licence_of(value: object) -> Licence | None:
    """Freesound names a licence ("Attribution", "Creative Commons 0") or links it."""
    text = str(value or "").strip().lower()
    if text in {"creative commons 0", "cc0"} or "publicdomain/zero" in text:
        return "cc0"
    if text == "attribution" or "/licenses/by/" in text:
        return "cc-by"
    return None


class Freesound:
    name = "freesound"
    label = "Freesound"
    kinds: tuple[Kind, ...] = ("sound",)
    home_url = "https://freesound.org"
    file_hosts: tuple[str, ...] = ("freesound.org",)

    def __init__(self, key: str) -> None:
        self._token = key

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        if kind != "sound":
            return StockPage([], page, False)
        body = await get_json(
            http,
            f"{API}/search/",
            params={
                "query": query,
                "filter": FILTER,
                "fields": FIELDS,
                "page": page,
                "page_size": PAGE_SIZE,
                "token": self._token,
            },
        )
        if not isinstance(body, dict):
            return StockPage([], page, False)
        rows = body.get("results")
        found = [parse(r) for r in rows] if isinstance(rows, list) else []
        return StockPage([i for i in found if i is not None], page, bool(body.get("next")))

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if kind != "sound" or not item_id.isdigit():
            return None
        body = await get_json(
            http, f"{API}/sounds/{item_id}/", params={"fields": FIELDS, "token": self._token}
        )
        return parse(body)

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Freesound asks for nothing; the creator is credited under the sound's licence."""


def parse(row: object) -> StockItem | None:
    if not isinstance(row, dict) or as_int(row.get("id")) is None:
        return None
    licence = licence_of(row.get("license"))
    previews = row.get("previews")
    page_url = as_str(row.get("url"))
    if licence is None or not isinstance(previews, dict) or page_url is None:
        return None
    mp3 = as_str(previews.get("preview-hq-mp3")) or as_str(previews.get("preview-lq-mp3"))
    if mp3 is None:
        return None
    creator = as_str(row.get("username"))
    title = as_str(row.get("name")) or "Freesound sound"
    seconds = row.get("duration")
    duration = (
        round(float(seconds) * 1000)
        if isinstance(seconds, int | float) and not isinstance(seconds, bool)
        else None
    )
    short = "CC BY" if licence == "cc-by" else "CC0"
    credit = f'"{title}" by {creator}' if creator else f'"{title}"'
    return StockItem(
        source="freesound",
        id=str(row["id"]),
        kind="sound",
        title=title[:200],
        preview_url=mp3,
        file=StockFile(mp3, "audio/mpeg"),
        page_url=page_url,
        creator=creator,
        creator_url=None,
        licence=licence,
        licence_url=LICENCE_URLS[licence],
        credit=f"{credit}, {short} (Freesound)",
        credit_required=licence == "cc-by",
        duration_ms=duration,
    )
