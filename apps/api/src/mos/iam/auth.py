"""Bearer-token authentication against any OIDC provider (OD-06 is still open).

The verifier only needs the issuer, the audience and a way to resolve signing keys, so
switching between WorkOS, Clerk, Auth0 or Keycloak is configuration, not code.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt
from jwt import PyJWKClient

from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam.step_up import UNKNOWN, Authentication, parse_amr

KeyResolver = Callable[[str], Any]  # token -> verification key

log = logging.getLogger(__name__)


def _shape(token: str) -> dict[str, Any]:
    """What a refused token looked like, without its signature or personal values: the
    claim names, and the issuer and audience (configuration, not personal data)."""
    try:
        payload = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {"decodable": False}
    return {"claims": sorted(payload), "iss": payload.get("iss"), "aud": payload.get("aud")}


@dataclass(frozen=True)
class Claims:
    issuer: str
    subject: str
    email: str
    name: str | None
    # How and when the person signed in (RFC 9068 §2.2.1), for MFA step-up.
    authentication: Authentication = UNKNOWN


class TokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        key_resolver: KeyResolver,
        algorithms: tuple[str, ...] = ("RS256", "ES256"),
        leeway_seconds: int = 30,
    ) -> None:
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
                    **_shape(token),
                },
            )
            raise ProblemError(401, "unauthenticated", "invalid token", type(exc).__name__) from exc
        email = payload.get("email")
        if not isinstance(email, str) or "@" not in email:
            log.warning("token refused", extra={"reason": "no email claim", **_shape(token)})
            raise ProblemError(401, "unauthenticated", "token has no email claim")
        name = payload.get("name")
        auth_time = payload.get("auth_time")
        acr = payload.get("acr")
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
        )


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
    jwks_url = settings.auth_jwks_url or f"{settings.auth_issuer.rstrip('/')}/.well-known/jwks.json"
    client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
    return TokenVerifier(
        issuer=settings.auth_issuer,
        audience=audience,
        key_resolver=lambda token: client.get_signing_key_from_jwt(token).key,
    )
