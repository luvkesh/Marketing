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


# Email from the provider's userinfo endpoint when the access token has none (WorkOS AuthKit).

_SECRET = "s" * 32


def _token(**claims: Any) -> str:
    import time as _time

    import jwt

    now = int(_time.time())
    base = {
        "iss": "https://idp.example",
        "aud": "api",
        "sub": "user_1",
        "iat": now,
        "exp": now + 300,
    }
    return jwt.encode({**base, **claims}, _SECRET, algorithm="HS256")


def _verifier(lookup: auth.EmailLookup | None) -> auth.TokenVerifier:
    return auth.TokenVerifier(
        issuer="https://idp.example",
        audience="api",
        key_resolver=lambda _t: _SECRET,
        algorithms=("HS256",),
        email_lookup=lookup,
    )


def test_email_comes_from_userinfo_when_the_token_has_none() -> None:
    calls: list[str] = []

    def lookup(token: str, subject: str) -> str | None:
        calls.append(subject)
        return "Person@Example.com"

    claims = _verifier(lookup).verify(_token())
    assert claims.email == "person@example.com"
    assert calls == ["user_1"]


def test_token_email_wins_and_userinfo_is_not_called() -> None:
    def lookup(token: str, subject: str) -> str | None:
        raise AssertionError("not called")

    assert _verifier(lookup).verify(_token(email="a@b.co")).email == "a@b.co"


def test_still_refused_without_any_email() -> None:
    from mos.core.errors import ProblemError

    with pytest.raises(ProblemError):
        _verifier(lambda _t, _s: None).verify(_token())


def test_userinfo_must_be_about_the_same_subject_and_is_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = iter(
        [
            _Response({"userinfo_endpoint": "https://idp.example/oauth2/userinfo"}),
            _Response({"sub": "someone_else", "email": "x@y.co"}),
            _Response({"sub": "user_1", "email": "me@y.co"}),
        ]
    )
    seen: list[str] = []

    def fake_get(url: str, **kwargs: Any) -> _Response:
        seen.append(url)
        return next(answers)

    monkeypatch.setattr(httpx, "get", fake_get)
    lookup = auth._userinfo_email("https://idp.example")
    assert lookup("tok", "user_1") is None  # another subject's answer is not trusted
    assert lookup("tok", "user_1") == "me@y.co"
    assert lookup("tok", "user_1") == "me@y.co"  # remembered: no further call
    assert seen == [
        "https://idp.example/.well-known/openid-configuration",
        "https://idp.example/oauth2/userinfo",
        "https://idp.example/oauth2/userinfo",
    ]
