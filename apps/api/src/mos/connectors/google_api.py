"""Calls to Google's REST APIs, shared by the Google connectors (GA4, Search Console).

Bearer access token per call (the connector worker opens it for that call; connectors never
see a refresh token), JSON in and out, and Google's error answers mapped to the connector
error types. Error messages never contain the token.
"""

from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import SecretStr

from mos.connectors.sdk import AuthExpiredError, PermanentError, RateLimitedError, TransientError


def _headers(token: SecretStr) -> dict[str, str]:
    return {"Authorization": f"Bearer {token.get_secret_value()}", "Accept": "application/json"}


def raise_for(response: httpx.Response, product: str, what: str, retry_seconds: float) -> None:
    status = response.status_code
    if status in (200, 204):
        return
    try:
        error = response.json().get("error", {})
        reason = str(error.get("status") or status)
    except (ValueError, AttributeError):
        reason = str(status)
    if status == 401:
        raise AuthExpiredError(f"Google no longer accepts this sign-in ({what})")
    if status == 403:
        # Access to the property was removed, or the API is off for the client's project:
        # either way a person has to act, so the account is flagged for reconnection.
        raise AuthExpiredError(f"Google refused access ({what}: {reason})")
    if status == 429:
        retry = response.headers.get("Retry-After", "")
        raise RateLimitedError(float(retry) if retry.isdigit() else retry_seconds)
    if status >= 500:
        raise TransientError(f"{product} is unavailable ({what}: {status})")
    raise PermanentError(f"{product} refused the request ({what}: {reason})")


class GoogleApi:
    def __init__(
        self, product: str, http: httpx.AsyncClient | None = None, retry_seconds: float = 60.0
    ) -> None:
        self.product = product
        self.retry_seconds = retry_seconds
        self._http = http

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=30.0, follow_redirects=False)
        return self._http

    async def get(
        self, url: str, token: SecretStr, params: Mapping[str, str] | None, what: str
    ) -> Any:
        try:
            response = await self.http.get(url, params=params, headers=_headers(token))
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        raise_for(response, self.product, what, self.retry_seconds)
        return response.json()

    async def post(self, url: str, token: SecretStr, body: Mapping[str, Any], what: str) -> Any:
        try:
            response = await self.http.post(url, json=body, headers=_headers(token))
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        raise_for(response, self.product, what, self.retry_seconds)
        return response.json()

    async def put(self, url: str, token: SecretStr, what: str) -> None:
        """A PUT with no body whose answer is empty when it succeeds (sitemaps.submit)."""
        try:
            response = await self.http.put(url, headers=_headers(token))
        except httpx.HTTPError as exc:
            raise TransientError(f"{self.product} could not be reached") from exc
        raise_for(response, self.product, what, self.retry_seconds)
