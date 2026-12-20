"""Optional two-step sign-in (mos.iam.two_step): a person turns on an authenticator app;
with it optional at the provider, sensitive changes and /admin need it on before the
sign-in, and turning it off needs a fresh sign-in with the code."""

import base64
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.iam import step_up, totp, two_step
from mos.iam.step_up import Authentication, StepUpPolicy
from tests.conftest import DbHandles
from tests.helpers import ADMIN_AUDIENCE, make_client, token
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
T = int(NOW.timestamp())
OPTIONAL = StepUpPolicy(max_age_seconds=300, enrolled_factor_counts=True)
KEY = b"k" * 32

# --- codes (RFC 6238 Appendix B, SHA-1 key "12345678901234567890", last six digits) ------

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("at", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_codes_match_rfc_6238(at: int, code: str) -> None:
    assert totp.code_at(RFC_SECRET, at) == code
    assert totp.verify(RFC_SECRET, code, at)


def test_one_step_either_side_counts() -> None:
    code = totp.code_at(RFC_SECRET, 1_000_000)
    assert totp.verify(RFC_SECRET, code, 1_000_000 + 30)
    assert totp.verify(RFC_SECRET, f" {code[:3]} {code[3:]} ", 1_000_000 - 30)
    assert not totp.verify(RFC_SECRET, code, 1_000_000 + 61)
    assert not totp.verify(RFC_SECRET, "12345", 1_000_000)
    assert not totp.verify(RFC_SECRET, "abcdef", 1_000_000)


def test_a_new_secret_and_its_link() -> None:
    secret = totp.new_secret()
    assert len(secret) == 32
    assert secret.isalnum()
    assert secret.upper() == secret
    assert totp.new_secret() != secret
    uri = totp.otpauth_uri(secret, "Super Grow OS", "asha@example.test")
    assert uri == (
        f"otpauth://totp/Super%20Grow%20OS:asha@example.test?secret={secret}&issuer=Super+Grow+OS"
    )


# --- setup tickets ------------------------------------------------------------------------


def test_a_ticket_opens_only_for_its_person_within_ten_minutes() -> None:
    ticket = two_step.issue_ticket(KEY, user_id="u1", secret=RFC_SECRET, now=1000)
    assert two_step.open_ticket(KEY, ticket, user_id="u1", now=1000 + 600) == RFC_SECRET
    for key, value, user, now in [
        (KEY, ticket, "u2", 1000),
        (KEY, ticket, "u1", 1000 + 601),
        (b"x" * 32, ticket, "u1", 1000),
        (KEY, ticket[:-2] + "AA", "u1", 1000),
        (KEY, "nonsense", "u1", 1000),
    ]:
        with pytest.raises(ProblemError) as raised:
            two_step.open_ticket(key, value, user_id=user, now=now)
        assert (raised.value.status, raised.value.code) == (410, "setup_expired")


# --- the rule -------------------------------------------------------------------------------


def test_a_factor_added_before_the_sign_in_counts() -> None:
    signed_in = Authentication(T - 60)
    step_up.require(signed_in, OPTIONAL, NOW, "x", factor_since=T - 3600)
    step_up.require(signed_in, OPTIONAL, NOW, "x", factor_since=T - 60)
    # Added after this sign-in: that sign-in never asked for it, so sign in again.
    with pytest.raises(ProblemError) as later:
        step_up.require(signed_in, OPTIONAL, NOW, "x", factor_since=T - 30)
    assert (later.value.status, later.value.code) == (401, "insufficient_user_authentication")
    # No factor: signing in again would not ask for a code, so say what to do instead.
    with pytest.raises(ProblemError) as none:
        step_up.require(signed_in, OPTIONAL, NOW, "budget.raise")
    assert (none.value.status, none.value.code) == (403, "two_step_required")
    assert none.value.detail == {"action": "budget.raise"}
    # An old sign-in is asked to sign in again first, factor or not.
    for since in (None, T - 3600):
        with pytest.raises(ProblemError) as stale:
            step_up.require(Authentication(T - 900), OPTIONAL, NOW, "x", factor_since=since)
        assert stale.value.status == 401


def test_without_the_option_factors_do_not_count() -> None:
    policy = StepUpPolicy(max_age_seconds=300)
    with pytest.raises(ProblemError) as raised:
        step_up.require(Authentication(T), policy, NOW, "x", factor_since=T - 3600)
    assert raised.value.status == 401
    # A token that names the second factor still counts with the option on.
    step_up.require(Authentication(T, None, ("mfa",)), OPTIONAL, NOW, "x")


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
    assert Settings(environment="ci", two_step_provider="local").two_step_needed_for_sensitive
    both = Settings(environment="ci", two_step_provider="local", step_up_provider_requires_mfa=True)
    assert not both.two_step_needed_for_sensitive
    assert not Settings(environment="ci").two_step_needed_for_sensitive


# --- WorkOS -----------------------------------------------------------------------------


class FakeWorkOS:
    def __init__(self, *, valid: bool = True, status: int = 200) -> None:
        self.valid, self.status = valid, status
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.raw_path.decode().split("?")[0], body))
        assert request.headers["authorization"] == "Bearer sk_test"
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "nope"})
        path = request.url.path
        if request.method == "GET" and path.endswith("/auth_factors"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "f1", "type": "totp", "created_at": "2026-12-20T10:00:00.000Z"},
                        {"id": "f2", "type": "sms", "created_at": "2026-12-20T09:00:00.000Z"},
                    ],
                    "list_metadata": {"before": None, "after": None},
                },
            )
        if request.method == "POST" and path.endswith("/auth_factors"):
            return httpx.Response(
                201,
                json={
                    "authentication_factor": {
                        "id": "f9",
                        "type": "totp",
                        "created_at": "2026-12-20T12:00:00.000Z",
                    },
                    "authentication_challenge": {"id": "c9", "authentication_factor_id": "f9"},
                },
            )
        if request.method == "POST" and path == "/auth/challenges/c9/verify":
            return httpx.Response(200, json={"challenge": {"id": "c9"}, "valid": self.valid})
        if request.method == "DELETE":
            return httpx.Response(200)
        raise AssertionError(path)


