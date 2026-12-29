"""Calls to Meta's Graph API, shared by the Meta connectors.

GET, POST and DELETE calls at the pinned Graph API version (``mos.connectors.oauth.GRAPH``) with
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
# Of those, a permission the sign-in lacks (code 10, and 200 to 299): the account may still
# do what it was allowed, so a read that only needs more (comments before App Review) can
# say why it can't read instead of asking for a new sign-in.
PERMISSION_CODES = {10}
# The guide gives no fixed wait; platform limits use a rolling one-hour window.
DEFAULT_WAIT_SECONDS = 15 * 60
# Most result pages read when following ``after`` cursors.
MAX_PAGES = 20
# Meta's host for video uploads (Reels, resumable uploads).
RUPLOAD = "https://rupload.facebook.com/"


class PermissionRefusedError(AuthExpiredError):
    """Meta refused a call for a permission the sign-in lacks (``code``). Still an
    ``AuthExpiredError``, so every caller that does not look for it asks for a new sign-in,
    as before."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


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


def _missing(response: httpx.Response) -> bool:
    """Meta's answer for an object it does not have (code 100, subcode 33)."""
    try:
        error = response.json().get("error", {})
        return int(error.get("code")) == 100 and int(error.get("error_subcode")) == 33
    except (ValueError, AttributeError, TypeError):
        return False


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
    if code in PERMISSION_CODES or 200 <= code <= 299:
        raise PermissionRefusedError(f"Meta refused this sign-in ({what}: code {code})", code)
    if code in SIGN_IN_CODES:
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

    async def find(
        self,
        path: str,
        token: SecretStr,
        params: Mapping[str, str],
        what: str,
        prove: TokenProver | None = None,
    ) -> Any | None:
        """A GET for one object that answers None when Meta says it does not exist (HTTP
        404, or code 100 with subcode 33: "does not exist, cannot be loaded due to missing
        permissions, or does not support this operation"), as after a delete."""
        query = {**params, "access_token": token.get_secret_value()}
        if prove is not None:
            query["appsecret_proof"] = prove(token).get_secret_value()
        try:
            response = await self.http.get(
                f"{GRAPH}/{path}", params=query, headers={"Accept": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        if response.status_code == 404 or _missing(response):
            return None
        raise_for(response, self.product, what)
        return response.json()

    async def send(
        self,
        method: str,
        path: str,
        token: SecretStr,
        data: Mapping[str, str],
        what: str,
        prove: TokenProver | None = None,
    ) -> Any:
        """A POST (form fields) or DELETE: the publishing calls. A call that may have reached
        Meta and got no answer raises ``TransientError``, which the connector worker records
        as an unknown outcome (never retried blindly)."""
        query = {"access_token": token.get_secret_value()}
        if prove is not None:
            query["appsecret_proof"] = prove(token).get_secret_value()
        try:
            response = await self.http.request(
                method,
                f"{GRAPH}/{path}",
                params=query,
                data=dict(data) if data else None,
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        raise_for(response, self.product, what)
        try:
            return response.json()
        except ValueError:
            raise TransientError(f"{self.product} answered something unreadable ({what})") from None

    async def upload_from(self, url: str, token: SecretStr, file_url: str, what: str) -> Any:
        """Hands Meta's upload host a link to fetch a video from (``file_url`` header, with
        ``Authorization: OAuth <token>``), as the Reels and resumable upload guides show."""
        if not url.startswith(RUPLOAD):
            raise PermanentError(f"Meta named an unexpected upload address ({what})")
        try:
            response = await self.http.post(
                url,
                headers={
                    "Authorization": f"OAuth {token.get_secret_value()}",
                    "file_url": file_url,
                    "Accept": "application/json",
                },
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
