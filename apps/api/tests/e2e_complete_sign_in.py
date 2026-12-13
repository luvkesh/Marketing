"""Completes a platform sign-in the browser started, for the browser tests (apps/web/e2e).

A browser test cannot sign in at Google. The web app sends the person to Google and the
test captures the state from that address; this script then completes that sign-in
through the real service, with Google's token endpoint and Admin API answered here, so the
account picker has properties to show. Test data only; it is not part of the product.

    uv run python -m tests.e2e_complete_sign_in <org id> <brand id> <state>

Prints the sign-in id.
"""

import asyncio
import sys
from datetime import UTC, datetime
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.connectors import oauth, registry
from mos.connectors.ga4 import GoogleAnalytics
from mos.core.config import get_settings
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.iam.models import Membership
from mos.iam.permissions import permissions_for
from mos.integrations import sign_in
from mos.integrations.models import IntegrationSignIn
from mos.vault.keys import build_sealer

SUMMARIES = {
    "accountSummaries": [
        {
            "account": "accounts/1001",
            "displayName": "E2E Travel",
            "propertySummaries": [
                {"property": "properties/2001", "displayName": "Main site"},
                {"property": "properties/2002", "displayName": "Blog"},
            ],
        }
    ]
}


def google(request: httpx.Request) -> httpx.Response:
    if str(request.url) == oauth.GOOGLE.token_url:
        return httpx.Response(
            200,
            json={
                "access_token": "e2e-access",
                "refresh_token": "e2e-refresh",
                "expires_in": 3599,
                "scope": " ".join(GoogleAnalytics.profile.oauth_scopes),
                "token_type": "Bearer",
            },
        )
    if request.url.host == "analyticsadmin.googleapis.com":
        return httpx.Response(200, json=SUMMARIES)
    return httpx.Response(404, json={"error": {"status": "NOT_FOUND"}})


async def complete(org_id: UUID, brand_id: UUID, state: str) -> str:
    http = httpx.AsyncClient(transport=httpx.MockTransport(google))
    registry.connectors()["ga4"] = GoogleAnalytics(http)
    settings = get_settings()
    apps = {
        "google": oauth.OAuthApp(
            settings.google_oauth_client_id or "e2e-client.apps.googleusercontent.com",
            settings.google_oauth_client_secret or SecretStr("e2e-placeholder"),
            settings.oauth_redirect_url,
        )
    }
    maker = get_sessionmaker()
    system = OrgContext(org_id=org_id, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        row = await session.scalar(
            select(IntegrationSignIn).where(
                IntegrationSignIn.brand_id == brand_id,
                IntegrationSignIn.state_hash == oauth.state_hash(state),
            )
        )
        if row is None:
            raise SystemExit("no sign-in with that state")
        role = await session.scalar(
            select(Membership.role).where(Membership.user_id == row.started_by)
        )
    if role is None:
        raise SystemExit("the person who started it is not a member")
    ctx = OrgContext(
        org_id=org_id,
        actor_type="user",
        actor_id=row.started_by,
        user_id=row.started_by,
        role=role,
        permissions=permissions_for(role),
    )
    deps = sign_in.SignInDeps(http, build_sealer(settings), apps)
    async with tenant_session(ctx, maker) as session:
        found = await sign_in.get_sign_in(session, ctx, brand_id, row.id)
        done = await sign_in.complete(
            session,
            ctx,
            deps,
            found,
            state=state,
            code="4/e2e-code",
            error=None,
            now=datetime.now(UTC),
        )
    if done.problem is not None:
        raise SystemExit(f"sign-in not completed: {done.problem.code}")
    await http.aclose()
    return str(row.id)


if __name__ == "__main__":
    print(asyncio.run(complete(UUID(sys.argv[1]), UUID(sys.argv[2]), sys.argv[3])))
