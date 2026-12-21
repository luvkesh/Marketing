"""Company sign-in (single sign-on, backlog 9.1.1): finds whether a work email's company
signs in through its own identity provider (SAML or OIDC: Okta, Entra ID, Google Workspace
and so on) at the login provider, so the sign-in pop-up can send the person straight there.

The login provider runs the sign-on itself (OD-06: enterprise sign-in follows the provider).
At WorkOS a company is an organization with a verified email domain and an active SSO
connection; the web app then starts the usual sign-in with that ``organization_id`` and
AuthKit hands the person to their company's sign-in page. Nothing here signs anyone in: the
answer only names where to sign in, and a domain without company sign-in answers the same
"not set up" whether or not WorkOS knows the domain.

Docs read 2026-12-20: workos.com/docs/reference/organization (GET /organizations with
``domains``; each domain has a ``state``), /docs/reference/sso/connection (GET /connections
with ``organization_id`` and ``state=active``), /docs/reference/workos-connect/authorize
(``organization_id`` on /oauth2/authorize).
"""

import base64
import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from mos.core.config import Settings
from mos.core.errors import ProblemError

log = logging.getLogger(__name__)

# A practical email shape (the provider checks the person's address itself): one @, a
# domain of dot-separated labels.
_EMAIL = re.compile(r"^[^\s@]{1,64}@((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})$")
CACHE_SECONDS = 300.0


def domain_of(email: str) -> str | None:
    """The email's domain, lower case, or None when it is not an email address."""
    found = _EMAIL.match(email.strip().lower())
    return found.group(1) if found and len(email) <= 254 else None


def unavailable() -> ProblemError:
    return ProblemError(
        503, "company_sign_in_unavailable", "company sign-in can't be checked right now"
    )


class CompanyDirectory(Protocol):
    """Which login-provider organization signs a domain's people in, if any."""

    async def organization_for(self, domain: str) -> str | None: ...


class WorkOSCompanyDirectory:
    """WorkOS organizations and SSO connections, with the environment's API key. Answers
    (also "none") are kept for a few minutes, so typing an address again calls WorkOS once."""

    def __init__(self, http: httpx.AsyncClient, api_key: str, base_url: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._base = base_url.rstrip("/")
        self._cache: dict[str, tuple[float, str | None]] = {}

    async def _get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        try:
            resp = await self._http.get(self._base + path, params=params, headers=self._headers)
        except httpx.HTTPError as exc:
            log.warning("workos %s failed: %s", path, type(exc).__name__)
            raise unavailable() from exc
        if resp.status_code >= 400:
            log.warning("workos %s answered %s", path, resp.status_code)
            raise unavailable()
        body = resp.json()
        data = body.get("data") if isinstance(body, dict) else None
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    async def _look_up(self, domain: str) -> str | None:
        orgs = await self._get("/organizations", {"domains": domain, "limit": "10"})
        for org in orgs:
            verified = any(
                isinstance(d, dict) and d.get("domain") == domain and d.get("state") == "verified"
                for d in org.get("domains") or []
            )
            org_id = org.get("id")
            if not verified or not isinstance(org_id, str):
                continue
            connections = await self._get(
                "/connections", {"organization_id": org_id, "state": "active", "limit": "1"}
            )
            if any(c.get("state", "active") == "active" for c in connections):
                return org_id
        return None

    async def organization_for(self, domain: str) -> str | None:
        now = time.monotonic()
        kept = self._cache.get(domain)
        if kept is not None and now - kept[0] < CACHE_SECONDS:
            return kept[1]
        found = await self._look_up(domain)
        if len(self._cache) > 1000:
            self._cache.clear()
        self._cache[domain] = (now, found)
        return found


def local_organization_id(domain: str) -> str:
    """A stable WorkOS-shaped id (org_ and 26 capitals or digits) for a local domain."""
    digest = base64.b32encode(hashlib.sha256(domain.encode()).digest()).decode()
    return "org_" + digest[:26]


@dataclass
class LocalCompanyDirectory:
    """Local and CI runs: the listed domains sign in through a company (the dev sign-in
    stands in for their identity provider)."""

    domains: frozenset[str] = field(default_factory=frozenset)

    async def organization_for(self, domain: str) -> str | None:
        return local_organization_id(domain) if domain in self.domains else None


def build_company_directory(settings: Settings) -> CompanyDirectory | None:
    if settings.company_sign_in_provider == "workos" and settings.workos_api_key is not None:
        http = httpx.AsyncClient(timeout=settings.dependency_timeout_seconds * 4)
        return WorkOSCompanyDirectory(
            http, settings.workos_api_key.get_secret_value(), settings.workos_api_url
        )
    if settings.company_sign_in_provider == "local":
        return LocalCompanyDirectory(
            frozenset(d.lower() for d in settings.company_sign_in_local_domains)
        )
    return None
