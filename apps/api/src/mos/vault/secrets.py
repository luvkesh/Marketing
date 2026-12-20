"""Keys we make ourselves and keep sealed (``vault_secret``, ADR-023).

Platform sign-ins (``mos.vault.service``) are opened only by the connector worker. These
keys are different: they exist to check what others send us (a brand's ingestion key, to
verify a signed request) or to hash what they send (the organization's customer reference
key), so the API itself opens them, and only them: their KMS encryption context names
their own purpose, and the API role's key policy allows unwrapping only for these purposes
(infra/terraform/staging/security.tf). Secrets never reach audit events, logs or reprs.

Opened keys are kept in memory for a few minutes, by secret id. A secret's bytes never
change, and whether it may still be used is read from its row on every call, so a revoked
key stops working at once.
"""

import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.vault.keys import Opener, Sealed, Sealer, VaultError
from mos.vault.models import VaultSecret

Purpose = Literal["ingestion_key", "customer_ref_key", "payment_webhook_key"]
FORMAT = 1
KEY_BYTES = 32
_CACHE_SECONDS = 600.0
_CACHE_MAX = 2048
_opened: dict[UUID, tuple[float, bytes]] = {}


class Keyring(Sealer, Opener, Protocol):
    """Seals and opens: what the API uses for these keys (``keys.build_secret_keyring``)."""


@dataclass(frozen=True)
class SecretStatus:
    """What can be shown about a key without opening it."""

    id: UUID
    organization_id: UUID
    brand_id: UUID | None
    purpose: str
    version: int
    status: str
    usable_until: datetime | None
    created_at: datetime
    created_by: UUID | None

    def usable(self, now: datetime) -> bool:
        if self.status == "active":
            return True
        return self.usable_until is not None and now < self.usable_until


def context(purpose: str, organization_id: UUID, secret_id: UUID) -> dict[str, str]:
    return {
        "purpose": purpose,
        "organization_id": str(organization_id),
        "secret_id": str(secret_id),
    }


def _aad(purpose: str, secret_id: UUID) -> bytes:
    return f"mos.vault.{purpose}.v{FORMAT}|{secret_id}".encode()


def _status(row: VaultSecret) -> SecretStatus:
    return SecretStatus(
        row.id,
        row.organization_id,
        row.brand_id,
        row.purpose,
        row.version,
        row.status,
        row.usable_until,
        row.created_at,
        row.created_by,
    )


def _remember(secret_id: UUID, value: bytes) -> None:
    if len(_opened) >= _CACHE_MAX:
        _opened.clear()
    _opened[secret_id] = (time.monotonic() + _CACHE_SECONDS, value)


