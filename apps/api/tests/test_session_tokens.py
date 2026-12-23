"""The app's own sign-in screens (WorkOS API with our UI): the product API accepts WorkOS
session tokens for the same people as the hosted sign-in's tokens, and dates their sign-in
by the WorkOS session, so a refreshed token is not a fresh sign-in."""

import time
from collections.abc import AsyncIterator
from uuid import uuid4

import jwt
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis

from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam import auth as iam_auth
from mos.iam import sessions, two_step
from mos.iam.auth import EitherVerifier, SessionTokenVerifier, TokenVerifier, signed_with_one_of
from tests.conftest import DbHandles
from tests.helpers import AUDIENCE, ISSUER, KEY, OTHER_KEY, make_client, token

CLIENT = "client_01TESTENVIRONMENT0000000000"
SESSION_ISSUER = f"https://api.workos.test/user_management/{CLIENT}"


def session_token(sub: str, sid: str | None = "session_1", **overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": SESSION_ISSUER,
        "sub": sub,
        "client_id": CLIENT,
        "iat": now,
        "exp": now + 300,
    }
    if sid is not None:
        claims["sid"] = sid
    key = overrides.pop("key", KEY)
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "session_key"})  # type: ignore[arg-type]


def verifiers() -> tuple[TokenVerifier, SessionTokenVerifier]:
    hosted = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _t: KEY.public_key()
    )
    session = SessionTokenVerifier(
        issuer=SESSION_ISSUER,
        client_id=CLIENT,
        as_issuer=ISSUER,
        key_resolver=lambda _t: KEY.public_key(),
        email_lookup=lambda _t, sub: f"{sub}@example.test",
    )
    return hosted, session


def test_session_tokens_name_the_hosted_issuer_and_their_session() -> None:
    _, session = verifiers()
    claims = session.verify(session_token("user_A"))
    assert claims.issuer == ISSUER
    assert claims.subject == "user_A"
    assert claims.email == "user_a@example.test"
    assert claims.session_id == "session_1"
    # Never dated by iat: a refreshed token is minted now too.
    assert claims.authentication.auth_time is None


@pytest.mark.parametrize(
    "bad",
    [
        {"client_id": "client_SOMEONEELSE"},
        {"aud": AUDIENCE},
        {"iss": "https://api.workos.test/user_management/client_OTHER"},
        {"key": OTHER_KEY},
        {"exp": int(time.time()) - 3600},
    ],
)
def test_session_tokens_are_refused_when_not_ours(bad: dict[str, object]) -> None:
    _, session = verifiers()
    with pytest.raises(ProblemError) as raised:
        session.verify(session_token("user_A", "session_1", **bad))
    assert raised.value.status == 401


def test_a_session_token_without_a_session_is_refused() -> None:
    _, session = verifiers()
    with pytest.raises(ProblemError):
        session.verify(session_token("user_A", sid=None))


IS_SESSION = signed_with_one_of(lambda: {"session_key"})


def test_either_verifier_picks_by_signing_key() -> None:
    hosted, session = verifiers()
    either = EitherVerifier(hosted, session, IS_SESSION)
    assert either.verify(token("user_A")).session_id is None
    assert either.verify(session_token("user_A")).session_id == "session_1"
    with pytest.raises(ProblemError):
        either.verify("not a token")


def test_settings_need_the_api_key_and_a_client_id() -> None:
    with pytest.raises(ValueError, match="MOS_WORKOS_API_KEY"):
        Settings(environment="ci", auth_session_client_id=CLIENT)
    with pytest.raises(ValueError, match="client_"):
        Settings(environment="ci", auth_session_client_id="abc", workos_api_key=SecretStr("sk"))
    settings = Settings(
        environment="ci",
        auth_issuer=ISSUER,
        auth_session_client_id=CLIENT,
        workos_api_key=SecretStr("sk_test"),
        workos_api_url="https://api.workos.test",
    )
    assert iam_auth.session_issuer(settings) == SESSION_ISSUER
    assert isinstance(iam_auth.product_verifier(settings), EitherVerifier)
    assert isinstance(
        iam_auth.product_verifier(Settings(environment="ci", auth_issuer=ISSUER)), TokenVerifier
    )


