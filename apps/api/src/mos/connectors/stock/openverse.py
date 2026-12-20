"""Openverse openly licensed photos and sounds (API v1; read 2026-12-20, see README.md).

Openverse indexes works held elsewhere (Flickr, Wikimedia Commons, Jamendo, Freesound,
ccMixter and more). It is asked only for licences we accept (``license=cc0,pdm,by``), and
a result whose file is on a host we do not fetch from is left out, since it could not be
kept. Anonymous use is allowed at up to 20 results a page (a key raises the limits).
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
    host_allowed,
)

API: Final = "https://api.openverse.org/v1"
ACCEPTED: Final[dict[str, Licence]] = {"cc0": "cc0", "pdm": "pdm", "by": "cc-by"}
IMAGE_TYPES: Final = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}
AUDIO_TYPES: Final = {
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "wav": "audio/wav",
    "flac": "audio/flac",
}
FILE_HOSTS: Final = (
    "upload.wikimedia.org",
    "staticflickr.com",
    "freesound.org",
    "jamendo.com",
    "ccmixter.org",
)


class Openverse:
    name = "openverse"
    label = "Openverse"
    kinds: tuple[Kind, ...] = ("photo", "sound")
    home_url = "https://openverse.org"
    file_hosts: tuple[str, ...] = FILE_HOSTS

    def __init__(self, token: str | None = None) -> None:
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}

    @staticmethod
    def _path(kind: Kind) -> str:
        return "images" if kind == "photo" else "audio"

    async def search(self, http: httpx.AsyncClient, query: str, kind: Kind, page: int) -> StockPage:
        if kind not in self.kinds:
            return StockPage([], page, False)
        body = await get_json(
            http,
            f"{API}/{self._path(kind)}/",
            params={
                "q": query,
                "license": ",".join(ACCEPTED),
                "page": page,
                "page_size": PAGE_SIZE,
                "mature": "false",
            },
            headers=self._headers,
        )
        if not isinstance(body, dict):
            return StockPage([], page, False)
        rows = body.get("results")
        found = [parse(kind, r) for r in rows] if isinstance(rows, list) else []
        pages = as_int(body.get("page_count")) or 0
        return StockPage([i for i in found if i is not None], page, page < pages)

    async def get(self, http: httpx.AsyncClient, kind: Kind, item_id: str) -> StockItem | None:
        if kind not in self.kinds or not item_id.replace("-", "").isalnum():
            return None
        body = await get_json(http, f"{API}/{self._path(kind)}/{item_id}/", headers=self._headers)
        return parse(kind, body)

    async def chosen(self, http: httpx.AsyncClient, item: StockItem) -> None:
        """Openverse asks for nothing; the creator is credited under the work's licence."""


def parse(kind: Kind, row: object) -> StockItem | None:
    if not isinstance(row, dict) or as_str(row.get("id")) is None:
        return None
    licence = ACCEPTED.get(str(row.get("license", "")).lower())
    url, page_url = as_str(row.get("url")), as_str(row.get("foreign_landing_url"))
    if licence is None or url is None or page_url is None or not host_allowed(url, FILE_HOSTS):
        return None
    types = IMAGE_TYPES if kind == "photo" else AUDIO_TYPES
    ext = str(row.get("filetype") or url.rsplit(".", 1)[-1]).lower()
    mime = types.get(ext)
    if mime is None:
        return None
    creator = as_str(row.get("creator"))
    provider = as_str(row.get("source")) or as_str(row.get("provider"))
    version = as_str(row.get("license_version"))
    licence_url = as_str(row.get("license_url")) or LICENCE_URLS[licence]
    title = as_str(row.get("title")) or f"Openverse {kind}"
    library = f"{provider} via Openverse" if provider else "Openverse"
    credit = f'"{title}" by {creator}' if creator else f'"{title}"'
    if licence == "cc-by":
        credit += f", CC BY {version}" if version else ", CC BY"
    elif licence == "cc0":
        credit += ", CC0"
    return StockItem(
        source="openverse",
        id=str(row["id"]),
        kind=kind,
        title=title[:200],
        preview_url=as_str(row.get("thumbnail")) if kind == "photo" else url,
        file=StockFile(url, mime, as_int(row.get("width")), as_int(row.get("height"))),
        page_url=page_url,
        creator=creator,
        creator_url=as_str(row.get("creator_url")),
        licence=licence,
        licence_url=licence_url,
        credit=f"{credit} ({library})" if licence == "cc-by" else credit,
        credit_required=licence == "cc-by",
        duration_ms=as_int(row.get("duration")) if kind == "sound" else None,
    )
