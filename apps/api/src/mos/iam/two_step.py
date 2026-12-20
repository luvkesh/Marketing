"""Optional two-step sign-in (an authenticator app), turned on by each person.

The sign-in provider asks for the code: once a person has an authenticator factor there,
WorkOS AuthKit asks for it at every sign-in, also when multi-factor auth is set to Optional
for the environment (workos.com/docs/authkit/mfa). Its tokens never say whether a code was
given (no ``amr``/``acr``), so the API asks the provider which factors a person has and
when each was added: a factor added before the sign-in means that sign-in asked for it
(mos.iam.step_up).

Turning it on: the API makes a secret, shows it as a QR code, checks the first code itself
(mos.iam.totp) and only then gives the secret to the provider, checking the same code there
too. A setup that is never finished leaves nothing at the provider, so nobody is asked at
sign-in for a code their phone does not have. The secret travels between the two steps in
a signed ticket the person holds (it is on their screen anyway), so the API keeps nothing.

Docs read 2026-12-20: workos.com/docs/authkit/mfa, /docs/reference/authkit/mfa (enroll and
list factors: POST/GET /user_management/users/{id}/auth_factors), /docs/reference/mfa/
challenge (POST /auth/challenges/{id}/verify) and /docs/reference/mfa/factor/delete
(DELETE /auth/factors/{id}).
"""

import base64
import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Protocol
from urllib.parse import quote
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError
from mos.iam import totp
from mos.iam.models import Membership

log = logging.getLogger(__name__)

TICKET_SECONDS: Final = 600


@dataclass(frozen=True)
class Factor:
    id: str
    added_at: int  # Unix seconds


class SecondFactors(Protocol):
    """The person's authenticator factors at the sign-in provider (by token subject)."""

    async def factors(self, subject: str) -> list[Factor]: ...

    async def add(
        self, subject: str, *, secret: str, issuer: str, account: str, code: str
    ) -> Factor:
        """Adds the factor and confirms ``code`` with the provider; nothing is kept when the
        provider does not accept the code (``invalid_code``)."""
        ...

    async def remove_all(self, subject: str) -> int: ...


def unavailable() -> ProblemError:
    return ProblemError(
        503, "two_step_unavailable", "two-step sign-in can't be checked right now; try again"
    )


def invalid_code() -> ProblemError:
    return ProblemError(
        422, "invalid_code", "that code didn't match; type the 6 digits your app shows now"
    )


def _seconds(value: object) -> int:
    if not isinstance(value, str):
        raise ValueError("created_at missing")
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