async def test_a_session_is_dated_when_first_seen() -> None:
    redis = Redis.from_url(str(Settings(environment="ci").redis_url))
    sid = f"session_{uuid4().hex}"
    assert await sessions.signed_in_at(redis, sid, now=1000) == 1000
    assert await sessions.signed_in_at(redis, sid, now=5000) == 1000
    await redis.aclose()


FACTORS = two_step.LocalSecondFactors()


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    hosted, session = verifiers()
    settings = Settings(
        environment="ci", two_step_provider="local", step_up_provider_requires_mfa=True
    )
    async for c in make_client(
        test_db,
        settings=settings,
        verifier=EitherVerifier(hosted, session, IS_SESSION),
        second_factors=FACTORS,
    ):
        yield c


async def test_both_kinds_of_token_are_the_same_person(client: AsyncClient) -> None:
    sub = f"user_{uuid4().hex}"
    hosted = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token(sub)}"})
    own = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {session_token(sub, sid=uuid4().hex)}"}
    )
    assert hosted.status_code == 200, hosted.text
    assert own.status_code == 200, own.text
    assert own.json()["id"] == hosted.json()["id"]


async def test_step_up_counts_a_new_session_and_not_a_refreshed_one(client: AsyncClient) -> None:
    sub = f"user_{uuid4().hex}"
    FACTORS.enrol(sub)
    url = "/api/v1/me/two-step/reset"
    # A session first seen an hour ago (its tokens refreshed since): not a recent sign-in.
    old = uuid4().hex
    redis = Redis.from_url(str(Settings(environment="ci").redis_url))
    await sessions.signed_in_at(redis, old, now=time.time() - 3600)
    await redis.aclose()
    refreshed = {"Authorization": f"Bearer {session_token(sub, sid=old)}"}
    stale = await client.post(url, headers=refreshed)
    assert (stale.status_code, stale.json()["code"]) == (401, "insufficient_user_authentication")
    # A session seen for the first time is a sign-in just now: step-up passes.
    fresh = {"Authorization": f"Bearer {session_token(sub, sid=uuid4().hex)}"}
    assert (await client.post(url, headers=fresh)).status_code == 204


async def test_a_second_step_is_remembered_per_session() -> None:
    redis = Redis.from_url(str(Settings(environment="ci").redis_url))
    sid = f"session_{uuid4().hex}"
    assert await sessions.second_step_done(redis, sid) is False
    await sessions.mark_second_step(redis, sid)
    assert await sessions.second_step_done(redis, sid) is True
    await redis.aclose()


@pytest.fixture
async def own_step_client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    hosted, session = verifiers()
    settings = Settings(
        environment="ci",
        second_step="own",
        auth_session_client_id=CLIENT,
        workos_api_key=SecretStr("sk_test"),
    )
    async for c in make_client(
        test_db, settings=settings, verifier=EitherVerifier(hosted, session, IS_SESSION)
    ):
        yield c


