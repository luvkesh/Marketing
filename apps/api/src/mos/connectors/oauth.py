"""OAuth 2.0 sign-in with a platform: authorization URL, code exchange, refresh, revoke.

Revoking withdraws everything the person granted the app (Google: "Revocation removes all
OAuth 2.0 scopes previously granted"; Meta: the person must "grant access to your app as if
they were logging in for the first time"), so callers revoke only a grant nobody else uses.
The exchange therefore also says whose grant it is (``Grant.subject``): Google's ``sub``
from the ID token, Meta's app-scoped user id.

Providers are described from their official documentation (links and review date on each
``OAuthProvider``). The authorization-code flow always uses a single-use ``state``, and PKCE
(S256) where the provider supports it (Google; Meta's documented flow for a server with an
app secret has none). Token responses become a ``Grant`` whose tokens are ``SecretStr``;
errors never carry a token. Storing the grant is the vault's job (mos.vault), which this
layer cannot reach: connectors only ever see an access token handed to them for one call.
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote, urlencode

import httpx
from pydantic import SecretStr

from mos.connectors.sdk import AuthExpiredError, PermanentError, TokenProver, TransientError
from mos.core.config import Settings

GOOGLE_DOCS = (
    "https://developers.google.com/identity/protocols/oauth2/web-server",
    "https://developers.google.com/identity/protocols/oauth2/native-app",
    "https://developers.google.com/identity/openid-connect/openid-connect",
)
# "Always https://accounts.google.com or accounts.google.com for Google ID tokens."
GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
# The newest Graph API version (released 2026-07-29), per the versions page.
GRAPH_VERSION = "v26.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
META_DOCS = (
    "https://developers.facebook.com/docs/facebook-login/guides/advanced/manual-flow",
    "https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived",
    "https://developers.facebook.com/documentation/facebook-login/facebook-login-for-business",
    "https://developers.facebook.com/docs/graph-api/reference/user/permissions/",
    "https://developers.facebook.com/docs/graph-api/changelog/versions",
    "https://developers.facebook.com/docs/graph-api/securing-requests",
    "https://developers.facebook.com/documentation/facebook-login/guides/permissions/request-revoke",
    "https://developers.facebook.com/docs/graph-api/reference/user/",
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
    pkce: bool = True
    # Google takes a form POST at its token endpoint; Meta documents a GET.
    exchange_via: Literal["POST", "GET"] = "POST"
    # Calls made with a token carry a proof of the app secret (Meta's appsecret_proof).
    proves_calls: bool = False
    # Google takes the token in a form POST; Meta revokes with DELETE /me/permissions.
    revoke_via: Literal["POST", "DELETE"] = "POST"
    # Scopes added to every sign-in so the exchange says whose grant it is.
    identity_scopes: tuple[str, ...] = ()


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
    # The token answer then carries an ID token whose ``sub`` names the Google Account.
    identity_scopes=("openid",),
)

META = OAuthProvider(
    key="meta",
    name="Meta",
    authorize_url=f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth",
    token_url=f"{GRAPH}/oauth/access_token",
    # "DELETE /{user-id}/permissions" with the user access token de-authorizes the app.
    revoke_url=f"{GRAPH}/me/permissions",
    revoke_via="DELETE",
    docs=META_DOCS,
    docs_reviewed_on=date(2026, 12, 13),
    pkce=False,
    exchange_via="GET",
    proves_calls=True,
)

PROVIDERS: dict[str, OAuthProvider] = {GOOGLE.key: GOOGLE, META.key: META}


@dataclass(frozen=True)
class OAuthApp:
    """The client this deployment registered with the provider."""

    client_id: str
    client_secret: SecretStr
    redirect_uri: str
    # Sent with the authorization request. A Facebook Login for Business ``config_id`` takes
    # the place of the list of scopes.
    authorize_params: Mapping[str, str] = field(default_factory=dict)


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
    if settings.meta_app_id and settings.meta_app_secret:
        config = settings.meta_login_config_id
        apps[META.key] = OAuthApp(
            settings.meta_app_id,
            settings.meta_app_secret,
            settings.oauth_redirect_url,
            {"config_id": config} if config else {},
        )
    return apps


def token_prover(provider: OAuthProvider, app: OAuthApp) -> TokenProver | None:
    """Signs calls for providers that want it. Meta: "The app secret proof is a sha256 hash
    of your access token, using your app secret as the key", sent as ``appsecret_proof`` with
    each call; with it on every call, the app can turn on "Require App Secret"."""
    if not provider.proves_calls:
        return None

    def prove(token: SecretStr) -> SecretStr:
        return _app_secret_proof(app, token)

    return prove


def _app_secret_proof(app: OAuthApp, token: SecretStr) -> SecretStr:
    key = app.client_secret.get_secret_value().encode()
    digest = hmac.new(key, token.get_secret_value().encode(), hashlib.sha256)
    return SecretStr(digest.hexdigest())


@dataclass(frozen=True)
class Grant:
    """What the token endpoint issued."""

    access_token: SecretStr
    refresh_token: SecretStr | None
    expires_at: datetime | None
    scopes: tuple[str, ...]
    token_type: str = "Bearer"  # noqa: S105 - the OAuth token type name, not a secret
    # The provider's id for the person who granted it, when known.
    subject: str | None = None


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
        "state": state,
    }
    if "config_id" not in app.authorize_params:
        wanted = (*scopes, *(s for s in provider.identity_scopes if s not in scopes))
        params["scope"] = " ".join(wanted)
    if provider.pkce:
        params["code_challenge"] = code_challenge(code_verifier)
        params["code_challenge_method"] = "S256"
    params.update(provider.authorize_params)
    params.update(app.authorize_params)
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
        if provider.exchange_via == "GET":
            response = await http.get(
                provider.token_url, params=form, headers={"Accept": "application/json"}
            )
        else:
            response = await http.post(
                provider.token_url, data=form, headers={"Accept": "application/json"}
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
        error_field = answer.get("error")
        if isinstance(error_field, dict):
            # Meta: {"error": {"type": "OAuthException", "code": 100, "message": ...}}
            error = f"{error_field.get('type', 'error')} {error_field.get('code', '')}".strip()
        else:
            error = str(error_field or response.status_code)[:60]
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
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": app.redirect_uri,
        "client_id": app.client_id,
        "client_secret": app.client_secret.get_secret_value(),
    }
    if provider.pkce:
        form["code_verifier"] = code_verifier
    answer = await _token_call(http, provider, form)
    grant = _grant(answer, requested, now)
    if provider.key == GOOGLE.key:
        grant = replace(grant, subject=id_token_subject(answer, app))
    if provider.key == META.key:
        grant = await _meta_long_lived(http, app, grant, now)
        grant = replace(grant, subject=await _meta_subject(http, app, grant.access_token))
    return grant


def id_token_subject(answer: Mapping[str, Any], app: OAuthApp) -> str | None:
    """``sub`` of the ID token in a Google token answer: "unique among all Google Accounts
    and never reused". Its signature is not checked: Google says a token received straight
    from its token endpoint over HTTPS, authenticated with the client secret, "really comes
    from Google and is valid". The issuer and audience are still checked."""
    token = answer.get("id_token")
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    body = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, binascii.Error):
        return None
    if not isinstance(claims, dict) or claims.get("iss") not in GOOGLE_ISSUERS:
        return None
    audience = claims.get("aud")
    if app.client_id not in (audience if isinstance(audience, list) else [audience]):
        return None
    sub = claims.get("sub")
    return sub if isinstance(sub, str) and 0 < len(sub) <= 255 else None


