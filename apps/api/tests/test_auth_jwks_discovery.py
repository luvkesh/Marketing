"""The API finds the provider's signing keys through OpenID discovery (WorkOS AuthKit
serves them at /oauth2/jwks), and falls back to /.well-known/jwks.json."""

from typing import Any

import httpx
import pytest

from mos.iam import auth


class _Response:
    def __init__(self, body: Any, status: int = 200) -> None:
        self._body = body
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "bad",
                request=httpx.Request("GET", "https://x"),
                response=httpx.Response(self.status_code),
            )

    def json(self) -> Any:
        return self._body


def test_jwks_uri_comes_from_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_get(url: str, **kwargs: Any) -> _Response:
        seen["url"] = url
        seen["agent"] = kwargs["headers"]["User-Agent"]
        return _Response({"jwks_uri": "https://idp.example/oauth2/jwks"})

    monkeypatch.setattr(httpx, "get", fake_get)
    assert auth._discover_jwks_url("https://idp.example/") == "https://idp.example/oauth2/jwks"
    assert seen["url"] == "https://idp.example/.well-known/openid-configuration"
    assert seen["agent"] == "mos-api"


@pytest.mark.parametrize(
    "response",
    [_Response({}, 404), _Response({"jwks_uri": "http://insecure/jwks"}), _Response({"other": 1})],
)
def test_falls_back_to_well_known_jwks(
    monkeypatch: pytest.MonkeyPatch, response: _Response
) -> None:
    monkeypatch.setattr(httpx, "get", lambda url, **kwargs: response)
    assert (
        auth._discover_jwks_url("https://idp.example")
        == "https://idp.example/.well-known/jwks.json"
    )


def test_unreachable_discovery_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(url: str, **kwargs: Any) -> _Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "get", boom)
    assert (
        auth._discover_jwks_url("https://idp.example")
        == "https://idp.example/.well-known/jwks.json"
    )
