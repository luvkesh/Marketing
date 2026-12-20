"""Store, open and delete integration credentials (platform sign-ins).

``store`` runs in the API (the sign-in callback) and ``replace`` in the connector worker
(token refresh). ``reveal`` runs only in the connector worker, which hands the token to a
connector for one call and keeps it nowhere else. ``destroy`` runs when the last account
using a sign-in is revoked. Secrets never reach audit events, logs or reprs: audit records
only versions, scopes and expiry.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.vault.keys import Opener, Sealed, Sealer, VaultError
from mos.vault.models import IntegrationCredential

PURPOSE = "integration_credential"
# An OAuth grant, or a token a person pasted (mos.integrations.token_sign_in).
CredentialKind = Literal["oauth2", "api_token"]
FORMAT = 1
MAX_SECRET_BYTES = 16_384


@dataclass(frozen=True)
class OAuthTokens:
    """A platform sign-in. The tokens are ``SecretStr`` so they never print."""

    access_token: SecretStr
    refresh_token: SecretStr | None = None
    expires_at: datetime | None = None
    scopes: tuple[str, ...] = ()
    token_type: str = "Bearer"  # noqa: S105 - the OAuth token type name, not a secret


@dataclass(frozen=True)
class CredentialStatus:
    """What can be shown about a stored credential without opening it."""

    id: UUID
    brand_id: UUID
    provider: str
    version: int
    scopes: tuple[str, ...]
    expires_at: datetime | None
    has_refresh_token: bool
    key_provider: str
    stored_at: datetime
    # Whether we know whose grant it is at the provider (see ``other_holders``).
    subject_known: bool = False


def context(organization_id: UUID, credential_id: UUID) -> dict[str, str]:
    """The KMS encryption context: the data key opens only for this credential."""
    return {
        "purpose": PURPOSE,
        "organization_id": str(organization_id),
        "credential_id": str(credential_id),
    }


def _aad(credential_id: UUID, version: int) -> bytes:
    # Binds the ciphertext to its row and version: one copied to another row, or an older
    # version written back, does not open.
    return f"mos.vault.{PURPOSE}.v{FORMAT}|{credential_id}|{version}".encode()


def _status(row: IntegrationCredential) -> CredentialStatus:
    return CredentialStatus(
        row.id,
        row.brand_id,
        row.provider,
        row.version,
        tuple(row.scopes),
        row.expires_at,
        row.has_refresh_token,
        row.key_provider,
        row.updated_at,
        row.subject_hash is not None,
    )


def _plaintext(tokens: OAuthTokens) -> bytes:
    if not tokens.access_token.get_secret_value():
        raise ValueError("an access token is required")
    secret: dict[str, Any] = {
        "format": FORMAT,
        "access_token": tokens.access_token.get_secret_value(),
        "refresh_token": tokens.refresh_token.get_secret_value() if tokens.refresh_token else None,
        "token_type": tokens.token_type,
    }
    plaintext = json.dumps(secret, separators=(",", ":")).encode()
    if len(plaintext) > MAX_SECRET_BYTES:
        raise ValueError("the credential is larger than the vault accepts")
    return plaintext


async def _seal_into(
    session: AsyncSession,
    ctx: OrgContext,
    sealer: Sealer,
    row: IntegrationCredential,
    tokens: OAuthTokens,
    plaintext: bytes,
) -> CredentialStatus:
    sealed = await sealer.seal(plaintext, context(ctx.org_id, row.id), _aad(row.id, row.version))
    row.kind = row.kind or "oauth2"
    row.key_provider = sealed.provider
    row.key_id = sealed.key_id
    row.wrapped_key = sealed.wrapped_key
    row.nonce = sealed.nonce
    row.ciphertext = sealed.ciphertext
    row.scopes = list(tokens.scopes)
    row.expires_at = tokens.expires_at
    row.has_refresh_token = tokens.refresh_token is not None
    row.stored_by = ctx.user_id
    await session.flush()
    await session.refresh(row)
    await audit.record(
        session,
        ctx,
        "vault.credential_stored",
        "integration_credential",
        row.id,
        {
            "provider": row.provider,
            "version": row.version,
            "scopes": list(tokens.scopes),
            "expires_at": tokens.expires_at.isoformat() if tokens.expires_at else None,
            "has_refresh_token": row.has_refresh_token,
            "key_provider": sealed.provider,
        },
    )
    return _status(row)


async def store(
    session: AsyncSession,
    ctx: OrgContext,
    sealer: Sealer,
    tokens: OAuthTokens,
    *,
    brand_id: UUID,
    provider: str,
    subject_hash: str | None = None,
    kind: CredentialKind = "oauth2",
) -> CredentialStatus:
    """Seal a new sign-in for the brand. The database checks the brand is the caller's.
    ``kind`` is "api_token" for a token the person pasted (no refresh, no expiry known)."""
    plaintext = _plaintext(tokens)
    row = IntegrationCredential(
        id=uuid7(),
        organization_id=ctx.org_id,
        brand_id=brand_id,
        provider=provider,
        version=1,
        subject_hash=subject_hash,
        kind=kind,
    )
    session.add(row)
    return await _seal_into(session, ctx, sealer, row, tokens, plaintext)


async def _row(session: AsyncSession, credential_id: UUID) -> IntegrationCredential | None:
    found: IntegrationCredential | None = await session.scalar(
        select(IntegrationCredential)
        .where(IntegrationCredential.id == credential_id)
        .with_for_update()
    )
    return found


async def replace(
    session: AsyncSession,
    ctx: OrgContext,
    sealer: Sealer,
    credential_id: UUID,
    tokens: OAuthTokens,
) -> CredentialStatus:
    """Store refreshed tokens in place of the old ones, under a new data key."""
    plaintext = _plaintext(tokens)
    row = await _row(session, credential_id)
    if row is None:
        raise VaultError("missing", "no credential is stored under this id")
    row.version += 1
    return await _seal_into(session, ctx, sealer, row, tokens, plaintext)


async def reveal(
    session: AsyncSession, ctx: OrgContext, opener: Opener, credential_id: UUID
) -> OAuthTokens:
    """Open a credential for one platform call. Connector worker only (Semgrep rule
    ``mos-vault-open-only-in-worker``). Each KMS unwrap is in CloudTrail with the
    organization and credential it was for."""
    row = await _row(session, credential_id)
    if row is None or row.organization_id != ctx.org_id:
        raise VaultError("missing", "no credential is stored under this id")
    sealed = Sealed(
        "aws_kms" if row.key_provider == "aws_kms" else "local",
        row.key_id,
        row.wrapped_key,
        row.nonce,
        row.ciphertext,
    )
    plaintext = await opener.open(
        sealed, context(row.organization_id, row.id), _aad(row.id, row.version)
    )
    secret = json.loads(plaintext)
    if secret.get("format") != FORMAT:
        raise VaultError("refused", f"unknown credential format {secret.get('format')!r}")
    refresh = secret.get("refresh_token")
    return OAuthTokens(
        access_token=SecretStr(secret["access_token"]),
        refresh_token=SecretStr(refresh) if refresh else None,
        expires_at=row.expires_at,
        scopes=tuple(row.scopes),
        token_type=secret.get("token_type") or "Bearer",
    )


async def status(session: AsyncSession, credential_id: UUID) -> CredentialStatus | None:
    row = await session.get(IntegrationCredential, credential_id)
    return _status(row) if row is not None else None


async def other_holders(session: AsyncSession, credential_id: UUID) -> int | None:
    """How many other stored sign-ins, in any organization, are grants of the same person
    to the same provider. None when it is not known whose grant this one is. The count
    comes from a database function that returns nothing but the number."""
    row = await _row(session, credential_id)
    if row is None or row.subject_hash is None:
        return None
    count = await session.scalar(
        text("SELECT mos_sign_in_holders(:provider, :subject_hash, :id)"),
        {"provider": row.provider, "subject_hash": row.subject_hash, "id": row.id},
    )
    return int(count or 0)


async def destroy(session: AsyncSession, ctx: OrgContext, credential_id: UUID, reason: str) -> bool:
    """Delete a credential. The caller first detaches every account that used it (the
    foreign key refuses otherwise). Returns False when none was stored."""
    row = await _row(session, credential_id)
    if row is None:
        return False
    version, provider = row.version, row.provider
    await session.delete(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "vault.credential_destroyed",
        "integration_credential",
        credential_id,
        {"provider": provider, "version": version, "reason": reason},
    )
    return True
