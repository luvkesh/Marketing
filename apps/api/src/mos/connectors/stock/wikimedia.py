"""Wikimedia Commons photos and sounds (MediaWiki Action API; read 2026-12-20, see
README.md).

A search runs ``generator=search`` over the File namespace (6) and reads each file's
``imageinfo`` with its ``extmetadata`` (licence, author). Commons holds works under many
licences, and the API cannot filter on them, so files are filtered here: CC0, public
domain and CC BY are kept; share-alike, non-commercial, no-derivatives, non-free and
unknown ones are left out. Commons asks every client for a User-Agent that names it and a
way to reach its operator.
"""

import html
import re
from collections.abc import Mapping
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

API: Final = "https://commons.wikimedia.org/w/api.php"
PREVIEW_WIDTH: Final = 640
FILE_WIDTH: Final = 2400
FILTERS: Final[dict[Kind, str]] = {"photo": "filetype:bitmap", "sound": "filetype:audio"}
PHOTO_TYPES: Final = frozenset({"image/jpeg", "image/png"})
AUDIO_TYPES: Final = {
    "audio/mpeg": "audio/mpeg",
    "audio/ogg": "audio/ogg",
    "application/ogg": "audio/ogg",
    "audio/wav": "audio/wav",
    "audio/x-wav": "audio/wav",
    "audio/flac": "audio/flac",
    "audio/x-flac": "audio/flac",
}
_BY = re.compile(r"^cc-by-\d+(\.\d+)?$")
_TAGS = re.compile(r"<[^>]*>")
META: Final = "LicenseShortName|License|LicenseUrl|Artist|NonFree|ObjectName|ImageDescription"


def licence_of(meta: Mapping[str, object]) -> Licence | None:
    def value(key: str) -> str:
        entry = meta.get(key)
        got = entry.get("value") if isinstance(entry, dict) else None
        return str(got).strip().lower() if got is not None else ""

    if value("NonFree") in {"true", "1"}:
        return None
    code = value("License")
    if code == "cc0":
        return "cc0"
    if code in {"pd", "public domain"} or code.startswith("pd-"):
        return "pdm"
    if _BY.match(code):
        return "cc-by"
    return None


def plain(value: object) -> str | None:
    """Commons' HTML author and title fields as one plain line."""
    if not isinstance(value, dict) or not isinstance(value.get("value"), str):
        return None
    return as_str(html.unescape(_TAGS.sub(" ", str(value["value"]))))


class Wikimedia:
    name = "wikimedia"
    label = "Wikimedia Commons"
    kinds: tuple[Kind, ...] = ("photo", "sound")
    home_url = "https://commons.wikimedia.org"
    file_hosts: tuple[str, ...] = ("upload.wikimedia.org",)

    def __init__(self, contact: str) -> None:
        # "MyTool/1.0 (contact)" per the Wikimedia User-Agent policy.
        self._headers = {"User-Agent": f"AutoGrowX-StockSearch/1.0 ({contact})"}

    def _params(self, kind: Kind, width: int) -> dict[str, str | int]:
        return {
            "action": "query",
            "format": "json",
            "formatversion": 2,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiextmetadatafilter": META,
            **({"iiurlwidth": width} if kind == "photo" else {}),
        }

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        if kind not in self.kinds:
            return StockPage([], page, False)
        params = self._params(kind, PREVIEW_WIDTH) | {
            "generator": "search",
            "gsrnamespace": 6,
            "gsrsearch": f"{query} {FILTERS[kind]}",
            "gsrlimit": PAGE_SIZE,
            "gsroffset": (page - 1) * PAGE_SIZE,
        }
        body = await get_json(http, API, params=params, headers=self._headers)
        if not isinstance(body, dict):
            return StockPage([], page, False)
        query_part = body.get("query")
        pages = query_part.get("pages") if isinstance(query_part, dict) else None
        rows = sorted(
            (p for p in pages if isinstance(p, dict)) if isinstance(pages, list) else [],
            key=lambda p: as_int(p.get("index")) or 0,
        )
        found = [parse(kind, r) for r in rows]
        return StockPage(
            [i for i in found if i is not None], page, isinstance(body.get("continue"), dict)
        )

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if kind not in self.kinds or not item_id.isdigit():
            return None
        params = self._params(kind, FILE_WIDTH) | {"pageids": item_id}
        body = await get_json(http, API, params=params, headers=self._headers)
        query_part = body.get("query") if isinstance(body, dict) else None
        pages = query_part.get("pages") if isinstance(query_part, dict) else None
        if not isinstance(pages, list) or not pages:
            return None
        return parse(kind, pages[0], file_from_thumb=True)

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Commons asks for nothing; the author is credited under the file's licence."""


def parse(kind: Kind, row: dict[str, object], *, file_from_thumb: bool = False) -> StockItem | None:
    info_list = row.get("imageinfo")
    pageid = as_int(row.get("pageid"))
    if not isinstance(info_list, list) or not info_list or pageid is None:
        return None
    info = info_list[0]
    if not isinstance(info, dict) or not isinstance(info.get("extmetadata"), dict):
        return None
    meta: dict[str, object] = info["extmetadata"]
    licence = licence_of(meta)
    url, page_url = as_str(info.get("url")), as_str(info.get("descriptionurl"))
    raw_mime = str(info.get("mime", "")).lower()
    if licence is None or url is None or page_url is None:
        return None
    if kind == "photo":
        if raw_mime not in PHOTO_TYPES:
            return None
        thumb = as_str(info.get("thumburl"))
        file_url = thumb if file_from_thumb and thumb else url
        width = as_int(info.get("thumbwidth")) if file_from_thumb and thumb else None
        height = as_int(info.get("thumbheight")) if file_from_thumb and thumb else None
        file = StockFile(
            file_url,
            raw_mime,
            width or as_int(info.get("width")),
            height or as_int(info.get("height")),
        )
        preview = thumb
        duration = None
    else:
        mime = AUDIO_TYPES.get(raw_mime)
        if mime is None:
            return None
        file = StockFile(url, mime, size_bytes=as_int(info.get("size")))
        preview = url
        seconds = info.get("duration")
        duration = (
            round(float(seconds) * 1000)
            if isinstance(seconds, int | float) and not isinstance(seconds, bool)
            else None
        )
    title = plain(meta.get("ObjectName")) or str(row.get("title", "")).removeprefix("File:")
    creator = plain(meta.get("Artist"))
    short = plain(meta.get("LicenseShortName")) or ("CC0" if licence == "cc0" else "Public domain")
    licence_url = plain(meta.get("LicenseUrl")) or LICENCE_URLS[licence]
    credit = f'"{title}" by {creator}' if creator else f'"{title}"'
    return StockItem(
        source="wikimedia",
        id=str(pageid),
        kind=kind,
        title=(title or "Wikimedia Commons file")[:200],
        preview_url=preview,
        file=file,
        page_url=page_url,
        creator=creator,
        creator_url=None,
        licence=licence,
        licence_url=licence_url,
        credit=f"{credit}, {short} (Wikimedia Commons)",
        credit_required=licence == "cc-by",
        duration_ms=duration,
    )
