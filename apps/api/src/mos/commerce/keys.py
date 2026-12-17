"""A brand's ingestion keys: issued and rotated by an owner, shown once (backlog 7.6.1).

Issuing a key when the brand has one rotates it: the old key keeps working for ``GRACE``
(a day) so the brand's systems can switch, then stops. Revoking stops a key at once. The
vault audits each (``vault.secret_issued``, ``vault.secret_revoked``).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from mos.commerce import signing
from mos.core.db import OrgContext
from mos.vault import secrets

GRACE: Final = timedelta(hours=24)


@dataclass(frozen=True)
class Issued:
    key: secrets.SecretStatus
    secret: str
    replaced: secrets.SecretStatus | None


async def issue(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: secrets.Keyring,
    brand_id: UUID,
    *,
    now: datetime,
) -> Issued:
    key, replaced, value = await secrets.issue(
        session, ctx, keyring, "ingestion_key", brand_id=brand_id, now=now, grace=GRACE
    )
    return Issued(key, signing.shown(value), replaced)


async def listed(session: AsyncSession, brand_id: UUID) -> list[secrets.SecretStatus]:
    return await secrets.listed(session, "ingestion_key", brand_id)


async def revoke(
    session: AsyncSession, ctx: OrgContext, brand_id: UUID, key_id: UUID, *, now: datetime
) -> secrets.SecretStatus | None:
    found = await secrets.status(session, key_id)
    if found is None or found.purpose != "ingestion_key" or found.brand_id != brand_id:
        return None
    return await secrets.retire(session, ctx, key_id, now=now, reason="revoked by a person")


async def verified(
    session: AsyncSession,
    keyring: secrets.Keyring,
    brand_id: UUID,
    found: signing.Claimed,
    method: str,
    path: str,
    body: bytes,
    *,
    now: datetime,
) -> secrets.SecretStatus | None:
    """The key that signed the request, when the signature is good, fresh and made with a
    usable key of this brand; None otherwise."""
    if not signing.fresh(found.timestamp, now):
        return None
    opened = await secrets.open_usable(session, keyring, found.key_id, "ingestion_key", now=now)
    if opened is None:
        return None
    key, value = opened
    if key.brand_id != brand_id or not signing.valid(value, found, method, path, body):
        return None
    return key