def workos(fake: FakeWorkOS) -> two_step.WorkOSSecondFactors:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return two_step.WorkOSSecondFactors(http, "sk_test", "https://api.workos.test/")


async def test_workos_lists_only_authenticator_factors() -> None:
    fake = FakeWorkOS()
    found = await workos(fake).factors("user_01/x")
    assert found == [two_step.Factor("f1", int(datetime(2026, 12, 20, 10, tzinfo=UTC).timestamp()))]
    assert fake.calls[0][:2] == ("GET", "/user_management/users/user_01%2Fx/auth_factors")


async def test_workos_gets_our_secret_and_the_same_code() -> None:
    fake = FakeWorkOS()
    factor = await workos(fake).add(
        "user_01", secret=RFC_SECRET, issuer="Super Grow OS", account="a@b.test", code="123456"
    )
    assert factor.id == "f9"
    assert fake.calls == [
        (
            "POST",
            "/user_management/users/user_01/auth_factors",
            {
                "type": "totp",
                "totp_issuer": "Super Grow OS",
                "totp_user": "a@b.test",
                "totp_secret": RFC_SECRET,
            },
        ),
        ("POST", "/auth/challenges/c9/verify", {"code": "123456"}),
    ]


async def test_workos_keeps_nothing_when_it_refuses_the_code() -> None:
    fake = FakeWorkOS(valid=False)
    with pytest.raises(ProblemError) as raised:
        await workos(fake).add("u", secret=RFC_SECRET, issuer="I", account="a", code="000000")
    assert raised.value.code == "invalid_code"
    assert fake.calls[-1][:2] == ("DELETE", "/auth/factors/f9")


