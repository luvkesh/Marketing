"""A stand-in Graph API for tests of Facebook Page and Instagram publishing, answering as
the official docs show (the connectors' README.md files): ``httpx.MockTransport``. It
checks every call's token, and that publishing calls carry the Page's own token. Never
registered and never used outside tests."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from mos.connectors.oauth import GRAPH

USER_TOKEN = "EAAtwin-user-token"  # noqa: S105 - a test value
PAGE_TOKEN = "EAAtwin-page-token"  # noqa: S105 - a test value
PAGE = "101010"
IG = "17841405822304914"
RUPLOAD = "https://rupload.facebook.com/video-upload/v26.0"


def _missing() -> httpx.Response:
    return httpx.Response(
        400,
        json={"error": {"code": 100, "error_subcode": 33, "message": "does not exist"}},
    )


@dataclass
class MetaTwin:
    # Objects by id: posts, photos, videos, Instagram containers and media.
    objects: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    # Which file links Meta was asked to fetch.
    fetched: list[str] = field(default_factory=list)
    # Instagram: posts used in the moving 24 hours, and its quota.
    quota_usage: int = 0
    quota_total: int = 100
    # How many status checks a container answers IN_PROGRESS for before FINISHED.
    processing_checks: int = 0
    container_status: str | None = None
    # An error answer for the next publishing call, as (HTTP status, Meta code).
    fail_next: tuple[int, int] | None = None
    # The answer to the next call to a path ending so is lost (the call still takes effect).
    lose_on: str | None = None
    next_id: int = 900000

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def _id(self) -> str:
        self.next_id += 1
        return str(self.next_id)

    def live(self, kind: str | None = None) -> list[dict[str, Any]]:
        return [
            o
            for o in self.objects.values()
            if o.get("published") and not o.get("deleted") and (kind is None or o["kind"] == kind)
        ]

    def _now(self) -> str:
        return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        if str(request.url).startswith(RUPLOAD):
            return self._rupload(request, url.path.rsplit("/", 1)[-1])
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        path = url.path.removeprefix(urlsplit(GRAPH).path).strip("/")
        token = q.get("access_token")
        if path == "me/accounts":
            if token != USER_TOKEN:
                return httpx.Response(400, json={"error": {"code": 190}})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": PAGE,
                            "name": "Aertrip",
                            "access_token": PAGE_TOKEN,
                            "instagram_business_account": {"id": IG},
                        }
                    ],
                    "paging": {"cursors": {"after": "x"}},
                },
            )
        if path == PAGE and q.get("fields") == "access_token":
            if token != USER_TOKEN:
                return httpx.Response(400, json={"error": {"code": 190}})
            return httpx.Response(200, json={"access_token": PAGE_TOKEN, "id": PAGE})
        replied = self._comments(request.method, path, token, form)
        if replied is not None:
            return replied
        # Everything else is done with the Page's token.
        if token != PAGE_TOKEN:
            return httpx.Response(400, json={"error": {"code": 190}})
        if request.method != "GET" and self.fail_next is not None:
            status, code = self.fail_next
            self.fail_next = None
            return httpx.Response(status, json={"error": {"code": code}})
        answer = self._route(request.method, path, q, form)
        lost = self.lose_on is not None and path.endswith(self.lose_on)
        if request.method != "GET" and lost and answer.status_code == 200:
            self.lose_on = None
            raise httpx.ReadTimeout("the answer was lost", request=request)
        return answer

    def _comments(
        self, method: str, path: str, token: str | None, form: dict[str, str]
    ) -> httpx.Response | None:
        """Replies to comments: Instagram's ``/{comment}/replies`` (the person's token) and
        a Page's ``/{comment}/comments`` (the Page's token), and reading them back."""
        on, _, edge = path.partition("/")
        mine = self.objects.get(path)
        if method == "GET" and mine is not None and mine["kind"] == "reply":
            return httpx.Response(200, json=self._read(mine))
        if edge not in ("replies", "comments") or on == PAGE:
            return None
        ig = edge == "replies"
        if method == "POST":
            if token != (USER_TOKEN if ig else PAGE_TOKEN):
                return httpx.Response(400, json={"error": {"code": 190}})
            ref = self._id()
            self.objects[ref] = {
                "id": ref,
                "kind": "reply",
                "on": on,
                "text": form["message"],
                "from": {"id": IG if ig else PAGE},
                "timestamp": self._now(),
            }
            return httpx.Response(200, json={"id": ref})
        replies = [
            self._read(o) for o in self.objects.values() if o["kind"] == "reply" and o["on"] == on
        ]
        return httpx.Response(200, json={"data": replies})

    def _route(
        self, method: str, path: str, q: dict[str, str], form: dict[str, str]
    ) -> httpx.Response:
        if method == "POST" and path == f"{PAGE}/feed":
            ref = f"{PAGE}_{self._id()}"
            attached = [
                json.loads(v)["media_fbid"] for k, v in sorted(form.items()) if "attached" in k
            ]
            for photo in attached:
                self.objects[photo]["published"] = True
            self._post(ref, "post", message=form.get("message"), attached=attached)
            return httpx.Response(200, json={"id": ref})
        if method == "POST" and path == f"{PAGE}/photos":
            self.fetched.append(form["url"])
            photo = self._id()
            published = form.get("published", "true") != "false"
            self.objects[photo] = {"id": photo, "kind": "photo", "published": published}
            if not published:
                return httpx.Response(200, json={"id": photo})
            ref = f"{PAGE}_{self._id()}"
            self._post(ref, "post", message=form.get("caption"), attached=[photo])
            return httpx.Response(200, json={"id": photo, "post_id": ref})
        if method == "POST" and path == f"{PAGE}/videos":
            self.fetched.append(form["file_url"])
            video = self._id()
            self._post(video, "video", description=form.get("description"))
            return httpx.Response(200, json={"id": video})
        if method == "POST" and path == f"{PAGE}/video_reels":
            if form.get("upload_phase") == "start":
                video = self._id()
                self.objects[video] = {"id": video, "kind": "reel", "published": False}
                return httpx.Response(
                    200, json={"video_id": video, "upload_url": f"{RUPLOAD}/{video}"}
                )
            video = form["video_id"]
            reel = self.objects[video]
            if form.get("video_state") != "PUBLISHED" or not reel.get("uploaded"):
                return httpx.Response(400, json={"error": {"code": 100}})
            self._post(video, "reel", description=form.get("description"))
            return httpx.Response(200, json={"success": True})
        if method == "GET" and path in (f"{PAGE}/feed", f"{PAGE}/videos"):
            kinds = ("post",) if path.endswith("feed") else ("video", "reel")
            data = [
                {k: o.get(k) for k in ("id", "message", "description", "created_time")}
                for o in reversed(self.live())
                if o["kind"] in kinds
            ]
            return httpx.Response(200, json={"data": data})
        if path == f"{IG}/content_publishing_limit":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "quota_usage": self.quota_usage,
                            "config": {"quota_total": self.quota_total},
                        }
                    ]
                },
            )
        if method == "POST" and path == f"{IG}/media":
            return self._container(form)
        if method == "POST" and path == f"{IG}/media_publish":
            container = self.objects.get(form.get("creation_id", ""))
            if container is None or container.get("status") != "FINISHED":
                return httpx.Response(400, json={"error": {"code": 9007}})
            if self.quota_usage >= self.quota_total:
                return httpx.Response(400, json={"error": {"code": 4}})
            self.quota_usage += 1
            container["status"] = "PUBLISHED"
            media = self._id()
            product = {"REELS": "REELS", "STORIES": "STORY"}.get(container["media_type"], "FEED")
            self._post(media, "ig", caption=container.get("caption"), media_product_type=product)
            return httpx.Response(200, json={"id": media})
        if method == "GET" and path == f"{IG}/media":
            data = [
                {k: o.get(k) for k in ("id", "caption", "timestamp", "media_product_type")}
                for o in reversed(self.live("ig"))
                if o.get("media_product_type") != "STORY"
            ]
            return httpx.Response(200, json={"data": data})
        found = self.objects.get(path)
        if found is None or found.get("deleted"):
            return _missing()
        if method == "GET":
            if q.get("fields") == "status_code":
                return self._status(found)
            return httpx.Response(200, json=self._read(found))
        if method == "DELETE":
            found["deleted"] = True
            return httpx.Response(200, json={"success": True})
        if method == "POST" and found["kind"] in ("post", "video", "reel"):
            for k in ("message", "description"):
                if k in form:
                    found[k] = form[k]
            return httpx.Response(200, json={"success": True})
        return httpx.Response(400, json={"error": {"code": 100}})

    def _post(self, ref: str, kind: str, **fields: Any) -> None:
        self.objects[ref] = {
            **self.objects.get(ref, {}),
            "id": ref,
            "kind": kind,
            "published": True,
            "created_time": self._now(),
            "timestamp": self._now(),
            **{k: v for k, v in fields.items() if v is not None},
        }

    def _read(self, o: dict[str, Any]) -> dict[str, Any]:
        if o["kind"] == "reply":
            return {
                "id": o["id"],
                "text": o["text"],
                "message": o["text"],
                "from": o["from"],
                "timestamp": o["timestamp"],
                "created_time": o["timestamp"],
            }
        if o["kind"] == "ig":
            return {
                "id": o["id"],
                "permalink": f"https://www.instagram.com/p/{o['id']}/",
                "owner": {"id": IG},
                "media_product_type": o.get("media_product_type"),
                "timestamp": o["timestamp"],
            }
        body: dict[str, Any] = {"id": o["id"], "from": {"id": PAGE, "name": "Aertrip"}}
        if o["kind"] == "post":
            body["permalink_url"] = f"https://www.facebook.com/{o['id']}"
            if o.get("message") is not None:
                body["message"] = o["message"]
        else:
            body["permalink_url"] = f"/{PAGE}/videos/{o['id']}/"
            body["status"] = {"video_status": "ready"}
            if o.get("description") is not None:
                body["description"] = o["description"]
        return body

    def _container(self, form: dict[str, str]) -> httpx.Response:
        url = form.get("image_url") or form.get("video_url")
        if not url and form.get("media_type") != "CAROUSEL":
            return httpx.Response(400, json={"error": {"code": 100}})
        container = self._id()
        kind = form.get("media_type", "IMAGE")
        if kind == "CAROUSEL":
            children = form["children"].split(",")
            if not all(self.objects.get(c, {}).get("carousel_item") for c in children):
                return httpx.Response(400, json={"error": {"code": 100}})
        elif url:
            self.fetched.append(url)
        self.objects[container] = {
            "id": container,
            "kind": "container",
            "media_type": kind,
            "caption": form.get("caption"),
            "carousel_item": form.get("is_carousel_item") == "true",
            "status": "IN_PROGRESS",
            "checks": 0,
        }
        return httpx.Response(200, json={"id": container})

    def _status(self, o: dict[str, Any]) -> httpx.Response:
        if o["status"] == "IN_PROGRESS":
            o["checks"] += 1
            if o["checks"] > self.processing_checks:
                o["status"] = self.container_status or "FINISHED"
        return httpx.Response(200, json={"status_code": o["status"], "id": o["id"]})

    def _rupload(self, request: httpx.Request, video: str) -> httpx.Response:
        if request.headers.get("Authorization") != f"OAuth {PAGE_TOKEN}":
            return httpx.Response(400, json={"error": {"code": 190}})
        self.fetched.append(request.headers["file_url"])
        self.objects[video]["uploaded"] = True
        return httpx.Response(200, json={"success": True})
