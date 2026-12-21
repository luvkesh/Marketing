"""A stand-in for LINE's Messaging API for tests, answering as the official reference
shows (README.md), through ``httpx.MockTransport``. Never registered and never used outside
tests."""

import json
from dataclasses import dataclass, field

import httpx

TOKEN = "twinLINEchannelAccessToken" * 5
USER_ID = "U4af4980629a1b2c3d4e5f60718293a4b"


@dataclass
class LineTwin:
    broadcasts: dict[str, str] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status_code: int | None = None
    message: str = "simulated"
    next_id: int = 0

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code is not None:
            return httpx.Response(self.status_code, json={"message": self.message})
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"message": "Authentication failed"})
        if request.url.path == "/v2/bot/info" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "userId": USER_ID,
                    "basicId": "@216ru...",
                    "displayName": "Aertrip",
                    "chatMode": "bot",
                    "markAsReadMode": "auto",
                },
            )
        if request.url.path == "/v2/bot/message/broadcast" and request.method == "POST":
            key = request.headers.get("x-line-retry-key", "")
            if key in self.keys:
                return httpx.Response(
                    409,
                    headers={"x-line-accepted-request-id": self.keys[key]},
                    json={"message": "The retry key is already accepted"},
                )
            messages = json.loads(request.content)["messages"]
            if not messages or messages[0].get("type") != "text":
                return httpx.Response(400, json={"message": "The request body has errors"})
            self.next_id += 1
            request_id = f"twin-request-{self.next_id}"
            self.broadcasts[request_id] = messages[0]["text"]
            if key:
                self.keys[key] = request_id
            return httpx.Response(200, headers={"x-line-request-id": request_id}, json={})
        return httpx.Response(404, json={"message": "Not found"})
