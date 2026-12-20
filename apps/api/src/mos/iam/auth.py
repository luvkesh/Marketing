"""Bearer-token authentication against any OIDC provider (OD-06 is still open).

The verifier only needs the issuer, the audience and a way to resolve signing keys, so
switching between WorkOS, Clerk, Auth0 or Keycloak is configuration, not code.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient

from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam.step_up import UNKNOWN, Authentication, parse_amr

KeyResolver = Callable[[str], Any]  # token -> verification key
EmailLookup = Callable[[str, str], str | None]  # (verified token, subject) -> email

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claims:
    issuer: str
    subject: str
    email: str
    name: str | None
    # How and when the person signed in (RFC 9068 §2.2.1), for MFA step-up.
    authentication: Authentication = UNKNOWN
    # The OAuth client the token was issued to (RFC 9068 ``client_id``, or OIDC ``azp``).
    # WorkOS AuthKit gives every client of an environment the same audience, so the
    # platform admin API tells its own sign-in apart by this.
    client_id: str | None = None
    # The login provider's session (WorkOS ``sid``) of an own-screens session token: when
    # its sign-in happened is read from when the API first saw it (mos.iam.sessions).
    session_id: str | None = None


class TokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        key_resolver: KeyResolver,
        algorithms: tuple[str, ...] = ("RS256", "ES256"),
        leeway_seconds: int = 30,
        email_lookup: EmailLookup | None = None,
    ) -> None:
        self.email_lookup = email_lookup
        self.issuer = issuer
        self.audience = audience
        self.key_resolver = key_resolver
        self.algorithms = list(algorithms)
        self.leeway = leeway_seconds

    def verify(self, token: str) -> Claims:
        try:
            key = self.key_resolver(token)
            payload: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=self.algorithms,
                audience=self.audience,
                issuer=self.issuer,
                leeway=self.leeway,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            log.warning(
                "token refused",
                extra={
                    "reason": type(exc).__name__,
                    "expected_aud": self.audience,
                    "expected_iss": self.issuer,
                },
            )
            raise ProblemError(401, "unauthenticated", "invalid token", type(exc).__name__) from exc
        email = payload.get("email")
        if (not isinstance(email, str) or "@" not in email) and self.email_lookup is not None:
            # Some providers (WorkOS AuthKit) leave the email out of access tokens; the
            # provider's userinfo endpoint answers it for the same, already verified, token.
            email = self.email_lookup(token, str(payload["sub"]))
        if not isinstance(email, str) or "@" not in email:
            log.warning(
                "token refused", extra={"reason": "no email claim", "claims": sorted(payload)}
            )
            raise ProblemError(401, "unauthenticated", "token has no email claim")
        name = payload.get("name")
        auth_time = payload.get("auth_time")
        acr = payload.get("acr")
        client_id = payload.get("client_id", payload.get("azp"))
        return Claims(
            issuer=self.issuer,
            subject=str(payload["sub"]),
            email=email.lower(),
            name=name if isinstance(name, str) else None,
            authentication=Authentication(
                auth_time=int(auth_time)
                if isinstance(auth_time, int | float) and not isinstance(auth_time, bool)
                else None,
                acr=acr if isinstance(acr, str) else None,
                amr=parse_amr(payload.get("amr")),
            ),
            client_id=client_id if isinstance(client_id, str) else None,
        )


class SessionTokenVerifier:
    """WorkOS session tokens from the app's own sign-in screens (the WorkOS API with our own
    UI, owner 2026-12-20). They differ from the hosted sign-in's tokens in three ways, read
    in workos.com/docs/reference/authkit/session-tokens (2026-12-20): the issuer is
    ``https://api.workos.com/user_management/<client id>``, there is no ``aud`` (the
    ``client_id`` claim names the application), and there is no email (asked of WorkOS's
    users API instead). The subject is the same WorkOS user id the hosted sign-in uses, so
    the claims carry ``as_issuer`` (the hosted sign-in's issuer) and people keep their
    accounts.

    Session tokens last minutes and the web app refreshes them, so ``iat`` says nothing
    about the sign-in. Each sign-in starts a new WorkOS session (``sid``), which a refresh
    keeps: the API dates the sign-in by when it first saw that session (mos.iam.sessions),
    so a fresh sign-in counts as recent for step-up and a refreshed token does not.
    """

    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        as_issuer: str,
        key_resolver: KeyResolver,
        email_lookup: EmailLookup,
        algorithms: tuple[str, ...] = ("RS256",),
        leeway_seconds: int = 30,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.as_issuer = as_issuer
        self.key_resolver = key_resolver
        self.email_lookup = email_lookup
        self.algorithms = list(algorithms)
        self.leeway = leeway_seconds

    def verify(self, token: str) -> Claims:
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                key=self.key_resolver(token),
                algorithms=self.algorithms,
                issuer=self.issuer,
                leeway=self.leeway,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
            )
        except jwt.PyJWTError as exc:
            log.warning("session token refused", extra={"reason": type(exc).__name__})
            raise ProblemError(401, "unauthenticated", "invalid token", type(exc).__name__) from exc
        if payload.get("client_id") != self.client_id or "aud" in payload:
            log.warning("session token refused", extra={"reason": "client_id or aud"})
            raise ProblemError(401, "unauthenticated", "invalid token", "client")
        subject = str(payload["sub"])
        email = self.email_lookup(token, subject)
        if not isinstance(email, str) or "@" not in email:
            raise ProblemError(401, "unauthenticated", "token has no email claim")
        sid = payload.get("sid")
        if not isinstance(sid, str) or not sid:
            # Without a session the sign-in cannot be dated: refused, not guessed.
            raise ProblemError(401, "unauthenticated", "invalid token", "sid")
        acr = payload.get("acr")
        return Claims(
            issuer=self.as_issuer,
            subject=subject,
            email=email.lower(),
            name=None,
            authentication=Authentication(
                auth_time=None,
                acr=acr if isinstance(acr, str) else None,
                amr=parse_amr(payload.get("amr")),
            ),
            client_id=self.client_id,
            session_id=sid,
        )


class EitherVerifier:
    """The hosted sign-in's tokens or the own screens' session tokens. ``is_session`` tells
    them apart by the token's signing key (its header's ``kid`` among WorkOS's session keys);
    nothing in the token is trusted before the chosen verifier checks it in full."""

    def __init__(
        self,
        hosted: TokenVerifier,
        session: SessionTokenVerifier,
        is_session: Callable[[str], bool],
    ) -> None:
        self.hosted = hosted
        self.session = session
        self.is_session = is_session

    def verify(self, token: str) -> Claims:
        if self.is_session(token):
            return self.session.verify(token)
        return self.hosted.verify(token)


def signed_with_one_of(keys: Callable[[], set[str]]) -> Callable[[str], bool]:
    """Whether a token's header names one of these key ids. A token without a readable
    header, or keys that cannot be fetched, count as no."""

    def check(token: str) -> bool:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
            return isinstance(kid, str) and kid in keys()
        except (jwt.PyJWTError, jwt.PyJWKClientError):
            return False

    return check


def workos_user_email(api_key: str, base_url: str, ttl_seconds: float = 3600.0) -> EmailLookup:
    """The person's email from WorkOS's users API (GET /user_management/users/{id}), for
    tokens already verified; remembered per subject for an hour."""
    known: dict[str, tuple[float, str]] = {}

    def lookup(_token: str, subject: str) -> str | None:
        now = time.monotonic()
        hit = known.get(subject)
        if hit and now - hit[0] < ttl_seconds:
            return hit[1]
        if not subject.startswith("user_") or not subject[5:].isalnum():
            return None
        try:
            response = httpx.get(
                f"{base_url.rstrip('/')}/user_management/users/{subject}",
                headers={"Authorization": f"Bearer {api_key}", "User-Agent": _AGENT},
                timeout=5.0,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("workos user lookup failed", extra={"reason": type(exc).__name__})
            return None
        email = body.get("email") if isinstance(body, dict) and body.get("id") == subject else None
        if not isinstance(email, str) or "@" not in email:
            return None
        known[subject] = (now, email)
        return email

    return lookup


Verifier = TokenVerifier | EitherVerifier


def session_issuer(settings: Settings) -> str | None:
    """The own screens' session token issuer, when they are switched on."""
    client = settings.auth_session_client_id
    return f"{settings.workos_api_url.rstrip('/')}/user_management/{client}" if client else None


def product_verifier(settings: Settings) -> Verifier | None:
    """The product API's verifier: the hosted sign-in's tokens and, once the own sign-in
    screens are switched on (MOS_AUTH_SESSION_CLIENT_ID), WorkOS session tokens too."""
    hosted = verifier_from_settings(settings)
    issuer = session_issuer(settings)
    if hosted is None or issuer is None or settings.workos_api_key is None:
        return hosted
    client = str(settings.auth_session_client_id)
    jwks: list[PyJWKClient] = []

    def resolve_client() -> PyJWKClient:
        if not jwks:
            url = f"{settings.workos_api_url.rstrip('/')}/sso/jwks/{client}"
            jwks.append(
                PyJWKClient(url, cache_keys=True, lifespan=3600, headers={"User-Agent": _AGENT})
            )
        return jwks[0]

    def resolve(token: str) -> Any:
        return resolve_client().get_signing_key_from_jwt(token).key

    def session_keys() -> set[str]:
        resolve_client()
        return {k.key_id for k in jwks[0].get_jwk_set().keys if k.key_id}

    session = SessionTokenVerifier(
        issuer=issuer,
        client_id=client,
        as_issuer=hosted.issuer,
        key_resolver=resolve,
        email_lookup=workos_user_email(
            settings.workos_api_key.get_secret_value(), settings.workos_api_url
        ),
    )
    return EitherVerifier(hosted, session, signed_with_one_of(session_keys))


def verifier_from_settings(settings: Settings, audience: str | None = None) -> TokenVerifier | None:
    """The product API's verifier, or with ``audience`` another client's (the platform admin
    API uses ``admin_audience``), from the same identity provider."""
    audience = audience or settings.auth_audience
    if settings.auth_dev_secret:
        if settings.environment not in ("local", "ci"):
            raise RuntimeError("MOS_AUTH_DEV_SECRET is only allowed in local/ci environments")
        secret = settings.auth_dev_secret.get_secret_value()
        return TokenVerifier(
            issuer=settings.auth_issuer or "mos-dev",
            audience=audience,
            key_resolver=lambda _token: secret,
            algorithms=("HS256",),
        )
    if not settings.auth_issuer:
        return None  # auth not configured: every protected endpoint answers 401
    issuer = settings.auth_issuer
    clients: list[PyJWKClient] = []

    def resolve(token: str) -> Any:
        # Built on first use: the signing keys' address comes from the provider's discovery
        # document (WorkOS AuthKit serves them at /oauth2/jwks, not /.well-known/jwks.json).
        if not clients:
            url = settings.auth_jwks_url or _discover_jwks_url(issuer)
            clients.append(
                PyJWKClient(url, cache_keys=True, lifespan=3600, headers={"User-Agent": _AGENT})
            )
        return clients[0].get_signing_key_from_jwt(token).key

    return TokenVerifier(
        issuer=issuer, audience=audience, key_resolver=resolve, email_lookup=_userinfo_email(issuer)
    )


def _userinfo_email(issuer: str, ttl_seconds: float = 3600.0) -> EmailLookup:
    """Asks the provider's userinfo endpoint (from discovery) for the signed-in person's
    email, remembered per subject for an hour so a page load makes at most one call."""
    known: dict[str, tuple[float, str]] = {}
    endpoint: list[str | None] = []

    def lookup(token: str, subject: str) -> str | None:
        now = time.monotonic()
        hit = known.get(subject)
        if hit and now - hit[0] < ttl_seconds:
            return hit[1]
        if not endpoint:
            uri = _discovery(issuer).get("userinfo_endpoint")
            endpoint.append(uri if isinstance(uri, str) and uri.startswith("https://") else None)
        if endpoint[0] is None:
            return None
        try:
            response = httpx.get(
                endpoint[0],
                headers={"Authorization": f"Bearer {token}", "User-Agent": _AGENT},
                timeout=5.0,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("userinfo failed", extra={"reason": type(exc).__name__})
            return None
        # The answer must be about the token's own subject (OIDC Core 5.3.2).
        email = body.get("email") if isinstance(body, dict) and body.get("sub") == subject else None
        if not isinstance(email, str) or "@" not in email:
            return None
        known[subject] = (now, email)
        return email

    return lookup


_AGENT = "mos-api"


def _discovery(issuer: str) -> dict[str, Any]:
    """The issuer's OpenID discovery document, or an empty one when it cannot be read."""
    try:
        response = httpx.get(
            f"{issuer.rstrip('/')}/.well-known/openid-configuration",
            headers={"User-Agent": _AGENT},
            timeout=5.0,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("oidc discovery failed", extra={"reason": type(exc).__name__})
        return {}
    return body if isinstance(body, dict) else {}


def _discover_jwks_url(issuer: str) -> str:
    """``jwks_uri`` from the issuer's OpenID discovery document, or the conventional
    ``/.well-known/jwks.json`` when the document cannot be read."""
    base = issuer.rstrip("/")
    uri = _discovery(issuer).get("jwks_uri")
    return (
        uri
        if isinstance(uri, str) and uri.startswith("https://")
        else f"{base}/.well-known/jwks.json"
    )
