"""A stand-in for Viber's Channels Post API for tests, answering as the official docs show
(README.md), through ``httpx.MockTransport``. Never registered and never used outside
tests."""

import json
from dataclasses import dataclass, field

import httpx

TOKEN = "twinviber-channeltoken-onlyfortests"  # noqa: S105 - a test value
CHANNEL_ID = "pa:75346594275468546724"
SUPER_ADMIN = "01234567890A="
HOOK = "https://app.example.org/hooks/viber"


@dataclass
class ViberTwin:
    posts: dict[int, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    webhook: str | None = None
    status: int | None = None
    members: list[dict[str, str]] = field(
        default_factory=lambda: [
            {"id": "admin9=", "name": "Admin", "role": "admin"},
            {"id": SUPER_ADMIN, "name": "Owner", "role": "superadmin"},
        ]
    )
    next_token: int = 5741311803571721087

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        if self.status is not None:
            return httpx.Response(200, json={"status": self.status, "status_message": "simulated"})
        if body.get("auth_token") != TOKEN:
            return httpx.Response(200, json={"status": 2, "status_message": "invalidAuthToken"})
        method = request.url.path.rsplit("/", 1)[1]
        if method == "get_account_info":
            return httpx.Response(
                200,
                json={
                    "status": 0,
                    "status_message": "ok",
                    "Id": CHANNEL_ID,
                    "chat_hostname": "Aertrip",
                    "members": self.members,
                },
            )
        if method == "set_webhook":
            if not str(body.get("url", "")).startswith("https://"):
                return httpx.Response(200, json={"status": 1, "status_message": "invalidUrl"})
            self.webhook = body["url"]
            return httpx.Response(200, json={"status": 0, "status_message": "ok"})
        if method == "post":
            if self.webhook is None:
                return httpx.Response(200, json={"status": 10, "status_message": "webhookNotSet"})
            if (
                body.get("from") != SUPER_ADMIN
                or body.get("type") != "text"
                or not body.get("text")
            ):
                return httpx.Response(200, json={"status": 4, "status_message": "missingData"})
            self.next_token += 1
            self.posts[self.next_token] = body["text"]
            return httpx.Response(
                200, json={"status": 0, "status_message": "ok", "message_token": self.next_token}
            )
        return httpx.Response(404)
