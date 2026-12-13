"""Store, open and delete integration credentials.

``store`` runs in the API (the sign-in callback) and in the connector worker (token
refresh). ``reveal`` runs only in the connector worker, which hands the token to a
connector for one call and keeps it nowhere else. ``destroy`` runs when an account is
revoked. Secrets never reach audit events, logs or reprs: audit records only versions,
scopes and expiry.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mos.audit import service as audit
from mos.core.db import OrgContext
from mos.core.ids import uuid7
from mos.vault.keys import Opener, Sealed, Sealer, VaultError
from mos.vault.models import IntegrationCredential

PURPOSE = "integration_credential"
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

    version: int
    scopes: tuple[str, ...]
    expires_at: datetime | None
    has_refresh_token: bool
    key_provider: str
    stored_at: datetime


def context(organization_id: UUID, account_id: UUID) -> dict[str, str]:
    """The KMS encryption context: the data key opens only for this account."""
    return {
        "purpose": PURPOSE,
        "organization_id": str(organization_id),
        "integration_account_id": str(account_id),
    }


def _aad(credential_id: UUID, version: int) -> bytes:
    # Binds the ciphertext to its row and version: one copied to another row, or an older
    # version written back, does not open.
    return f"mos.vault.{PURPOSE}.v{FORMAT}|{credential_id}|{version}".encode()


def _status(row: IntegrationCredential) -> CredentialStatus:
    return CredentialStatus(
        row.version,
        tuple(row.scopes),
        row.expires_at,
        row.has_refresh_token,
        row.key_provider,
        row.updated_at,
    )


async def _row(session: AsyncSession, account_id: UUID) -> IntegrationCredential | None:
    found: IntegrationCredential | None = await session.scalar(
        select(IntegrationCredential)
        .where(IntegrationCredential.integration_account_id == account_id)
        .with_for_update()
    )
    return found


async def store(
    session: AsyncSession, ctx: OrgContext, sealer: Sealer, account_id: UUID, tokens: OAuthTokens
) -> CredentialStatus:
    """Seal ``tokens`` for the account, replacing what it held before. The caller checks
    the account may hold a credential (connected, not revoked); the database checks it
    belongs to the same organization."""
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

    row = await _row(session, account_id)
    credential_id = row.id if row is not None else uuid7()
    version = row.version + 1 if row is not None else 1
    sealed = await sealer.seal(
        plaintext, context(ctx.org_id, account_id), _aad(credential_id, version)
    )
    if row is None:
        row = IntegrationCredential(
            id=credential_id, organization_id=ctx.org_id, integration_account_id=account_id
        )
        session.add(row)
    row.kind = "oauth2"
    row.key_provider = sealed.provider
    row.key_id = sealed.key_id
    row.wrapped_key = sealed.wrapped_key
    row.nonce = sealed.nonce
    row.ciphertext = sealed.ciphertext
    row.scopes = list(tokens.scopes)
    row.expires_at = tokens.expires_at
    row.has_refresh_token = tokens.refresh_token is not None
    row.version = version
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
            "integration_account_id": str(account_id),
            "version": version,
            "scopes": list(tokens.scopes),
            "expires_at": tokens.expires_at.isoformat() if tokens.expires_at else None,
            "has_refresh_token": row.has_refresh_token,
            "key_provider": sealed.provider,
        },
    )
    return _status(row)


async def reveal(
    session: AsyncSession, ctx: OrgContext, opener: Opener, account_id: UUID
) -> OAuthTokens:
    """Open the account's credential for one platform call. Connector worker only (Semgrep
    rule ``mos-vault-open-only-in-worker``). Each KMS unwrap is in CloudTrail with the
    organization and account it was for."""
    row = await _row(session, account_id)
    if row is None or row.organization_id != ctx.org_id:
        raise VaultError("missing", "no credential is stored for this account")
    sealed = Sealed(
        "aws_kms" if row.key_provider == "aws_kms" else "local",
        row.key_id,
        row.wrapped_key,
        row.nonce,
        row.ciphertext,
    )
    plaintext = await opener.open(
        sealed, context(row.organization_id, account_id), _aad(row.id, row.version)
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


async def status(session: AsyncSession, account_id: UUID) -> CredentialStatus | None:
    row = await session.scalar(
        select(IntegrationCredential).where(
            IntegrationCredential.integration_account_id == account_id
        )
    )
    return _status(row) if row is not None else None


async def destroy(session: AsyncSession, ctx: OrgContext, account_id: UUID, reason: str) -> bool:
    """Delete the account's credential. Returns False when none was stored."""
    row = await _row(session, account_id)
    if row is None:
        return False
    credential_id, version = row.id, row.version
    await session.delete(row)
    await session.flush()
    await audit.record(
        session,
        ctx,
        "vault.credential_destroyed",
        "integration_credential",
        credential_id,
        {"integration_account_id": str(account_id), "version": version, "reason": reason},
    )
    return True
