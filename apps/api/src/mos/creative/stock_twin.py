"""A stand-in for the free stock libraries' APIs and file hosts, shaped after their
documentation (see mos/connectors/stock/README.md), served through httpx.MockTransport.

Tests use it, and local and CI runs turn it on with ``MOS_STOCK_TWIN`` (refused in
staging and production) so the Free libraries page works without reaching any library.
Its answers name the libraries' real hosts, so previews in a browser do not load."""

import io
import json
import struct
from collections.abc import Callable
from typing import Any

import httpx
from PIL import Image

from mos.creative.stock import StockKeys
from mos.model_gateway.providers.fake_media import tiny_mp4


def jpeg(width: int = 64, height: int = 48) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 120, 40)).save(out, "JPEG")
    return out.getvalue()


def wav(seconds: float = 2.0, rate: int = 8000) -> bytes:
    data = b"\x00\x00" * int(rate * seconds)
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data"
    body += struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 64


def pexels_photo(pid: int = 2014422) -> dict[str, Any]:
    return {
        "id": pid,
        "width": 3024,
        "height": 3024,
        "url": f"https://www.pexels.com/photo/brown-rocks-during-golden-hour-{pid}/",
        "photographer": "Joey Farina",
        "photographer_url": "https://www.pexels.com/@joey",
        "photographer_id": 680589,
        "avg_color": "#978E82",
        "src": {
            "original": f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg",
            "medium": f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?h=350",
            "small": f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?h=130",
        },
        "liked": False,
        "alt": "Brown Rocks During Golden Hour",
    }


def pexels_video(vid: int = 2499611) -> dict[str, Any]:
    return {
        "id": vid,
        "width": 1080,
        "height": 1920,
        "url": f"https://www.pexels.com/video/{vid}/",
        "image": f"https://images.pexels.com/videos/{vid}/free-video-{vid}.jpg",
        "duration": 22,
        "user": {"id": 680589, "name": "Joey Farina", "url": "https://www.pexels.com/@joey"},
        "video_files": [
            {
                "id": 1,
                "quality": "hd",
                "file_type": "video/mp4",
                "width": 1080,
                "height": 1920,
                "link": f"https://videos.pexels.com/video-files/{vid}/hd_1080_1920.mp4",
            },
            {
                "id": 2,
                "quality": "sd",
                "file_type": "video/mp4",
                "width": 540,
                "height": 960,
                "link": f"https://videos.pexels.com/video-files/{vid}/sd_540_960.mp4",
            },
            {
                "id": 3,
                "quality": "hls",
                "file_type": "video/m3u8",
                "width": None,
                "height": None,
                "link": "https://player.vimeo.com/x.m3u8",
            },
        ],
    }


def unsplash_photo(pid: str = "LBI7cgq3pbM") -> dict[str, Any]:
    return {
        "id": pid,
        "width": 5245,
        "height": 3497,
        "description": "A man drinking a coffee.",
        "alt_description": "man drinking coffee by a window",
        "urls": {
            "raw": f"https://images.unsplash.com/photo-{pid}?ixid=abc",
            "full": f"https://images.unsplash.com/photo-{pid}?ixid=abc&q=85",
            "regular": f"https://images.unsplash.com/photo-{pid}?ixid=abc&w=1080",
            "small": f"https://images.unsplash.com/photo-{pid}?ixid=abc&w=400",
            "thumb": f"https://images.unsplash.com/photo-{pid}?ixid=abc&w=200",
        },
        "links": {
            "self": f"https://api.unsplash.com/photos/{pid}",
            "html": f"https://unsplash.com/photos/{pid}",
            "download": f"https://unsplash.com/photos/{pid}/download",
            "download_location": f"https://api.unsplash.com/photos/{pid}/download?ixid=abc",
        },
        "user": {
            "name": "Gilbert Kane",
            "username": "poorkane",
            "links": {"html": "https://unsplash.com/@poorkane"},
        },
    }


def pixabay_hit(hid: int = 195893, kind: str = "photo") -> dict[str, Any]:
    base = {
        "id": hid,
        "pageURL": f"https://pixabay.com/en/blossom-bloom-flower-{hid}/",
        "tags": "blossom, bloom, flower",
        "user_id": 48777,
        "user": "Josch13",
    }
    if kind == "photo":
        return base | {
            "type": "photo",
            "previewURL": f"https://cdn.pixabay.com/photo/{hid}_150.jpg",
            "webformatURL": f"https://pixabay.com/get/{hid}_640.jpg",
            "largeImageURL": f"https://pixabay.com/get/{hid}_1280.jpg",
            "imageWidth": 4000,
            "imageHeight": 2250,
        }
    return base | {
        "type": "film",
        "duration": 12,
        "videos": {
            "large": {"url": "", "width": 0, "height": 0, "size": 0, "thumbnail": ""},
            "medium": {
                "url": f"https://cdn.pixabay.com/video/{hid}/medium.mp4",
                "width": 1920,
                "height": 1080,
                "size": 6615235,
                "thumbnail": f"https://cdn.pixabay.com/video/{hid}/medium.jpg",
            },
        },
    }