async def test_workos_trouble_is_a_503() -> None:
    with pytest.raises(ProblemError) as raised:
        await workos(FakeWorkOS(status=500)).factors("u")
    assert (raised.value.status, raised.value.code) == (503, "two_step_unavailable")


async def test_workos_turning_off_removes_each_factor() -> None:
    fake = FakeWorkOS()
    assert await workos(fake).remove_all("u") == 1
    assert fake.calls[-1][:2] == ("DELETE", "/auth/factors/f1")


# --- the API --------------------------------------------------------------------------------

ADMIN = "platform-operator-2fa"


@pytest.fixture
def factors() -> two_step.LocalSecondFactors:
    return two_step.LocalSecondFactors()


@pytest.fixture
async def client(
    test_db: DbHandles,
    platform_maker: async_sessionmaker[AsyncSession],
    factors: two_step.LocalSecondFactors,
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci", two_step_provider="local", platform_admin_subjects=(ADMIN,)
    )
    async for c in make_client(
        test_db, settings=settings, platform_maker=platform_maker, second_factors=factors
    ):
        yield c


def signed_in(sub: str, ago: int = 0, *, aud: str | None = None) -> dict[str, str]:
    """A sign-in ``ago`` seconds ago that says nothing about a second factor (WorkOS)."""
    when = int(time.time()) - ago
    signed = token(sub, auth_time=when, aud=aud) if aud else token(sub, auth_time=when)
    return {"Authorization": f"Bearer {signed}"}


async def turn_on(client: AsyncClient, sub: str) -> dict[str, object]:
    setup = await client.post("/api/v1/me/two-step/setup", headers=signed_in(sub))
    assert setup.status_code == 200, setup.text
    body = setup.json()
    secret = body["secret"].replace(" ", "")
    code = totp.code_at(secret, time.time())
    on = await client.post(
        "/api/v1/me/two-step", json={"ticket": body["ticket"], "code": code}, headers=signed_in(sub)
    )
    assert on.status_code == 201, on.text
    result: dict[str, object] = on.json()
    return result