async def _active(
    session: AsyncSession, purpose: Purpose, brand_id: UUID | None, *, lock: bool = False
) -> VaultSecret | None:
    stmt = select(VaultSecret).where(
        VaultSecret.purpose == purpose,
        VaultSecret.status == "active",
        VaultSecret.brand_id.is_(None) if brand_id is None else VaultSecret.brand_id == brand_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    found: VaultSecret | None = await session.scalar(stmt)
    return found


async def _seal_new(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: Keyring,
    purpose: Purpose,
    brand_id: UUID | None,
    version: int,
) -> tuple[VaultSecret, bytes]:
    value = os.urandom(KEY_BYTES)
    secret_id = uuid7()
    sealed = await keyring.seal(
        value, context(purpose, ctx.org_id, secret_id), _aad(purpose, secret_id)
    )
    row = VaultSecret(
        id=secret_id,
        organization_id=ctx.org_id,
        brand_id=brand_id,
        purpose=purpose,
        version=version,
        status="active",
        key_provider=sealed.provider,
        key_id=sealed.key_id,
        wrapped_key=sealed.wrapped_key,
        nonce=sealed.nonce,
        ciphertext=sealed.ciphertext,
        created_by=ctx.user_id,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    _remember(row.id, value)
    return row, value


async def issue(
    session: AsyncSession,
    ctx: OrgContext,
    keyring: Keyring,
    purpose: Purpose,
    *,
    brand_id: UUID | None,
    now: datetime,
    grace: timedelta,
) -> tuple[SecretStatus, SecretStatus | None, bytes]:
    """A new active key; the one it replaces (if any) is retired and stays usable for
    ``grace``. Returns the new key, the retired one and the new key's bytes (to be shown
    once, by the caller)."""
    previous = await _active(session, purpose, brand_id, lock=True)
    retired: SecretStatus | None = None
    version = 1
    if previous is not None:
        previous.status = "retired"
        previous.retired_at = now
        previous.usable_until = now + grace if grace > timedelta(0) else None
        version = previous.version + 1
        await session.flush()
        retired = _status(previous)
    row, value = await _seal_new(session, ctx, keyring, purpose, brand_id, version)
    await audit.record(
        session,
        ctx,
        "vault.secret_issued",
        "vault_secret",
        row.id,
        {
            "purpose": purpose,
            "brand_id": str(brand_id) if brand_id else None,
            "version": version,
            "key_provider": row.key_provider,
            "replaces": str(retired.id) if retired else None,
            "replaced_usable_until": (
                retired.usable_until.isoformat() if retired and retired.usable_until else None
            ),
        },
    )
    return _status(row), retired, value


async def ensure(
    session: AsyncSession, ctx: OrgContext, keyring: Keyring, purpose: Purpose
) -> tuple[UUID, bytes]:
    """The organization's active key of this purpose, made the first time it is needed
    (customer reference keys). Two callers at once get the same key."""
    row = await _active(session, purpose, None)
    if row is None:
        try:
            async with session.begin_nested():
                made, value = await _seal_new(session, ctx, keyring, purpose, None, 1)
            await audit.record(
                session,
                ctx,
                "vault.secret_issued",
                "vault_secret",
                made.id,
                {
                    "purpose": purpose,
                    "brand_id": None,
                    "version": 1,
                    "key_provider": made.key_provider,
                },
            )
            return made.id, value
        except IntegrityError:
            row = await _active(session, purpose, None)
            if row is None:  # pragma: no cover - the unique index said one exists
                raise
    return row.id, await _open_row(keyring, row)


async def opened(session: AsyncSession, keyring: Keyring, purpose: Purpose) -> bytes | None:
    """The organization's active key of this purpose, or None when it was never made: for
    readers that must not make one (nothing was ever hashed with a key that does not
    exist)."""
    row = await _active(session, purpose, None)
    return None if row is None else await _open_row(keyring, row)


async def retire(
    session: AsyncSession, ctx: OrgContext, secret_id: UUID, *, now: datetime, reason: str
) -> SecretStatus | None:
    """Stop a key working at once (also a retired one still in its grace period)."""
    row: VaultSecret | None = await session.scalar(
        select(VaultSecret).where(VaultSecret.id == secret_id).with_for_update()
    )
    if row is None:
        return None
    if row.status == "active":
        row.status = "retired"
        row.retired_at = now
    row.usable_until = None
    await session.flush()
    _opened.pop(row.id, None)
    await audit.record(
        session,
        ctx,
        "vault.secret_revoked",
        "vault_secret",
        row.id,
        {"purpose": row.purpose, "version": row.version, "reason": reason},
    )
    return _status(row)


async def status(session: AsyncSession, secret_id: UUID) -> SecretStatus | None:
    row = await session.get(VaultSecret, secret_id)
    return _status(row) if row is not None else None


async def listed(
    session: AsyncSession, purpose: Purpose, brand_id: UUID | None
) -> list[SecretStatus]:
    rows = await session.scalars(
        select(VaultSecret)
        .where(
            VaultSecret.purpose == purpose,
            VaultSecret.brand_id.is_(None)
            if brand_id is None
            else VaultSecret.brand_id == brand_id,
        )
        .order_by(VaultSecret.version.desc())
    )
    return [_status(r) for r in rows]


async def _open_row(keyring: Keyring, row: VaultSecret) -> bytes:
    cached = _opened.get(row.id)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    sealed = Sealed(
        "aws_kms" if row.key_provider == "aws_kms" else "local",
        row.key_id,
        row.wrapped_key,
        row.nonce,
        row.ciphertext,
    )
    value = await keyring.open(
        sealed, context(row.purpose, row.organization_id, row.id), _aad(row.purpose, row.id)
    )
    if len(value) != KEY_BYTES:
        raise VaultError("refused", "the sealed key is not a key")
    _remember(row.id, value)
    return value


async def open_usable(
    session: AsyncSession, keyring: Keyring, secret_id: UUID, purpose: Purpose, *, now: datetime
) -> tuple[SecretStatus, bytes] | None:
    """The key and its bytes, when it exists in the session's organization, has this
    purpose and may still be used; None otherwise."""
    row = await session.get(VaultSecret, secret_id)
    if row is None or row.purpose != purpose:
        return None
    found = _status(row)
    if not found.usable(now):
        return None
    return found, await _open_row(keyring, row)


def shown_hex(value: bytes) -> str:
    """A key as the characters a person pastes into another system's "secret" field."""
    return value.hex()


async def signed_by_brand_key(
    session: AsyncSession,
    keyring: Keyring,
    purpose: Purpose,
    brand_id: UUID,
    body: bytes,
    signature: str,
    *,
    now: datetime,
) -> SecretStatus | None:
    """The brand's usable key of this purpose that signed ``body``, or None. The signature
    is the hex HMAC-SHA256 of the body with the key's shown characters (``shown_hex``), as a
    system that was given those characters makes it. The key never leaves this module."""
    given = signature.strip().lower()
    rows = await session.scalars(
        select(VaultSecret)
        .where(VaultSecret.purpose == purpose, VaultSecret.brand_id == brand_id)
        .order_by(VaultSecret.version.desc())
    )
    for row in rows:
        if not _status(row).usable(now):
            continue
        key = shown_hex(await _open_row(keyring, row)).encode()
        if hmac.compare_digest(hmac.new(key, body, hashlib.sha256).hexdigest(), given):
            return _status(row)
    return None
