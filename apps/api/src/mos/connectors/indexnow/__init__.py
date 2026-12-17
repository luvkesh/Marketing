"""IndexNow (backlog 6.9.4): telling search engines that use it about a new page at once.

The protocol (https://www.indexnow.org/documentation and /faq, read 2026-12-17): a site
proves it owns its host with a key, 8 to 128 characters of ``a-z A-Z 0-9 -``, served as a
UTF-8 text file ``/<key>.txt`` at the host's root that holds the key; URLs are sent as JSON
(``host``, ``key``, ``urlList``, up to 10,000) by POST to one participating endpoint, which
shares them with the others. Google does not use IndexNow.

This is the HTTP client only. It is used by a CMS connector's ``website.indexnow_notify``
(the CMS serves the key file), never called from outside the connector boundary, so a
notification is always a gateway-approved execution. Answers: 200 received; 202 received,
key validation pending; 400 bad format; 403 key not valid (key file not found); 422 URLs
not on the host or key does not match; 429 too many requests (the FAQ: wait at least ten
minutes before sending the same URL again).
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

import httpx

from mos.connectors.sdk import (
    ExecutionResult,
    PermanentError,
    RateLimitedError,
    TransientError,
    Verification,
)

# "IndexNow global" in the FAQ's list of participating endpoints.
ENDPOINT: Final = "https://api.indexnow.org/indexnow"
DOCS: Final = ("https://www.indexnow.org/documentation", "https://www.indexnow.org/faq")
KEY: Final = re.compile(r"[A-Za-z0-9-]{8,128}")
MAX_URLS: Final = 10_000
# The FAQ's troubleshooting for 429: wait at least ten minutes.
RATE_LIMIT_WAIT_SECONDS: Final = 600.0
ANSWERS: Final = {
    200: "received",
    202: "received; the key is still being checked",
    400: "the request was not in IndexNow's format",
    403: "the key is not valid: its key file was not found or does not hold it",
    422: "the addresses are not on the site's host, or the key does not match",
}


def check_key(key: str) -> str:
    if not KEY.fullmatch(key):
        raise PermanentError("an IndexNow key is 8 to 128 letters, digits or -")
    return key


def key_file_path(key: str) -> str:
    """Where the site serves its key file (option 1: the host's root)."""
    return f"/{check_key(key)}.txt"


@dataclass(frozen=True)
class Answer:
    status_code: int
    detail: str
    raw: bytes

    @property
    def received(self) -> bool:
        return self.status_code in (200, 202)


def request_body(host: str, key: str, urls: Sequence[str]) -> dict[str, object]:
    if not urls or len(urls) > MAX_URLS:
        raise PermanentError(f"IndexNow takes 1 to {MAX_URLS} addresses at a time")
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or parts.hostname != host:
            raise PermanentError("every address must be on the site's own host")
    return {"host": host, "key": check_key(key), "urlList": list(urls)}


class IndexNowClient:
    def __init__(self, http: httpx.AsyncClient | None = None, endpoint: str = ENDPOINT) -> None:
        self._http = http
        self.endpoint = endpoint

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        return self._http

    async def submit(self, host: str, key: str, urls: Sequence[str]) -> Answer:
        """Send the URLs once. Received (200, 202) and refused (400, 403, 422) are answers;
        429 and server errors are raised for the worker to record."""
        body = request_body(host, key, urls)
        try:
            response = await self.http.post(
                self.endpoint,
                content=json.dumps(body).encode(),
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
        except httpx.HTTPError as exc:
            raise TransientError("IndexNow could not be reached") from exc
        status = response.status_code
        if status == 429:
            raise RateLimitedError(RATE_LIMIT_WAIT_SECONDS)
        if status >= 500:
            raise TransientError(f"IndexNow is unavailable ({status})")
        detail = ANSWERS.get(status, f"IndexNow answered {status}")
        raw = json.dumps({"request": body, "status": status}, sort_keys=True).encode()
        return Answer(status, detail, raw)


def outcome(answer: Answer) -> ExecutionResult:
    """The execution a notification is: succeeded when received, failed when refused."""
    if answer.received:
        return ExecutionResult("succeeded", None, answer.raw)
    return ExecutionResult("failed", None, answer.raw, f"IndexNow: {answer.detail}")


def verification(result: ExecutionResult) -> Verification:
    """Received is all IndexNow can say: whether a search engine crawls the page is its own
    decision."""
    try:
        status = int(json.loads(result.raw)["status"])
    except (ValueError, KeyError, TypeError):
        return Verification(False, "IndexNow's answer was not kept")
    if status in (200, 202):
        return Verification(True, f"IndexNow {ANSWERS[status]}")
    return Verification(False, f"IndexNow answered {status}")
