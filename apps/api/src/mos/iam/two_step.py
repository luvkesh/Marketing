"""Two-step sign-in in Preferences: whether a person has an authenticator app, and a reset
for a new phone.

Two-step sign-in is required for everyone (owner, 2026-12-20): WorkOS AuthKit, with
multi-factor auth set to Required, asks every sign-in for a code and has each person set up
an authenticator app at their first sign-in. The app does not enrol factors itself. It reads
a person's factors to show that two-step is on and since when, and removes them when the
person moves to a new phone, after a fresh sign-in with the old one: WorkOS then asks them
to set up an app again at their next sign-in. Someone who has lost their phone cannot sign
in, so the operator resets them in the WorkOS dashboard ("Reset Multi-Factor Auth").

Docs read 2026-12-20: workos.com/docs/authkit/mfa (Required/Optional, resetting factors),
/docs/reference/authkit/mfa (list factors: GET /user_management/users/{id}/auth_factors) and
/docs/reference/mfa/factor/delete (DELETE /auth/factors/{id}).
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import quote
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit import service as audit
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session, user_session
from mos.core.errors import ProblemError
from mos.iam.models import Membership

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Factor:
    id: str
    added_at: int  # Unix seconds


class SecondFactors(Protocol):
    """The person's authenticator factors at the sign-in provider (by token subject)."""

    async def factors(self, subject: str) -> list[Factor]: ...

    async def remove_all(self, subject: str) -> int: ...

    async def challenge(self, factor_id: str) -> str: ...

    async def verify(self, challenge_id: str, code: str) -> bool: ...


def unavailable() -> ProblemError:
    return ProblemError(
        503, "two_step_unavailable", "two-step sign-in can't be checked right now; try again"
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

    async def _call(self, method: str, path: str, body: dict[str, str] | None = None) -> Any:
        try:
            resp = await self._http.request(
                method, self._base + path, headers=self._headers, json=body
            )
        except httpx.HTTPError as exc:
            log.warning("workos %s failed: %s", method, type(exc).__name__)
            raise unavailable() from exc
        if resp.status_code >= 400:
            log.warning("workos %s answered %s", method, resp.status_code)
            raise unavailable()
        return resp.json() if resp.content else None

    async def factors(self, subject: str) -> list[Factor]:
        path = "/user_management/users/" + quote(subject, safe="") + "/auth_factors?limit=100"
        body = await self._call("GET", path)
        out: list[Factor] = []
        for item in body.get("data", []) if isinstance(body, dict) else []:
            if isinstance(item, dict) and item.get("type") == "totp":
                try:
                    added = _seconds(item.get("created_at"))
                    out.append(Factor(id=str(item["id"]), added_at=added))
                except (KeyError, ValueError):
                    log.warning("workos factor without id or created_at ignored")
        return out

    async def remove_all(self, subject: str) -> int:
        found = await self.factors(subject)
        for factor in found:
            await self._call("DELETE", f"/auth/factors/{quote(factor.id, safe='')}")
        return len(found)

    async def challenge(self, factor_id: str) -> str:
        """POST /auth/factors/{id}/challenge (docs: /docs/reference/mfa/challenge)."""
        body = await self._call("POST", f"/auth/factors/{quote(factor_id, safe='')}/challenge", {})
        if not isinstance(body, dict) or not isinstance(body.get("id"), str):
            raise unavailable()
        return str(body["id"])

    async def verify(self, challenge_id: str, code: str) -> bool:
        """POST /auth/challenges/{id}/verify answers {"valid": bool}."""
        path = f"/auth/challenges/{quote(challenge_id, safe='')}/verify"
        body = await self._call("POST", path, {"code": code})
        return isinstance(body, dict) and body.get("valid") is True


@dataclass
class LocalSecondFactors:
    """Local and CI runs: factors kept in memory (``enrol`` stands in for the provider's
    setup at first sign-in)."""

    _factors: dict[str, list[Factor]] = field(default_factory=dict)

    def enrol(self, subject: str, at: float | None = None) -> Factor:
        found = self._factors.setdefault(subject, [])
        factor = Factor(id=f"local_{len(found) + 1}", added_at=int(at or time.time()))
        found.append(factor)
        return factor

    async def factors(self, subject: str) -> list[Factor]:
        return list(self._factors.get(subject, []))

    async def remove_all(self, subject: str) -> int:
        return len(self._factors.pop(subject, []))

    # Local app codes: the right code is always "123456" (tests stand in for the app).
    LOCAL_APP_CODE = "123456"

    async def challenge(self, factor_id: str) -> str:
        return f"local_challenge_{factor_id}"

    async def verify(self, challenge_id: str, code: str) -> bool:
        return challenge_id.startswith("local_challenge_") and code == self.LOCAL_APP_CODE


def build_second_factors(settings: Settings) -> SecondFactors | None:
    if settings.two_step_provider == "workos" and settings.workos_api_key is not None:
        http = httpx.AsyncClient(timeout=settings.dependency_timeout_seconds * 4)
        return WorkOSSecondFactors(
            http, settings.workos_api_key.get_secret_value(), settings.workos_api_url
        )
    if settings.two_step_provider == "local":
        return LocalSecondFactors()
    return None


async def record_reset(maker: async_sessionmaker[AsyncSession], user_id: UUID, removed: int) -> int:
    """The reset goes into the activity history of each organization the person is an
    active member of, since its owners rely on their members' sign-in. Returns how many
    organizations were told."""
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
            await audit.record(
                session, ctx, "user.two_step_reset", "user", user_id, {"factors_removed": removed}
            )
    return len(orgs)