def coverr_video(vid: str = "b3VWnc1TeL") -> dict[str, Any]:
    return {
        "id": vid,
        "title": "Ocean waves at sunset",
        "description": "Waves",
        "poster": f"https://cdn.coverr.co/videos/{vid}/poster.jpg",
        "thumbnail": f"https://cdn.coverr.co/videos/{vid}/thumb.jpg",
        "is_vertical": False,
        "duration": 15.5,
        "aspect_ratio": "16:9",
        "max_width": 2048,
        "max_height": 1152,
        "urls": {
            "mp4": f"https://storage.coverr.co/videos/{vid}?token=t",
            "mp4_preview": f"https://storage.coverr.co/videos/{vid}/preview?token=t",
            "mp4_download": f"https://storage.coverr.co/videos/{vid}/download?token=t",
        },
    }


def openverse_row(rid: str, kind: str = "photo", licence: str = "by") -> dict[str, Any]:
    if kind == "photo":
        return {
            "id": rid,
            "title": "Tea garden",
            "url": f"https://live.staticflickr.com/1/{rid}.jpg",
            "creator": "Asha",
            "creator_url": "https://www.flickr.com/photos/asha",
            "license": licence,
            "license_version": "2.0",
            "license_url": f"https://creativecommons.org/licenses/{licence}/2.0/",
            "provider": "flickr",
            "source": "flickr",
            "filetype": "jpg",
            "width": 1024,
            "height": 768,
            "thumbnail": f"https://api.openverse.org/v1/images/{rid}/thumb/",
            "foreign_landing_url": f"https://www.flickr.com/photos/asha/{rid}",
        }
    return {
        "id": rid,
        "title": "Rain on a tin roof",
        "url": f"https://cdn.freesound.org/previews/1/{rid}.mp3",
        "creator": "rainman",
        "creator_url": "https://freesound.org/people/rainman/",
        "license": licence,
        "license_version": "4.0",
        "license_url": f"https://creativecommons.org/licenses/{licence}/4.0/",
        "provider": "freesound",
        "source": "freesound",
        "filetype": "mp3",
        "duration": 4200,
        "foreign_landing_url": f"https://freesound.org/s/{rid}/",
    }


def commons_page(
    pageid: int, licence: str = "cc-by-4.0", mime: str = "image/jpeg"
) -> dict[str, Any]:
    audio = mime.startswith("audio") or mime == "application/ogg"
    name = f"File:Thing {pageid}.{'ogg' if audio else 'jpg'}"
    info: dict[str, Any] = {
        "url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/Thing_{pageid}.jpg",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/{name.replace(' ', '_')}",
        "size": 123456,
        "width": 4000,
        "height": 3000,
        "mime": mime,
        "extmetadata": {
            "License": {"value": licence},
            "LicenseShortName": {"value": licence.upper().replace("-", " ", 2)},
            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"},
            "Artist": {
                "value": '<a href="//commons.wikimedia.org/wiki/User:Ravi">Ravi &amp; Co</a>'
            },
            "ObjectName": {"value": f"Thing {pageid}"},
        },
    }
    if not audio:
        info |= {
            "thumburl": f"https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Thing_{pageid}.jpg/640px.jpg",
            "thumbwidth": 640,
            "thumbheight": 480,
        }
    return {"pageid": pageid, "ns": 6, "title": name, "index": pageid % 7, "imageinfo": [info]}


def freesound_sound(sid: int = 1234, licence: str = "Attribution") -> dict[str, Any]:
    return {
        "id": sid,
        "name": "Door creak",
        "username": "foley_guy",
        "license": licence,
        "duration": 2.5,
        "url": f"https://freesound.org/people/foley_guy/sounds/{sid}/",
        "previews": {
            "preview-hq-mp3": f"https://cdn.freesound.org/previews/1/{sid}-hq.mp3",
            "preview-lq-mp3": f"https://cdn.freesound.org/previews/1/{sid}-lq.mp3",
        },
    }


Handler = Callable[[httpx.Request], httpx.Response]


