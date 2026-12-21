"""A stand-in for Bluesky's XRPC API for tests, answering as the lexicons and docs show
(README.md), through ``httpx.MockTransport``. Never registered and never used outside
tests."""

import json
from dataclasses import dataclass, field

import httpx

HANDLE = "aertrip-twin.bsky.social"
DID = "did:plc:u5cwb2mwiv2bfq53cjufe6yn"
APP_PASSWORD = "abcd-efgh-ijkl-mnop"  # noqa: S105 - a test value
COLLECTION = "app.bsky.feed.post"


def _error(status: int, name: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": name, "message": message})


@dataclass
class BlueskyTwin:
    records: dict[str, dict[str, object]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status_code: int | None = None
    sessions: int = 0

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code == 429:
            return httpx.Response(
                429,
                headers={"ratelimit-reset": "0"},
                json={"error": "RateLimitExceeded", "message": "Rate Limit Exceeded"},
            )
        if self.status_code is not None:
            return _error(self.status_code, "Simulated", "simulated")
        method = request.url.path.removeprefix("/xrpc/")
        if method == "com.atproto.server.createSession":
            body = json.loads(request.content)
            if body.get("identifier") not in {HANDLE, DID} or body.get("password") != APP_PASSWORD:
                return _error(401, "AuthenticationRequired", "Invalid identifier or password")
            self.sessions += 1
            return httpx.Response(
                200,
                json={
                    "accessJwt": f"twin-access-{self.sessions}",
                    "refreshJwt": f"twin-refresh-{self.sessions}",
                    "handle": HANDLE,
                    "did": DID,
                },
            )
        if method == "com.atproto.repo.getRecord":
            p = request.url.params
            if p.get("repo") != DID or p.get("collection") != COLLECTION:
                return _error(400, "InvalidRequest", "Could not locate record")
            record = self.records.get(p.get("rkey", ""))
            if record is None:
                return _error(400, "RecordNotFound", "Could not locate record")
            return httpx.Response(
                200,
                json={
                    "uri": f"at://{DID}/{COLLECTION}/{p['rkey']}",
                    "cid": "bafy",
                    "value": record,
                },
            )
        if not request.headers.get("authorization", "").startswith("Bearer twin-access-"):
            return _error(401, "AuthenticationRequired", "Authentication Required")
        body = json.loads(request.content)
        if body.get("repo") != DID or body.get("collection") != COLLECTION:
            return _error(400, "InvalidRequest", "wrong repo or collection")
        rkey = str(body.get("rkey", ""))
        if method == "com.atproto.repo.createRecord":
            if rkey in self.records:
                return _error(400, "InvalidRequest", "Record already exists")
            record = body["record"]
            if not record.get("text") or not record.get("createdAt"):
                return _error(400, "InvalidRequest", "Record/text must be set")
            self.records[rkey] = record
            return httpx.Response(
                200, json={"uri": f"at://{DID}/{COLLECTION}/{rkey}", "cid": "bafy"}
            )
        if method == "com.atproto.repo.deleteRecord":
            self.records.pop(rkey, None)
            return httpx.Response(200, json={})
        return _error(501, "MethodNotImplemented", "Method Not Implemented")
