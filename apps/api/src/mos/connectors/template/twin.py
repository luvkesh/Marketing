"""The template platform's twin: an ``httpx`` transport that answers as the platform would.

Every connector ships a twin with the documented response shapes, so its tests, the
conformance kit and end-to-end runs never reach the platform. A real connector's twin
answers with the shapes from the official documentation (recorded fixtures), including its
errors: an expired sign-in, a rate limit with Retry-After, an outage.
"""

import json
from collections.abc import Mapping
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx

ACCESS_TOKEN = "twin-access-token"  # noqa: S105 - the twin's own made-up token


class TemplateTwin:
    """Daily sessions per account. ``sessions`` maps a day to its count; a day mapped to
    None is "not processed yet"; a day left out is not in the answer. ``fail`` makes the
    next answers an error status (with ``retry_after`` for 429)."""

    def __init__(
        self,
        sessions: Mapping[date, int | None] | None = None,
        *,
        default: int | None = 100,
    ) -> None:
        self.sessions = dict(sessions or {})
        self.default = default
        self.fail: int | None = None
        self.retry_after: str | None = None
        self.calls: list[str] = []

    def _days(self, start: date, end: date) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        day = start
        while day <= end:
            if day in self.sessions or not self.sessions:
                value = self.sessions.get(day, self.default)
                rows.append({"date": day.isoformat(), "sessions": value})
            day += timedelta(days=1)
        return rows

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if request.headers.get("Authorization") != f"Bearer {ACCESS_TOKEN}":
            return httpx.Response(401, json={"error": "invalid_token"})
        if self.fail is not None:
            headers = {"Retry-After": self.retry_after} if self.retry_after else {}
            return httpx.Response(self.fail, json={"error": "twin failure"}, headers=headers)
        parts = urlsplit(str(request.url)).path.split("/")
        # /v1/accounts/<ref> or /v1/accounts/<ref>/daily
        if len(parts) >= 4 and parts[2] == "accounts":
            if len(parts) == 4:
                return httpx.Response(200, json={"id": parts[3]})
            if parts[4] == "daily":
                query = parse_qs(urlsplit(str(request.url)).query)
                start = date.fromisoformat(query["start"][0])
                end = date.fromisoformat(query["end"][0])
                body = {"account": parts[3], "days": self._days(start, end)}
                return httpx.Response(200, content=json.dumps(body).encode())
        return httpx.Response(404, json={"error": "not found"})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