class StockWorld:
    """Answers like the libraries; ``seen`` lists every request; ``override`` lets a test
    answer one host differently (rate limits, outages, odd files)."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.override: dict[str, Handler] = {}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        host, path = request.url.host, request.url.path
        if host in self.override:
            return self.override[host](request)
        params = request.url.params
        if host == "api.pexels.com":
            if request.headers.get("Authorization") != "pexels-key":
                return httpx.Response(401)
            if path == "/v1/search":
                return _json({"photos": [pexels_photo(), pexels_photo(2)], "next_page": "x"})
            if path == "/v1/videos/search":
                return _json({"videos": [pexels_video()]})
            if path.startswith("/v1/photos/"):
                return _json(pexels_photo(int(path.rsplit("/", 1)[1])))
            if path.startswith("/v1/videos/videos/"):
                return _json(pexels_video(int(path.rsplit("/", 1)[1])))
        if host == "api.unsplash.com":
            if path == "/search/photos":
                return _json({"total": 2, "total_pages": 1, "results": [unsplash_photo()]})
            if path.endswith("/download"):
                return _json({"url": "https://image.unsplash.com/x"})
            if path.startswith("/photos/"):
                return _json(unsplash_photo(path.rsplit("/", 1)[1]))
        if host == "pixabay.com" and path.startswith("/api"):
            kind = "video" if path.startswith("/api/videos") else "photo"
            if "id" in params:
                return _json(
                    {"total": 1, "totalHits": 1, "hits": [pixabay_hit(int(params["id"]), kind)]}
                )
            return _json({"total": 1, "totalHits": 1, "hits": [pixabay_hit(kind=kind)]})
        if host == "api.coverr.co":
            if path == "/videos":
                return _json({"page": 0, "pages": 3, "total": 50, "hits": [coverr_video()]})
            if path.startswith("/videos/"):
                return _json(coverr_video(path.rsplit("/", 1)[1]))
        if host == "api.openverse.org":
            kind = "photo" if "/images/" in path else "sound"
            if path in {"/v1/images/", "/v1/audio/"}:
                rows = [
                    openverse_row("a1", kind),
                    openverse_row("a2", kind, "by-sa"),
                    openverse_row("a3", kind, "cc0"),
                ]
                return _json({"result_count": 3, "page_count": 1, "page": 1, "results": rows})
            rid = path.strip("/").rsplit("/", 1)[1]
            return _json(openverse_row(rid, kind, "cc0" if rid == "a3" else "by"))
        if host == "commons.wikimedia.org":
            if "gsrsearch" in params:
                audio = "filetype:audio" in params["gsrsearch"]
                mime = "audio/ogg" if audio else "image/jpeg"
                pages = [
                    commons_page(11, "cc-by-4.0", mime),
                    commons_page(12, "cc-by-sa-4.0", mime),
                    commons_page(13, "pd", mime),
                ]
                return _json({"continue": {"gsroffset": 20}, "query": {"pages": pages}})
            pid = int(params["pageids"])
            return _json({"query": {"pages": [commons_page(pid)]}})
        if host == "freesound.org" and path.startswith("/apiv2/"):
            if params.get("token") != "freesound-key":
                return httpx.Response(401)
            if path == "/apiv2/search/":
                rows = [freesound_sound(), freesound_sound(5, "Attribution NonCommercial")]
                return _json({"count": 2, "next": None, "results": rows})
            return _json(freesound_sound(int(path.strip("/").rsplit("/", 1)[1])))
        # File hosts.
        if host in {"images.pexels.com", "images.unsplash.com", "live.staticflickr.com"}:
            return httpx.Response(200, content=jpeg())
        if host == "pixabay.com" and path.startswith("/get/"):
            return httpx.Response(200, content=jpeg())
        if host == "upload.wikimedia.org":
            return httpx.Response(200, content=jpeg())
        if host in {"videos.pexels.com", "cdn.pixabay.com", "storage.coverr.co"}:
            return httpx.Response(200, content=tiny_mp4(1920, 1080, 5))
        if host == "cdn.freesound.org":
            return httpx.Response(200, content=MP3)
        return httpx.Response(404)


def _json(body: object) -> httpx.Response:
    return httpx.Response(
        200, content=json.dumps(body), headers={"content-type": "application/json"}
    )


# Keys the twin accepts (it refuses others, as the libraries would).
TWIN_KEYS = StockKeys(
    pexels="pexels-key",
    unsplash="unsplash-key",
    pixabay="pixabay-key",
    coverr="coverr-key",
    freesound="freesound-key",
)