class WorkOSSecondFactors:
    """WorkOS User Management and MFA APIs, with the environment's API key."""

    def __init__(self, http: httpx.AsyncClient, api_key: str, base_url: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._base = base_url.rstrip("/")

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            resp = await self._http.request(
                method, self._base + path, headers=self._headers, json=body
            )
        except httpx.HTTPError as exc:
            log.warning("workos %s %s failed: %s", method, path.split("/")[1], type(exc).__name__)
            raise unavailable() from exc
        if resp.status_code >= 400:
            log.warning("workos %s answered %s", method, resp.status_code)
            raise unavailable()
        return resp.json() if resp.content else None

    def _user(self, subject: str) -> str:
        return "/user_management/users/" + quote(subject, safe="") + "/auth_factors"

    async def factors(self, subject: str) -> list[Factor]:
        body = await self._call("GET", self._user(subject) + "?limit=100")
        out: list[Factor] = []
        for item in body.get("data", []) if isinstance(body, dict) else []:
            if isinstance(item, dict) and item.get("type") == "totp":
                try:
                    out.append(
                        Factor(id=str(item["id"]), added_at=_seconds(item.get("created_at")))
                    )
                except (KeyError, ValueError):
                    log.warning("workos factor without id or created_at ignored")
        return out

    async def add(
        self, subject: str, *, secret: str, issuer: str, account: str, code: str
    ) -> Factor:
        body = await self._call(
            "POST",
            self._user(subject),
            {"type": "totp", "totp_issuer": issuer, "totp_user": account, "totp_secret": secret},
        )
        try:
            made = body["authentication_factor"]
            factor = Factor(id=str(made["id"]), added_at=_seconds(made.get("created_at")))
            challenge = str(body["authentication_challenge"]["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise unavailable() from exc
        checked = await self._call(
            "POST", f"/auth/challenges/{quote(challenge, safe='')}/verify", {"code": code}
        )
        if not (isinstance(checked, dict) and checked.get("valid") is True):
            await self._call("DELETE", f"/auth/factors/{quote(factor.id, safe='')}")
            raise invalid_code()
        return factor

    async def remove_all(self, subject: str) -> int:
        found = await self.factors(subject)
        for factor in found:
            await self._call("DELETE", f"/auth/factors/{quote(factor.id, safe='')}")
        return len(found)


@dataclass
class LocalSecondFactors:
    """Local and CI runs: factors kept in memory, codes checked with mos.iam.totp."""

    clock: Any = None  # () -> float; time.time when unset
    _factors: dict[str, list[tuple[Factor, str]]] = field(default_factory=dict)

    def _now(self) -> float:
        return float(self.clock()) if self.clock is not None else time.time()

    async def factors(self, subject: str) -> list[Factor]:
        return [f for f, _ in self._factors.get(subject, [])]

    async def add(
        self, subject: str, *, secret: str, issuer: str, account: str, code: str
    ) -> Factor:
        if not totp.verify(secret, code, self._now()):
            raise invalid_code()
        factor = Factor(
            id=f"local_{len(self._factors.get(subject, [])) + 1}", added_at=int(self._now())
        )
        self._factors.setdefault(subject, []).append((factor, secret))
        return factor

    async def remove_all(self, subject: str) -> int:
        return len(self._factors.pop(subject, []))


# --- setup tickets ---------------------------------------------------------------------


def _mac(key: bytes, payload: bytes) -> str:
    derived = hmac.new(key, b"mos.two_step.ticket", hashlib.sha256).digest()
    return base64.urlsafe_b64encode(hmac.new(derived, payload, hashlib.sha256).digest()).decode()


def issue_ticket(key: bytes, *, user_id: str, secret: str, now: float) -> str:
    payload = json.dumps(
        {"u": user_id, "s": secret, "e": int(now) + TICKET_SECONDS}, separators=(",", ":")
    ).encode()
    return base64.urlsafe_b64encode(payload).decode() + "." + _mac(key, payload)


def open_ticket(key: bytes, ticket: str, *, user_id: str, now: float) -> str:
    """The secret in a ticket this API issued to this person in the last ten minutes."""
    expired = ProblemError(
        410, "setup_expired", "this setup has expired; start again to get a new QR code"
    )
    try:
        encoded, mac = ticket.split(".", 1)
        payload = base64.urlsafe_b64decode(encoded.encode())
    except ValueError as exc:
        raise expired from exc
    if not hmac.compare_digest(_mac(key, payload), mac):
        raise expired
    data = json.loads(payload)
    if (
        data.get("u") != user_id
        or int(data.get("e", 0)) < now
        or not isinstance(data.get("s"), str)
    ):
        raise expired
    secret: str = data["s"]
    return secret


def build_second_factors(settings: Settings) -> SecondFactors | None:
    if settings.two_step_provider == "workos" and settings.workos_api_key is not None:
        http = httpx.AsyncClient(timeout=settings.dependency_timeout_seconds * 4)
        return WorkOSSecondFactors(
            http, settings.workos_api_key.get_secret_value(), settings.workos_api_url
        )
    if settings.two_step_provider == "local":
        return LocalSecondFactors()
    return None


# --- service ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Status:
    available: bool
    on: bool
    since: int | None
    # Everyone must use it: the provider asks every sign-in for a code (Required MFA).
    required_for_everyone: bool
    # Sensitive changes and /admin need it turned on first.
    needed_for_sensitive: bool


def status(settings: Settings, found: list[Factor] | None) -> Status:
    return Status(
        available=found is not None,
        on=bool(found),
        since=min(f.added_at for f in found) if found else None,
        required_for_everyone=settings.step_up_provider_requires_mfa,
        needed_for_sensitive=settings.two_step_needed_for_sensitive,
    )


async def record_change(
    maker: async_sessionmaker[AsyncSession], user_id: UUID, action: str, data: dict[str, Any]
) -> int:
    """The change goes into the activity history of each organization the person is an
    active member of, since an organization's owners rely on its members' sign-in. Returns
    how many organizations were told."""
    async with user_session(user_id, maker) as session:
        orgs = list(
            await session.scalars(
                select(Membership.organization_id)
                .where(Membership.user_id == user_id, Membership.status == "active")
                .order_by(Membership.organization_id)
            )
        )
    for org_id in orgs:
        ctx = OrgContext(org_id=org_id, actor_type="user", actor_id=user_id, user_id=user_id)
        async with tenant_session(ctx, maker) as session:
            await audit.record(session, ctx, action, "user", user_id, data)
    return len(orgs)
