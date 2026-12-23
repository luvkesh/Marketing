"""MFA step-up (backlog 1.2.8): sensitive changes need a recent sign-in with a second factor,
asked for with the RFC 9470 challenge, and only once the change would otherwise go through."""

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import jwt
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.core.errors import ProblemError
from mos.iam import step_up
from mos.iam.auth import TokenVerifier
from mos.iam.step_up import Authentication, StepUpPolicy
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, make_client, token
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
T = int(NOW.timestamp())
POLICY = StepUpPolicy(max_age_seconds=300, acr_values=("urn:acr:mfa",), amr_values=("mfa", "otp"))
RULES = [
    {
        "id": "no-guarantees",
        "description": "Never promise guaranteed returns",
        "when": {"kind": "contains_terms", "terms": ["guaranteed"]},
        "effect": "deny",
    }
]


# --- the rule ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("auth_time", "acr", "amr", "ok"),
    [
        (T - 60, None, ("pwd", "mfa"), True),
        (T - 300, None, ("otp",), True),
        (T - 301, None, ("mfa",), False),  # too long ago
        (T + 30, None, ("mfa",), True),  # clock difference
        (T + 31, None, ("mfa",), False),  # dated in the future
        (None, None, ("mfa",), False),  # the token does not say when
        (T, "urn:acr:mfa", (), True),
        (T, "urn:acr:password", ("pwd",), False),
        (T, None, (), False),
    ],
)
def test_a_recent_second_factor_is_required(
    auth_time: int | None, acr: str | None, amr: tuple[str, ...], ok: bool
) -> None:
    assert step_up.satisfied(Authentication(auth_time, acr, amr), POLICY, NOW) is ok


def test_empty_lists_match_nothing() -> None:
    none = StepUpPolicy(acr_values=(), amr_values=())
    assert not step_up.satisfied(Authentication(T, "anything", ("mfa",)), none, NOW)


def test_the_challenge_follows_rfc_9470() -> None:
    with pytest.raises(ProblemError) as raised:
        step_up.require(Authentication(T - 900, None, ("mfa",)), POLICY, NOW, "model.quota_raise")
    problem = raised.value
    assert (problem.status, problem.code) == (401, "insufficient_user_authentication")
    assert problem.detail == {
        "action": "model.quota_raise",
        "max_age": 300,
        "acr_values": ["urn:acr:mfa"],
    }
    assert problem.headers == {
        "WWW-Authenticate": 'Bearer error="insufficient_user_authentication", '
        'error_description="A recent sign-in with a second factor is required", '
        'acr_values="urn:acr:mfa", max_age="300"'
    }


def test_tokens_say_how_the_person_signed_in() -> None:
    secret = "s" * 32
    verifier = TokenVerifier(
        issuer="mos-dev", audience="mos-api", key_resolver=lambda _t: secret, algorithms=("HS256",)
    )
    now = int(time.time())

    def claims(**extra: object) -> Authentication:
        body = {"iss": "mos-dev", "aud": "mos-api", "sub": "s", "iat": now, "exp": now + 60}
        body |= {"email": "a@example.test", **extra}
        return verifier.verify(jwt.encode(body, secret, algorithm="HS256")).authentication

    assert claims() == step_up.UNKNOWN
    assert claims(auth_time=now, acr="urn:x", amr=["pwd", "mfa", 3]) == Authentication(
        now, "urn:x", ("pwd", "mfa")
    )
    assert claims(auth_time=float(now), amr="otp") == Authentication(now, None, ("otp",))
    assert claims(auth_time=True, acr=5) == step_up.UNKNOWN


# --- the API -------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


def challenged(r: Response) -> bool:
    return (
        r.status_code == 401
        and r.json()["code"] == "insufficient_user_authentication"
        and r.headers["www-authenticate"].startswith(
            'Bearer error="insufficient_user_authentication"'
        )
    )


async def quota_events(test_db: DbHandles, org: Org) -> list[AuditEvent]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "model.quota_set")
            .order_by(AuditEvent.seq)
        )
        return list(rows)


