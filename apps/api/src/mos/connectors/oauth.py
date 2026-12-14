"""OAuth 2.0 sign-in with a platform: authorization URL, code exchange, refresh, revoke.

Providers are described from their official documentation (links and review date on each
``OAuthProvider``). The authorization-code flow always uses PKCE (S256) and a single-use
``state``. Token responses become a ``Grant`` whose tokens are ``SecretStr``; errors never
carry a token. Storing the grant is the vault's job (mos.vault), which this layer cannot
reach: connectors only ever see an access token handed to them for one call.
"""

import base64
import hashlib
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from pydantic import SecretStr

from mos.connectors.sdk import AuthExpiredError, PermanentError, TransientError
from mos.core.config import Settings

GOOGLE_DOCS = (
    "https://developers.google.com/identity/protocols/oauth2/web-server",
    "https://developers.google.com/identity/protocols/oauth2/native-app",
)


@dataclass(frozen=True)
class OAuthProvider:
    key: str
    name: str
    authorize_url: str
    token_url: str
    revoke_url: str | None
    # Extra authorization parameters the provider needs (e.g. Google's offline access).
    authorize_params: Mapping[str, str] = field(default_factory=dict)
    docs: tuple[str, ...] = ()
    docs_reviewed_on: date | None = None


GOOGLE = OAuthProvider(
    key="google",
    name="Google",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",  # noqa: S106 - an endpoint, not a secret
    revoke_url="https://oauth2.googleapis.com/revoke",
    # offline: a refresh token, so syncs run without the person. consent: Google returns a
    # refresh token only when consent is shown, and each sign-in is stored on its own.
    authorize_params={"access_type": "offline", "prompt": "consent"},
    docs=GOOGLE_DOCS,
    docs_reviewed_on=date(2026, 12, 13),
)

PROVIDERS: dict[str, OAuthProvider] = {GOOGLE.key: GOOGLE}


@dataclass(frozen=True)
class OAuthApp:
    """The client this deployment registered with the provider."""

    client_id: str
    client_secret: SecretStr
    redirect_uri: str


def configured_apps(settings: Settings) -> dict[str, OAuthApp]:
    """Providers whose client is configured. The redirect must be HTTPS when hosted."""
    hosted = settings.environment in {"staging", "production"}
    if hosted and not settings.oauth_redirect_url.startswith("https://"):
        raise ValueError("MOS_OAUTH_REDIRECT_URL must be an https URL in staging and production")
    apps: dict[str, OAuthApp] = {}
    if settings.google_oauth_client_id and settings.google_oauth_client_secret:
        apps[GOOGLE.key] = OAuthApp(
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret,
            settings.oauth_redirect_url,
        )
    return apps


@dataclass(frozen=True)
class Grant:
    """What the token endpoint issued."""

    access_token: SecretStr
    refresh_token: SecretStr | None
    expires_at: datetime | None
    scopes: tuple[str, ...]
    token_type: str = "Bearer"  # noqa: S105 - the OAuth token type name, not a secret


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_code_verifier() -> str:
    # 64 characters from the unreserved set [A-Za-z0-9_-]; PKCE allows 43 to 128.
    return secrets.token_urlsafe(48)


def code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def state_hash(state: str) -> str:
    """What is stored: the state itself only ever travels through the browser."""
    return hashlib.sha256(state.encode()).hexdigest()


def authorization_url(
    provider: OAuthProvider,
    app: OAuthApp,
    scopes: tuple[str, ...],
    *,
    state: str,
    code_verifier: str,
) -> str:
    params = {
        "client_id": app.client_id,
        "redirect_uri": app.redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "state": state,
        "code_challenge": code_challenge(code_verifier),
        "code_challenge_method": "S256",
        **provider.authorize_params,
    }
    return f"{provider.authorize_url}?{urlencode(params, quote_via=quote)}"


def _grant(answer: Mapping[str, Any], requested: tuple[str, ...], now: datetime) -> Grant:
    access = answer.get("access_token")
    if not isinstance(access, str) or not access:
        raise PermanentError("the token endpoint returned no access token")
    token_type = str(answer.get("token_type") or "Bearer")
    if token_type.lower() != "bearer":
        raise PermanentError(f"unsupported token type {token_type!r}")
    refresh = answer.get("refresh_token")
    expires_in = answer.get("expires_in")
    expires_at = (
        now + timedelta(seconds=int(expires_in))
        if isinstance(expires_in, int | str) and str(expires_in).isdigit()
        else None
    )
    # RFC 6749 §5.1: no scope in the answer means the requested scope was granted.
    scope = answer.get("scope")
    scopes = tuple(str(scope).split()) if scope else requested
    return Grant(
        SecretStr(access),
        SecretStr(refresh) if isinstance(refresh, str) and refresh else None,
        expires_at,
        scopes,
        "Bearer",
    )


async def _token_call(
    http: httpx.AsyncClient, provider: OAuthProvider, form: dict[str, str]
) -> Mapping[str, Any]:
    try:
        response = await http.post(
            provider.token_url,
            data=form,
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise TransientError(f"{provider.name} sign-in could not be reached") from exc
    try:
        answer = response.json()
    except ValueError:
        answer = {}
    if not isinstance(answer, dict):
        answer = {}
    if response.status_code >= 500 or response.status_code == 429:
        raise TransientError(f"{provider.name} sign-in is unavailable ({response.status_code})")
    if response.status_code != 200:
        error = str(answer.get("error") or response.status_code)[:60]
        if error == "invalid_grant":
            raise AuthExpiredError(f"{provider.name} no longer accepts this sign-in")
        raise PermanentError(f"{provider.name} refused the sign-in ({error})")
    return answer


async def exchange_code(
    http: httpx.AsyncClient,
    provider: OAuthProvider,
    app: OAuthApp,
    *,
    code: str,
    code_verifier: str,
    requested: tuple[str, ...],
    now: datetime,
) -> Grant:
    answer = await _token_call(
        http,
        provider,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": app.redirect_uri,
            "client_id": app.client_id,
            "client_secret": app.client_secret.get_secret_value(),
            "code_verifier": code_verifier,
        },
    )
    return _grant(answer, requested, now)


async def refresh(
    http: httpx.AsyncClient,
    provider: OAuthProvider,
    app: OAuthApp,
    *,
    refresh_token: SecretStr,
    scopes: tuple[str, ...],
    now: datetime,
) -> Grant:
    """A new access token. Providers that do not rotate refresh tokens return none, so the
    current one is kept."""
    answer = await _token_call(
        http,
        provider,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token.get_secret_value(),
            "client_id": app.client_id,
            "client_secret": app.client_secret.get_secret_value(),
        },
    )
    grant = _grant(answer, scopes, now)
    if grant.refresh_token is None:
        grant = Grant(grant.access_token, refresh_token, grant.expires_at, grant.scopes)
    return grant


async def revoke(http: httpx.AsyncClient, provider: OAuthProvider, token: SecretStr) -> bool:
    """Revoke the grant at the provider. False when the provider has no revoke endpoint or
    refused (the token may already be invalid); the caller deletes its copy either way."""
    if provider.revoke_url is None:
        return False
    try:
        response = await http.post(provider.revoke_url, data={"token": token.get_secret_value()})
    except httpx.HTTPError as exc:
        raise TransientError(f"{provider.name} could not be reached to revoke") from exc
    return response.status_code == 200