async def _meta_subject(http: httpx.AsyncClient, app: OAuthApp, token: SecretStr) -> str | None:
    """The person's app-scoped user id ("unique to the app"). Unknown if Meta does not say:
    the sign-in still works, it is just never revoked at Meta."""
    try:
        response = await http.get(
            f"{GRAPH}/me",
            params={
                "fields": "id",
                "access_token": token.get_secret_value(),
                "appsecret_proof": _app_secret_proof(app, token).get_secret_value(),
            },
            headers={"Accept": "application/json"},
        )
        found = response.json().get("id") if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return found if isinstance(found, str) and 0 < len(found) <= 255 else None


async def _meta_long_lived(
    http: httpx.AsyncClient, app: OAuthApp, short: Grant, now: datetime
) -> Grant:
    """Meta issues a short-lived user token (about two hours) and no refresh token. It is
    exchanged for a long-lived one (about 60 days), which a person renews by signing in
    again; the permissions the person actually granted are read from ``/me/permissions``,
    since people can untick some in the dialog."""
    answer = await _token_call(
        http,
        META,
        {
            "grant_type": "fb_exchange_token",
            "client_id": app.client_id,
            "client_secret": app.client_secret.get_secret_value(),
            "fb_exchange_token": short.access_token.get_secret_value(),
        },
    )
    long = _grant(answer, short.scopes, now)
    try:
        response = await http.get(
            f"{GRAPH}/me/permissions",
            params={
                "access_token": long.access_token.get_secret_value(),
                "appsecret_proof": _app_secret_proof(app, long.access_token).get_secret_value(),
                "limit": "200",
            },
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise TransientError("Meta could not be reached to read the granted permissions") from exc
    if response.status_code >= 500:
        raise TransientError(f"Meta is unavailable ({response.status_code})")
    if response.status_code != 200:
        raise PermanentError(f"Meta did not list the granted permissions ({response.status_code})")
    rows = response.json().get("data", [])
    granted = tuple(
        sorted(
            str(r["permission"])
            for r in rows
            if isinstance(r, dict) and r.get("status") == "granted" and r.get("permission")
        )
    )
    return replace(long, scopes=granted)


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


async def revoke(
    http: httpx.AsyncClient, provider: OAuthProvider, app: OAuthApp, token: SecretStr
) -> bool:
    """Withdraw the person's whole grant to the app. False when the provider has no revoke
    endpoint or refused (the token may already be invalid); the caller deletes its copy
    either way. Raises ``TransientError`` when the provider is unreachable or failing."""
    if provider.revoke_url is None:
        return False
    try:
        if provider.revoke_via == "DELETE":
            params = {"access_token": token.get_secret_value()}
            if provider.proves_calls:
                params["appsecret_proof"] = _app_secret_proof(app, token).get_secret_value()
            response = await http.delete(
                provider.revoke_url, params=params, headers={"Accept": "application/json"}
            )
        else:
            response = await http.post(
                provider.revoke_url, data={"token": token.get_secret_value()}
            )
    except httpx.HTTPError as exc:
        raise TransientError(f"{provider.name} could not be reached to revoke") from exc
    if response.status_code >= 500 or response.status_code == 429:
        raise TransientError(f"{provider.name} could not revoke now ({response.status_code})")
    if response.status_code != 200:
        return False
    if provider.revoke_via == "DELETE":
        # Meta answers ``true`` (older versions) or ``{"success": true}``.
        try:
            answer = response.json()
        except ValueError:
            return False
        return answer is True or (isinstance(answer, dict) and answer.get("success") is True)
    return True