async def two_step_events(test_db: DbHandles, org: Org) -> list[AuditEvent]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action.like("user.two_step_%"))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.integration
async def test_a_person_turns_it_on_with_their_first_code(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    status = (await client.get("/api/v1/me/two-step", headers=signed_in(org.owner))).json()
    assert status == {
        "available": True,
        "on": False,
        "since": None,
        "required_for_everyone": False,
        "needed_for_sensitive": True,
    }
    setup = (await client.post("/api/v1/me/two-step/setup", headers=signed_in(org.owner))).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/Super%20Grow%20OS:")
    assert setup["qr_svg_data_uri"].startswith("data:image/svg+xml;base64,")
    assert setup["expires_in_seconds"] == 600
    right = totp.code_at(setup["secret"].replace(" ", ""), time.time())
    wrong_code = "000000" if right != "000000" else "111111"
    wrong = await client.post(
        "/api/v1/me/two-step",
        json={"ticket": setup["ticket"], "code": wrong_code},
        headers=signed_in(org.owner),
    )
    assert (wrong.status_code, wrong.json()["code"]) == (422, "invalid_code")
    assert (await client.get("/api/v1/me/two-step", headers=signed_in(org.owner))).json()[
        "on"
    ] is False
    # Someone else's ticket is no use.
    other = await make_org(client)
    stolen = await client.post(
        "/api/v1/me/two-step",
        json={"ticket": setup["ticket"], "code": "123456"},
        headers=signed_in(other.owner),
    )
    assert (stolen.status_code, stolen.json()["code"]) == (410, "setup_expired")

    on = await turn_on(client, other.owner)
    assert on["on"] is True
    assert on["since"] is not None
    again = await client.post("/api/v1/me/two-step/setup", headers=signed_in(other.owner))
    assert (again.status_code, again.json()["code"]) == (409, "two_step_already_on")
    events = await two_step_events(test_db, other)
    assert [(e.action, e.entity_type, e.data) for e in events] == [
        ("user.two_step_on", "user", {"method": "app"})
    ]
    assert await two_step_events(test_db, org) == []


@pytest.mark.integration
async def test_sensitive_changes_need_it_on_before_the_sign_in(client: AsyncClient) -> None:
    org = await make_org(client)
    url = f"{org.base}/model-quotas/day"
    raise_it = {"limit_minor": 5_000, "reason": "launch week"}
    none = await client.put(url, json=raise_it, headers=signed_in(org.owner))
    assert (none.status_code, none.json()["code"]) == (403, "two_step_required")
    await turn_on(client, org.owner)
    # The sign-in before it was turned on never asked for the code.
    before = await client.put(url, json=raise_it, headers=signed_in(org.owner, ago=60))
    assert (before.status_code, before.json()["code"]) == (401, "insufficient_user_authentication")
    after = await client.put(url, json=raise_it, headers=signed_in(org.owner, ago=-2))
    assert (after.status_code, after.json()["limit_minor"]) == (200, 5_000), after.text


@pytest.mark.integration
async def test_turning_it_off_needs_a_fresh_sign_in(
    client: AsyncClient, test_db: DbHandles
) -> None:
    org = await make_org(client)
    # Off already: nothing to do.
    assert (
        await client.delete("/api/v1/me/two-step", headers=signed_in(org.owner))
    ).status_code == 204
    await turn_on(client, org.owner)
    stale = await client.delete("/api/v1/me/two-step", headers=signed_in(org.owner, ago=900))
    assert stale.status_code == 401
    off = await client.delete("/api/v1/me/two-step", headers=signed_in(org.owner, ago=-2))
    assert off.status_code == 204, off.text
    assert (await client.get("/api/v1/me/two-step", headers=signed_in(org.owner))).json()[
        "on"
    ] is False
    assert [e.action for e in await two_step_events(test_db, org)] == [
        "user.two_step_on",
        "user.two_step_off",
    ]


@pytest.mark.integration
async def test_admin_needs_it_on_before_the_sign_in(
    client: AsyncClient, factors: two_step.LocalSecondFactors
) -> None:
    refused = await client.get("/admin/v1/tenants", headers=signed_in(ADMIN, aud=ADMIN_AUDIENCE))
    assert (refused.status_code, refused.json()["code"]) == (403, "two_step_required")
    secret = totp.new_secret()
    await factors.add(
        ADMIN, secret=secret, issuer="I", account="a", code=totp.code_at(secret, time.time())
    )
    later = await client.get(
        "/admin/v1/tenants", headers=signed_in(ADMIN, ago=-2, aud=ADMIN_AUDIENCE)
    )
    assert later.status_code == 200, later.text


@pytest.mark.integration
async def test_when_everyone_must_use_it_it_cannot_be_turned_off(test_db: DbHandles) -> None:
    settings = Settings(
        environment="ci", two_step_provider="local", step_up_provider_requires_mfa=True
    )
    async for c in make_client(test_db, settings=settings):
        org = await make_org(c)
        status = (await c.get("/api/v1/me/two-step", headers=signed_in(org.owner))).json()
        assert (status["required_for_everyone"], status["needed_for_sensitive"]) == (True, False)
        off = await c.delete("/api/v1/me/two-step", headers=signed_in(org.owner))
        assert (off.status_code, off.json()["code"]) == (409, "two_step_required_for_everyone")


@pytest.mark.integration
async def test_not_offered_without_a_provider(test_db: DbHandles) -> None:
    async for c in make_client(test_db):
        org = await make_org(c)
        status = (await c.get("/api/v1/me/two-step", headers=signed_in(org.owner))).json()
        assert status["available"] is False
        setup = await c.post("/api/v1/me/two-step/setup", headers=signed_in(org.owner))
        assert (setup.status_code, setup.json()["code"]) == (404, "two_step_not_offered")
