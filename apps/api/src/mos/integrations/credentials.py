"""Access tokens for one platform call, in the connector worker only.

The worker opens an account's sealed sign-in (mos.vault), refreshes the access token with
the provider when it is about to expire (sealing the new one in its place), and hands the
access token to the connector inside ``Account`` for that call. Nothing else in the
product can open a sign-in: the API process seals and never opens (Semgrep rule
``mos-vault-open-only-in-worker`` limits opening to this module and the worker step).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from mos.connectors import oauth
from mos.connectors.sdk import AuthExpiredError, TokenProver, TransientError
from mos.core.config import Settings
from mos.core.db import OrgContext
from mos.integrations.models import IntegrationAccount
from mos.vault import service as vault
from mos.vault.keys import Opener, Sealer, VaultError, build_opener, build_sealer

# Refresh this long before the provider says the token ends, so a call never starts with
# a token that expires mid-way.
REFRESH_MARGIN = timedelta(minutes=5)


@dataclass(frozen=True)
class CredentialAccess:
    opener: Opener
    sealer: Sealer
    http: httpx.AsyncClient
    apps: dict[str, oauth.OAuthApp]


def worker_access(settings: Settings) -> CredentialAccess:
    """Built once by the connector worker (the connectors pool)."""
    return CredentialAccess(
        build_opener(settings),
        build_sealer(settings),
        httpx.AsyncClient(timeout=settings.oauth_timeout_seconds, follow_redirects=False),
        oauth.configured_apps(settings),
    )


def call_prover(access: CredentialAccess, provider_key: str) -> TokenProver | None:
    """Signs the connector's calls when the provider wants each one signed (Meta)."""
    provider = oauth.PROVIDERS.get(provider_key)
    app = access.apps.get(provider_key)
    if provider is None or app is None:
        return None
    return oauth.token_prover(provider, app)


async def access_token(
    session: AsyncSession,
    ctx: OrgContext,
    access: CredentialAccess,
    row: IntegrationAccount,
    provider_key: str,
    now: datetime,
) -> SecretStr:
    """The account's current access token, refreshed first if needed. Raises
    ``AuthExpiredError`` when a person must sign in again, ``TransientError`` when the key
    service or the provider is unavailable."""
    if row.credential_id is None:
        raise AuthExpiredError("this account has no sign-in; connect it again")
    try:
        tokens = await vault.reveal(session, ctx, access.opener, row.credential_id)
    except VaultError as exc:
        if exc.kind == "unavailable":
            raise TransientError(str(exc)) from None
        raise AuthExpiredError("the stored sign-in cannot be used; connect it again") from None
    if tokens.expires_at is None or tokens.expires_at - now > REFRESH_MARGIN:
        return tokens.access_token
    if tokens.refresh_token is None:
        raise AuthExpiredError("the sign-in has expired; connect it again")
    provider = oauth.PROVIDERS.get(provider_key)
    app = access.apps.get(provider_key)
    if provider is None or app is None:
        raise AuthExpiredError(f"{provider_key} sign-in is not set up; it cannot be refreshed")
    # invalid_grant (revoked, or unused for months) raises AuthExpiredError.
    grant = await oauth.refresh(
        access.http,
        provider,
        app,
        refresh_token=tokens.refresh_token,
        scopes=tokens.scopes,
        now=now,
    )
    await vault.replace(
        session,
        ctx,
        access.sealer,
        row.credential_id,
        vault.OAuthTokens(grant.access_token, grant.refresh_token, grant.expires_at, grant.scopes),
    )
    return grant.access_token
