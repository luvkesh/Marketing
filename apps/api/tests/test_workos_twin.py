"""The WorkOS stand-in behind the own sign-in screens' e2e runs (mos.iam.workos_twin)."""

import jwt
import pytest
from fastapi.testclient import TestClient

from mos.iam.workos_twin import CODE, create_app

KEY = "sk_test_twin"
CLIENT = "client_TWIN"


def _client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("MOS_ENVIRONMENT", "local")
    return TestClient(create_app(CLIENT, KEY))


def test_twin_refuses_to_run_outside_local_and_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOS_ENVIRONMENT", "staging")
    with pytest.raises(RuntimeError):
        create_app(CLIENT, KEY)


def test_twin_signs_in_with_email_check_and_two_step(monkeypatch: pytest.MonkeyPatch) -> None:
    twin = _client(monkeypatch)
    auth = {"Authorization": f"Bearer {KEY}"}
    made = twin.post(
        "/user_management/users", json={"email": "a@x.test", "password": "pw"}, headers=auth
    )
    assert made.status_code == 201
    grant = {"client_id": CLIENT, "client_secret": KEY}
    first = twin.post(
        "/user_management/authenticate",
        json={**grant, "grant_type": "password", "email": "a@x.test", "password": "pw"},
    ).json()
    assert first["code"] == "email_verification_required"
    wrong = twin.post(
        "/user_management/authenticate",
        json={
            **grant,
            "grant_type": "urn:workos:oauth:grant-type:email-verification:code",
            "pending_authentication_token": first["pending_authentication_token"],
            "code": "000000",
        },
    )
    assert wrong.json()["code"] == "invalid_one_time_code"
    verified = twin.post(
        "/user_management/authenticate",
        json={
            **grant,
            "grant_type": "urn:workos:oauth:grant-type:email-verification:code",
            "pending_authentication_token": first["pending_authentication_token"],
            "code": CODE,
        },
    ).json()
    assert verified["code"] == "mfa_enrollment"
    factor = twin.post(
        f"/user_management/users/{verified['user']['id']}/auth_factors",
        json={"type": "totp"},
        headers=auth,
    ).json()
    done = twin.post(
        "/user_management/authenticate",
        json={
            **grant,
            "grant_type": "urn:workos:oauth:grant-type:mfa-totp",
            "pending_authentication_token": verified["pending_authentication_token"],
            "authentication_challenge_id": factor["authentication_challenge"]["id"],
            "code": CODE,
        },
    ).json()
    keys = twin.get(f"/sso/jwks/{CLIENT}").json()["keys"]
    key = jwt.PyJWK(keys[0]).key
    claims = jwt.decode(
        done["access_token"], key, algorithms=["RS256"], options={"verify_aud": False}
    )
    assert claims["sub"] == verified["user"]["id"]
    assert claims["iss"].endswith(f"/user_management/{CLIENT}")
    assert claims["sid"].startswith("session_")
    again = twin.post(
        "/user_management/authenticate",
        json={**grant, "grant_type": "refresh_token", "refresh_token": done["refresh_token"]},
    ).json()
    sid = jwt.decode(
        again["access_token"], key, algorithms=["RS256"], options={"verify_aud": False}
    )["sid"]
    assert sid == claims["sid"]