@pytest.mark.integration
async def test_raising_a_spend_limit_needs_a_second_factor(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    url = f"{org.base}/model-quotas/day"
    raise_it = {"limit_minor": 5_000, "reason": "launch week"}
    refused = await client.put(url, json=raise_it, headers=auth(org.owner))
    assert challenged(refused), refused.text
    assert refused.json()["detail"]["action"] == "model.quota_raise"
    # Nothing was saved.
    assert await quota_events(test_db, org) == []
    day = (await client.get(f"{org.base}/model-quotas", headers=auth(org.owner))).json()[0]
    assert (day["limit_minor"], day["source"]) == (2_500, "default")

    stale = token(org.owner, auth_time=int(time.time()) - 600, amr=["pwd", "mfa"])
    old = await client.put(url, json=raise_it, headers={"Authorization": f"Bearer {stale}"})
    assert challenged(old)
    raised = await client.put(url, json=raise_it, headers=auth(org.owner, mfa=True))
    assert (raised.status_code, raised.json()["limit_minor"]) == (200, 5_000)

    # Lowering is always allowed: it only makes spending safer.
    lowered = await client.put(
        url, json={"limit_minor": 100, "reason": "slow down"}, headers=auth(org.owner)
    )
    assert (lowered.status_code, lowered.json()["limit_minor"]) == (200, 100)
    assert [e.data["limit_minor"] for e in await quota_events(test_db, org)] == [5_000, 100]


@pytest.mark.integration
async def test_people_who_may_not_change_it_are_refused_first(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    admin, _ = await add_member(test_db, org.org_id, org.owner_id, "admin")
    r = await client.put(
        f"{org.base}/model-quotas/day",
        json={"limit_minor": 10**6, "reason": "more"},
        headers=auth(admin),
    )
    assert r.status_code == 403
    _, viewer = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    members = f"{org.base}/members"
    owner_grant = await client.patch(
        f"{members}/{viewer}", json={"role": "owner"}, headers=auth(admin)
    )
    assert owner_grant.status_code == 403


@pytest.mark.integration
async def test_granting_a_privileged_role_needs_a_second_factor(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    _, member = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    url = f"{org.base}/members/{member}"
    assert challenged(await client.patch(url, json={"role": "approver"}, headers=auth(org.owner)))
    listed = (await client.get(f"{org.base}/members", headers=auth(org.owner))).json()
    assert next(m["role"] for m in listed if m["id"] == str(member)) == "viewer"
    marketer = await client.patch(url, json={"role": "marketer"}, headers=auth(org.owner))
    assert marketer.status_code == 200
    approver = await client.patch(url, json={"role": "approver"}, headers=auth(org.owner, mfa=True))
    assert (approver.status_code, approver.json()["role"]) == (200, "approver")


@pytest.mark.integration
async def test_a_new_policy_version_needs_a_second_factor(client: AsyncClient, org: Org) -> None:
    url = f"{org.base}/governance/policies"
    assert challenged(await client.put(url, json={"rules": RULES}, headers=auth(org.owner)))
    assert (await client.get(url, headers=auth(org.owner))).json()["current"] is None
    saved = await client.put(url, json={"rules": RULES}, headers=auth(org.owner, mfa=True))
    assert saved.status_code == 201
    # The same rules again change nothing, so no second factor is asked for.
    again = await client.put(url, json={"rules": RULES}, headers=auth(org.owner))
    assert (again.status_code, again.json()["version"]) == (200, 1)


@pytest.mark.integration
async def test_providers_that_report_an_acr(test_db: DbHandles) -> None:
    settings = Settings(
        environment="ci", step_up_acr_values=("urn:acr:mfa",), step_up_amr_values=()
    )
    async for api in make_client(test_db, settings=settings):
        org = await make_org(api)
        url = f"{org.base}/model-quotas/month"
        body = {"limit_minor": 90_000, "reason": "bigger month"}
        amr_only = await api.put(url, json=body, headers=auth(org.owner, mfa=True))
        assert challenged(amr_only)
        assert 'acr_values="urn:acr:mfa"' in amr_only.headers["www-authenticate"]
        with_acr = token(org.owner, auth_time=int(time.time()), acr="urn:acr:mfa")
        ok = await api.put(url, json=body, headers={"Authorization": f"Bearer {with_acr}"})
        assert ok.status_code == 200


@pytest.mark.integration
async def test_only_a_new_privileged_role_or_a_restore_asks_again(
    client: AsyncClient, test_db: DbHandles, org: Org
) -> None:
    """Keeping an admin's role while changing their brands grants nothing (no second factor);
    bringing a removed admin back gives the role again, so it asks, like granting it."""
    _, admin = await add_member(test_db, org.org_id, org.owner_id, "admin")
    url = f"{org.base}/members/{admin}"
    narrowed = await client.patch(
        url, json={"role": "admin", "brand_ids": [str(org.brand_id)]}, headers=auth(org.owner)
    )
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["brand_ids"] == [str(org.brand_id)]
    removed = await client.patch(url, json={"status": "revoked"}, headers=auth(org.owner))
    assert removed.status_code == 200
    assert challenged(await client.patch(url, json={"status": "active"}, headers=auth(org.owner)))
    listed = (await client.get(f"{org.base}/members", headers=auth(org.owner))).json()
    assert next(m["status"] for m in listed if m["id"] == str(admin)) == "revoked"
    back = await client.patch(url, json={"status": "active"}, headers=auth(org.owner, mfa=True))
    assert (back.status_code, back.json()["status"]) == (200, "active")
    # A removed viewer comes back without one.
    _, viewer = await add_member(test_db, org.org_id, org.owner_id, "viewer")
    vurl = f"{org.base}/members/{viewer}"
    assert (
        await client.patch(vurl, json={"status": "revoked"}, headers=auth(org.owner))
    ).status_code == 200
    assert (
        await client.patch(vurl, json={"status": "active"}, headers=auth(org.owner))
    ).status_code == 200
