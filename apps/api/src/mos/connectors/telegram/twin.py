"""A stand-in for the Telegram Bot API for tests, answering as the official docs show
(README.md), through ``httpx.MockTransport``. Never registered and never used outside
tests."""

import json
from dataclasses import dataclass, field

import httpx

BOT_ID = 7012345678
BOT_TOKEN = f"{BOT_ID}:AAtwinTelegramBotToken_0123456789abcd"
CHANNEL_ID = -1001987654321
CHANNEL = "@aertriptwin"


def _error(code: int, description: str, **extra: object) -> httpx.Response:
    return httpx.Response(
        code, json={"ok": False, "error_code": code, "description": description, **extra}
    )


def _ok(result: object) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": result})


@dataclass
class TelegramTwin:
    messages: dict[int, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status_code: int | None = None
    bot_rights: dict[str, object] = field(
        default_factory=lambda: {"status": "administrator", "can_post_messages": True}
    )
    chat_type: str = "channel"
    next_id: int = 100

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def _chat(self) -> dict[str, object]:
        return {
            "id": CHANNEL_ID,
            "type": self.chat_type,
            "title": "Aertrip",
            "username": "aertriptwin",
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code == 429:
            return _error(429, "Too Many Requests: retry after 7", parameters={"retry_after": 7})
        if self.status_code is not None:
            return _error(self.status_code, "simulated")
        prefix = f"/bot{BOT_TOKEN}/"
        if not request.url.path.startswith(prefix):
            return _error(401, "Unauthorized")
        method = request.url.path[len(prefix) :].lower()
        params = json.loads(request.content or b"{}")
        if method == "getme":
            return _ok({"id": BOT_ID, "is_bot": True, "first_name": "Twin", "username": "twin_bot"})
        if params.get("chat_id") not in {CHANNEL, CHANNEL_ID}:
            return _error(400, "Bad Request: chat not found")
        if method == "getchat":
            return _ok(self._chat())
        if method == "getchatmember":
            return _ok({"user": {"id": params.get("user_id")}, **self.bot_rights})
        if method == "sendmessage":
            self.next_id += 1
            self.messages[self.next_id] = params["text"]
            return _ok(
                {
                    "message_id": self.next_id,
                    "chat": self._chat(),
                    "date": 0,
                    "text": params["text"],
                }
            )
        message_id = params.get("message_id")
        if message_id not in self.messages:
            return _error(400, "Bad Request: message to edit not found")
        if method == "editmessagetext":
            self.messages[message_id] = params["text"]
            return _ok(
                {"message_id": message_id, "chat": self._chat(), "date": 0, "text": params["text"]}
            )
        if method == "deletemessage":
            del self.messages[message_id]
            return _ok(True)
        return _error(404, "Not Found")
