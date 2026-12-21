"""A stand-in Mastodon server for tests, answering as the official docs show
(README.md): ``httpx.MockTransport`` behind ``PublicHost``, with a resolver that gives a
public address. Never registered and never used outside tests."""

import html
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from mos.connectors.public_host import PublicHost

HOST = "social.example.org"
ACCESS_TOKEN = "twin-mastodon-token-0123456789"  # noqa: S105 - a test value
ACCOUNT_ID = "109000000000000001"
# A public address (documentation range addresses are not public, so a real one is used;
# nothing connects to it: the transport answers).
ADDRESS = "93.184.215.14"


@dataclass
class MastodonTwin:
    statuses: dict[str, dict[str, object]] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status_code: int | None = None
    next_id: int = 110000000000000000

    async def resolve(self, host: str, port: int) -> list[str]:
        return [ADDRESS]

    def host(self) -> PublicHost:
        return PublicHost(
            httpx.AsyncClient(transport=httpx.MockTransport(self.handle)), self.resolve
        )

    def _status(self, ref: str) -> dict[str, object]:
        return self.statuses[ref]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code is not None:
            return httpx.Response(self.status_code, json={"error": "simulated"})
        if request.headers.get("Host") != HOST or request.url.host != ADDRESS:
            return httpx.Response(421, json={"error": "wrong host"})
        if request.headers.get("Authorization") != f"Bearer {ACCESS_TOKEN}":
            return httpx.Response(401, json={"error": "The access token is invalid"})
        path, method = request.url.path, request.method
        if path == "/api/v1/accounts/verify_credentials" and method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": ACCOUNT_ID,
                    "username": "brand",
                    "acct": "brand",
                    "display_name": "Brand",
                },
            )
        if path == "/api/v1/statuses" and method == "POST":
            key = request.headers.get("Idempotency-Key", "")
            if key and key in self.keys:
                return httpx.Response(200, json=self._status(self.keys[key]))
            form = dict(httpx.QueryParams(request.content.decode()))
            if not form.get("status"):
                return httpx.Response(422, json={"error": "Validation failed: Text can't be blank"})
            self.next_id += 1
            ref = str(self.next_id)
            self.statuses[ref] = {
                "id": ref,
                "created_at": datetime.now(UTC).isoformat(),
                # Mastodon answers with the text as HTML; the twin only escapes it.
                "content": html.escape(form["status"]),
                "visibility": form.get("visibility"),
                "url": f"https://{HOST}/@brand/{ref}",
                "account": {"id": ACCOUNT_ID},
            }
            if key:
                self.keys[key] = ref
            return httpx.Response(200, json=self.statuses[ref])
        if path.startswith("/api/v1/statuses/"):
            ref = path.rsplit("/", 1)[1]
            if ref not in self.statuses:
                return httpx.Response(404, json={"error": "Record not found"})
            if method == "GET":
                return httpx.Response(200, json=self._status(ref))
            if method == "DELETE":
                return httpx.Response(200, json=self.statuses.pop(ref))
        return httpx.Response(404, content=json.dumps({"error": "not found"}).encode())
