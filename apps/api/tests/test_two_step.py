"""Two-step sign-in in Preferences (mos.iam.two_step): it is required for everyone at the
sign-in provider; the app shows that a person's authenticator app is set up and resets it
for a new phone after a fresh sign-in."""

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.iam import two_step
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, token
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org


def test_settings_refuse_a_local_provider_when_hosted_and_workos_without_a_key() -> None:
    with pytest.raises(ValueError, match="local and CI only"):
        Settings(
            environment="staging",
            av_scanner="clamd",
            embedding_provider="bedrock_cohere",
            execution_token_secret=SecretStr("s" * 40),
            two_step_provider="local",
        )
    with pytest.raises(ValueError, match="MOS_WORKOS_API_KEY"):
        Settings(environment="ci", two_step_provider="workos")
    assert two_step.build_second_factors(Settings(environment="ci")) is None


# --- WorkOS -----------------------------------------------------------------------------


class FakeWorkOS:
    def __init__(self, *, status: int = 200) -> None:
        self.status = status
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.raw_path.decode().split("?")[0]))
        assert request.headers["authorization"] == "Bearer sk_test"
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "nope"})
        if request.method == "GET":
            assert request.url.params["limit"] == "100"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "f1", "type": "totp", "created_at": "2026-12-20T10:00:00.000Z"},
                        {"id": "f2", "type": "sms", "created_at": "2026-12-20T09:00:00.000Z"},
                        {"id": "f3", "type": "totp"},
                    ],
                    "list_metadata": {"before": None, "after": None},
                },
            )
        return httpx.Response(200)


def workos(fake: FakeWorkOS) -> two_step.WorkOSSecondFactors:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return two_step.WorkOSSecondFactors(http, "sk_test", "https://api.workos.test/")


async def test_workos_lists_only_authenticator_factors() -> None:
    fake = FakeWorkOS()
    found = await workos(fake).factors("user_01/x")
    when = int(datetime(2026, 12, 20, 10, tzinfo=UTC).timestamp())
    assert found == [two_step.Factor("f1", when)]
    assert fake.calls == [("GET", "/user_management/users/user_01%2Fx/auth_factors")]


async def test_workos_reset_removes_each_factor() -> None:
    fake = FakeWorkOS()
    assert await workos(fake).remove_all("u") == 1
    assert fake.calls[-1] == ("DELETE", "/auth/factors/f1")


async def test_workos_trouble_is_a_503() -> None:
    with pytest.raises(ProblemError) as raised:
        await workos(FakeWorkOS(status=500)).factors("u")
    assert (raised.value.status, raised.value.code) == (503, "two_step_unavailable")


# --- the API --------------------------------------------------------------------------------


@pytest.fixture
def factors() -> two_step.LocalSecondFactors:
    return two_step.LocalSecondFactors()


@pytest.fixture
async def client(
    test_db: DbHandles, factors: two_step.LocalSecondFactors
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci", two_step_provider="local", step_up_provider_requires_mfa=True
    )
    async for c in make_client(test_db, settings=settings, second_factors=factors):
        yield c


def signed_in(sub: str, ago: int = 0) -> dict[str, str]:
    """A WorkOS-like sign-in ``ago`` seconds ago: its token says nothing about the factor."""
    return {"Authorization": f"Bearer {token(sub, auth_time=int(time.time()) - ago)}"}


async def resets(test_db: DbHandles, org: Org) -> list[AuditEvent]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "user.two_step_reset")
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.integration
async def test_the_card_shows_it_is_on_and_since_when(
    client: AsyncClient, factors: two_step.LocalSecondFactors
) -> None:
    org = await make_org(client)
    off = (await client.get("/api/v1/me/two-step", headers=auth(org.owner))).json()
    assert off == {"available": True, "on": False, "since": None, "required_for_everyone": True}
    factors.enrol(org.owner, at=datetime(2026, 12, 20, 6, 40, tzinfo=UTC).timestamp())
    on = (await client.get("/api/v1/me/two-step", headers=auth(org.owner))).json()
    assert (on["on"], on["since"]) == (True, "2026-12-20T06:40:00Z")


@pytest.mark.integration
async def test_a_reset_needs_a_fresh_sign_in_and_is_recorded(
    client: AsyncClient, test_db: DbHandles, factors: two_step.LocalSecondFactors
) -> None:
    org = await make_org(client)
    url = "/api/v1/me/two-step/reset"
    none = await client.post(url, headers=signed_in(org.owner))
    assert (none.status_code, none.json()["code"]) == (409, "two_step_not_set_up")
    factors.enrol(org.owner)
    stale = await client.post(url, headers=signed_in(org.owner, ago=900))
    assert (stale.status_code, stale.json()["code"]) == (401, "insufficient_user_authentication")
    assert await factors.factors(org.owner) != []
    done = await client.post(url, headers=signed_in(org.owner, ago=30))
    assert done.status_code == 204, done.text
    assert await factors.factors(org.owner) == []
    events = await resets(test_db, org)
    assert [(e.entity_type, e.data) for e in events] == [("user", {"factors_removed": 1})]
    # Someone else's app is untouched, and their organization hears nothing.
    other = await make_org(client)
    factors.enrol(other.owner)
    assert await factors.factors(other.owner) != []
    assert await resets(test_db, other) == []


@pytest.mark.integration
async def test_not_shown_without_a_provider(test_db: DbHandles) -> None:
    async for c in make_client(test_db):
        org = await make_org(c)
        status = (await c.get("/api/v1/me/two-step", headers=auth(org.owner))).json()
        assert status["available"] is False
        reset = await c.post("/api/v1/me/two-step/reset", headers=signed_in(org.owner))
        assert (reset.status_code, reset.json()["code"]) == (404, "two_step_not_offered")