async def test_with_the_own_second_step_a_session_waits_for_its_code(
    own_step_client: AsyncClient,
) -> None:
    sub = f"user_{uuid4().hex}"
    sid = f"session_{uuid4().hex}"
    headers = {"Authorization": f"Bearer {session_token(sub, sid=sid)}"}
    # Before the code: only the second-step routes answer.
    waiting = await own_step_client.get("/api/v1/me", headers=headers)
    assert (waiting.status_code, waiting.json()["code"]) == (401, "second_step_required")
    methods = await own_step_client.get("/api/v1/sign-in/second-step", headers=headers)
    assert methods.status_code == 200, methods.text
    # The verify routes mark the session once the code is right (app.state.second_step_done).
    redis = Redis.from_url(str(Settings(environment="ci").redis_url))
    await sessions.mark_second_step(redis, sid)
    await redis.aclose()
    assert (await own_step_client.get("/api/v1/me", headers=headers)).status_code == 200
    # Another sign-in of the same person starts without it.
    other = {"Authorization": f"Bearer {session_token(sub, sid=f'session_{uuid4().hex}')}"}
    assert (await own_step_client.get("/api/v1/me", headers=other)).status_code == 401
    # The hosted page has no own second step, so its tokens are refused.
    hosted = await own_step_client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {token(sub)}"}
    )
    assert hosted.status_code == 401


def test_the_own_second_step_needs_the_own_sign_in_screens() -> None:
    with pytest.raises(ValueError, match="MOS_SECOND_STEP=own"):
        Settings(environment="ci", second_step="own")


async def test_with_the_own_second_step_a_fresh_session_counts_for_step_up(
    own_step_client: AsyncClient,
) -> None:
    """WorkOS session tokens carry no amr: the own second step, which the API checks for
    every request of the session, is the second factor (a fresh sign-in passes step-up)."""
    sub = f"user_{uuid4().hex}"
    FACTORS.enrol(sub)
    redis = Redis.from_url(str(Settings(environment="ci").redis_url))
    old = f"session_{uuid4().hex}"
    await sessions.signed_in_at(redis, old, now=time.time() - 3600)
    await sessions.mark_second_step(redis, old)
    fresh = f"session_{uuid4().hex}"
    await sessions.mark_second_step(redis, fresh)
    await redis.aclose()
    org = await own_step_client.post(
        "/api/v1/orgs",
        json={"name": "Own Co", "brand_name": "Main"},
        headers={"Authorization": f"Bearer {session_token(sub, sid=fresh)}"},
    )
    assert org.status_code == 201, org.text
    url = f"/api/v1/orgs/{org.json()['id']}/model-quotas/month"
    body = {"limit_minor": 90_000, "reason": "bigger month"}
    stale = await own_step_client.put(
        url, json=body, headers={"Authorization": f"Bearer {session_token(sub, sid=old)}"}
    )
    assert (stale.status_code, stale.json()["code"]) == (401, "insufficient_user_authentication")
    ok = await own_step_client.put(
        url, json=body, headers={"Authorization": f"Bearer {session_token(sub, sid=fresh)}"}
    )
    assert ok.status_code == 200, ok.text


async def test_a_workos_environment_that_requires_two_steps_counts_for_its_sessions(
    test_db: DbHandles,
) -> None:
    """MOS_AUTH_SESSION_REQUIRES_MFA: the own screens' sessions count as two-step sign-ins,
    while the other tokens on the same API still have to show their factor."""
    hosted, session = verifiers()
    settings = Settings(environment="ci", auth_session_requires_mfa=True)
    async for api in make_client(
        test_db, settings=settings, verifier=EitherVerifier(hosted, session, IS_SESSION)
    ):
        sub = f"user_{uuid4().hex}"
        own = {"Authorization": f"Bearer {session_token(sub, sid=f'session_{uuid4().hex}')}"}
        org = await api.post(
            "/api/v1/orgs", json={"name": "Own Co", "brand_name": "Main"}, headers=own
        )
        assert org.status_code == 201, org.text
        url = f"/api/v1/orgs/{org.json()['id']}/model-quotas/month"
        body = {"limit_minor": 90_000, "reason": "bigger month"}
        plain = token(sub, auth_time=int(time.time()), amr=["pwd"])
        hosted_try = await api.put(url, json=body, headers={"Authorization": f"Bearer {plain}"})
        assert (hosted_try.status_code, hosted_try.json()["code"]) == (
            401,
            "insufficient_user_authentication",
        )
        assert (await api.put(url, json=body, headers=own)).status_code == 200
