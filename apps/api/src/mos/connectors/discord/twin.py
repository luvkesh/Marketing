"""A stand-in for Discord's webhook API for tests, answering as the official docs show
(README.md), through ``httpx.MockTransport``. Never registered and never used outside
tests."""

import json
from dataclasses import dataclass, field

import httpx

GUILD_ID = "613425648685547541"
CHANNEL_ID = "697138785317814292"
WEBHOOK_ID = "1233463756160503859"
WEBHOOK_TOKEN = "twin-discord-webhook-token-0123456789abcdef"  # noqa: S105 - a test value
WEBHOOK_URL = f"https://discord.com/api/webhooks/{WEBHOOK_ID}/{WEBHOOK_TOKEN}"


@dataclass
class DiscordTwin:
    messages: dict[str, dict[str, object]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status_code: int | None = None
    next_id: int = 1300000000000000000

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code == 429:
            return httpx.Response(
                429,
                json={
                    "message": "You are being rate limited.",
                    "retry_after": 1.5,
                    "global": False,
                },
            )
        if self.status_code is not None:
            return httpx.Response(self.status_code, json={"message": "simulated", "code": 0})
        base = f"/api/v10/webhooks/{WEBHOOK_ID}/{WEBHOOK_TOKEN}"
        path, method = request.url.path, request.method
        if not path.startswith(base):
            return httpx.Response(404, json={"message": "Unknown Webhook", "code": 10015})
        tail = path[len(base) :]
        if tail == "" and method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": WEBHOOK_ID,
                    "type": 1,
                    "guild_id": GUILD_ID,
                    "channel_id": CHANNEL_ID,
                    "name": "AutoGrow X",
                },
            )
        if tail == "" and method == "POST":
            body = json.loads(request.content)
            if request.url.params.get("wait") != "true":
                return httpx.Response(204)
            if not body.get("content"):
                return httpx.Response(
                    400, json={"message": "Cannot send an empty message", "code": 50006}
                )
            self.next_id += 1
            ref = str(self.next_id)
            self.messages[ref] = {
                "id": ref,
                "channel_id": CHANNEL_ID,
                "content": body["content"],
                "allowed_mentions": body.get("allowed_mentions"),
                "webhook_id": WEBHOOK_ID,
            }
            return httpx.Response(200, json=self.messages[ref])
        if tail.startswith("/messages/"):
            ref = tail.rsplit("/", 1)[1]
            if ref not in self.messages:
                return httpx.Response(404, json={"message": "Unknown Message", "code": 10008})
            if method == "GET":
                return httpx.Response(200, json=self.messages[ref])
            if method == "PATCH":
                self.messages[ref]["content"] = json.loads(request.content)["content"]
                return httpx.Response(200, json=self.messages[ref])
            if method == "DELETE":
                del self.messages[ref]
                return httpx.Response(204)
        return httpx.Response(405, json={"message": "405: Method Not Allowed", "code": 0})
