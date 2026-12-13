"""Calls to Meta's Graph API, shared by the Meta connectors.

Read-only GET calls at the pinned Graph API version (``mos.connectors.oauth.GRAPH``) with
the access token as the ``access_token`` parameter, as Meta's references show it, and
Meta's error answers mapped to the connector error types by their documented codes
(error-handling and rate-limiting guides, read 2026-12-13). Error messages carry only the
code, never Meta's message or the token.
"""

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from pydantic import SecretStr

from mos.connectors.oauth import GRAPH
from mos.connectors.sdk import (
    AuthExpiredError,
    PermanentError,
    RateLimitedError,
    TokenProver,
    TransientError,
)

DOCS = (
    "https://developers.facebook.com/docs/graph-api/guides/error-handling",
    "https://developers.facebook.com/docs/graph-api/overview/rate-limiting",
    "https://developers.facebook.com/docs/graph-api/results",
    "https://developers.facebook.com/docs/graph-api/securing-requests",
)
# Wait and retry: unknown, service, application limit, temporarily blocked.
RETRY_CODES = {1, 2, 341, 368}
# Throttling: app, user, Pages (user token), custom, Pages (Page token), Instagram.
THROTTLE_CODES = {4, 17, 32, 613, 80001, 80002}
# A person must sign in again: expired or invalid token, missing or removed permission.
SIGN_IN_CODES = {3, 10, 102, 190}
# The guide gives no fixed wait; platform limits use a rolling one-hour window.
DEFAULT_WAIT_SECONDS = 15 * 60
# Most result pages read when following ``after`` cursors.
MAX_PAGES = 20


def _regain_seconds(response: httpx.Response) -> float:
    """The longest ``estimated_time_to_regain_access`` (minutes) in the business use case
    usage header, when Meta sends one."""
    header = response.headers.get("X-Business-Use-Case-Usage")
    if not header:
        return DEFAULT_WAIT_SECONDS
    try:
        usage = json.loads(header)
        minutes = [
            float(entry.get("estimated_time_to_regain_access") or 0)
            for entries in usage.values()
            for entry in entries
            if isinstance(entry, dict)
        ]
    except (ValueError, AttributeError, TypeError):
        return DEFAULT_WAIT_SECONDS
    longest = max(minutes, default=0.0)
    return longest * 60 if longest > 0 else DEFAULT_WAIT_SECONDS


def raise_for(response: httpx.Response, product: str, what: str) -> None:
    status = response.status_code
    if status == 200:
        return
    try:
        error = response.json().get("error", {})
        code = int(error.get("code"))
    except (ValueError, AttributeError, TypeError):
        code = 0
    if code in THROTTLE_CODES:
        raise RateLimitedError(_regain_seconds(response))
    if status >= 500 or code in RETRY_CODES:
        raise TransientError(f"{product} is unavailable ({what}: {status}, code {code})")
    if code in SIGN_IN_CODES or 200 <= code <= 299:
        raise AuthExpiredError(f"Meta refused this sign-in ({what}: code {code})")
    raise PermanentError(f"{product} refused the request ({what}: {status}, code {code})")


class GraphApi:
    def __init__(self, product: str, http: httpx.AsyncClient | None = None) -> None:
        self.product = product
        self._http = http

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        return self._http

    async def get(
        self,
        path: str,
        token: SecretStr,
        params: Mapping[str, str],
        what: str,
        prove: TokenProver | None = None,
    ) -> Any:
        query = {**params, "access_token": token.get_secret_value()}
        if prove is not None:
            # "add the result as an appsecret_proof parameter to each call you make"
            query["appsecret_proof"] = prove(token).get_secret_value()
        try:
            response = await self.http.get(
                f"{GRAPH}/{path}", params=query, headers={"Accept": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        raise_for(response, self.product, what)
        return response.json()


def insights_day(end_time: Any) -> date:
    """A daily insights value's ``end_time`` is the end of the day it covers (Page insights:
    the first value of a query is ``since`` plus one), so the day is the date before it."""
    try:
        moment = datetime.fromisoformat(str(end_time).replace("+0000", "+00:00"))
    except ValueError:
        raise PermanentError(f"Meta returned an unreadable end_time: {end_time!r}") from None
    return moment.astimezone(UTC).date() - timedelta(days=1)


def insights_count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PermanentError(f"Meta returned a value that is not a whole count: {value!r}")
    return value
