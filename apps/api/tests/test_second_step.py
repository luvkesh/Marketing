"""The second step of signing in by app, text or WhatsApp code (mos.iam.second_step): codes
are hashed, expire, work once, stop after five wrong tries, are limited per person, are
the person's own, and changes to them are recorded."""

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, update

from mos.api.deps import Principal
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session, user_session
from mos.core.errors import ProblemError
from mos.iam import code_senders, second_step, two_step
from mos.iam.models import SecondStepChallenge
from tests.conftest import DbHandles
from tests.helpers import make_client, token, user_id_of
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

BEARER = "cloud-api-stand-in"
HOSTED: dict[str, Any] = {
    "environment": "staging",
    "av_scanner": "clamd",
    "embedding_provider": "bedrock_cohere",
    "execution_token_secret": SecretStr("s" * 40),
    "contact_hash_key": SecretStr("k" * 40),
}


def test_settings_refuse_half_set_up_senders() -> None:
    with pytest.raises(ValueError, match="local and CI only"):
        Settings(**HOSTED, second_step_whatsapp="local")
    with pytest.raises(ValueError, match="ORIGINATION"):
        Settings(environment="ci", second_step_sms="aws")
    with pytest.raises(ValueError, match="contain"):
        Settings(
            environment="ci",
            second_step_sms="aws",
            second_step_sms_origination="AUTOGX",
            second_step_sms_text="Your code",
        )
    with pytest.raises(ValueError, match="phone number id"):
        Settings(environment="ci", second_step_whatsapp="meta")
    assert code_senders.build_senders(Settings(environment="ci")) == {}
    with pytest.raises(ValueError, match="LOCAL_CODE_FILE"):
        Settings(**HOSTED, second_step_local_code_file="codes.txt")


async def test_local_codes_can_be_read_from_a_file_by_browser_tests(tmp_path: Path) -> None:
    path = tmp_path / "codes.txt"
    settings = Settings(
        environment="ci",
        second_step_sms="local",
        second_step_whatsapp="local",
        second_step_local_code_file=str(path),
    )
    senders = code_senders.build_senders(settings)
    await senders["sms"].send("+919876543210", "042517")
    await senders["whatsapp"].send("+14155550100", "777111")
    assert path.read_text().splitlines() == ["+919876543210 042517", "+14155550100 777111"]


def test_phone_numbers_are_full_international_numbers() -> None:
    assert second_step.normalize_phone("+91 98765-43210") == "+919876543210"
    assert second_step.normalize_phone("0044 (20) 7946 0958") == "+442079460958"
    for bad in ("9876543210", "+0123456789", "+91abc", "+1234"):
        with pytest.raises(ProblemError):
            second_step.normalize_phone(bad)
    assert second_step.mask("+919876543210") == "•••• 3210"


# --- senders ----------------------------------------------------------------------------


async def test_whatsapp_sends_the_authentication_template() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    sender = code_senders.WhatsAppCodeSender(
        http,
        api_url="https://graph.facebook.com/v26.0",
        phone_number_id="1055",
        token=BEARER,
        template="sign_in_code",
        language="en",
    )
    await sender.send("+919876543210", "042517")
    (request,) = seen
    assert str(request.url) == "https://graph.facebook.com/v26.0/1055/messages"
    assert request.headers["authorization"] == f"Bearer {BEARER}"
    body = json.loads(request.content)
    assert (body["to"], body["type"], body["template"]["name"]) == (
        "919876543210",
        "template",
        "sign_in_code",
    )
    body_part, button = body["template"]["components"]
    assert body_part["parameters"] == [{"type": "text", "text": "042517"}]
    assert (button["sub_type"], button["index"], button["parameters"][0]["text"]) == (
        "url",
        "0",
        "042517",
    )

    failing = code_senders.WhatsAppCodeSender(
        httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(400))),
        api_url="https://graph.facebook.com/v26.0",
        phone_number_id="1055",
        token=BEARER,
        template="sign_in_code",
        language="en",
    )
    with pytest.raises(ProblemError) as caught:
        await failing.send("+919876543210", "042517")
    assert (caught.value.status, caught.value.code) == (503, "second_step_not_sent")


class FakeSms:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    def send_text_message(self, **kwargs: Any) -> dict[str, str]:
        if self.fail:
            raise RuntimeError("throttled")
        self.calls.append(kwargs)
        return {"MessageId": "m1"}


async def test_texts_are_transactional_and_carry_india_dlt_ids() -> None:
    settings = Settings(
        environment="ci",
        second_step_sms="aws",
        second_step_sms_origination="AUTOGX",
        second_step_sms_entity_id="1101",
        second_step_sms_template_id="1107",
    )
    client = FakeSms()
    sender = code_senders.SmsCodeSender(client, settings)
    await sender.send("+919876543210", "042517")
    await sender.send("+14155550100", "042517")
    india, us = client.calls
    assert india["MessageType"] == "TRANSACTIONAL"
    assert india["OriginationIdentity"] == "AUTOGX"
    assert india["MessageBody"].startswith("042517 is your AutoGrow X sign-in code.")
    assert india["DestinationCountryParameters"] == {
        "IN_ENTITY_ID": "1101",
        "IN_TEMPLATE_ID": "1107",
    }
    assert "DestinationCountryParameters" not in us
    with pytest.raises(ProblemError) as caught:
        await code_senders.SmsCodeSender(FakeSms(fail=True), settings).send("+91987654321", "1")
    assert caught.value.code == "second_step_not_sent"


async def test_workos_app_codes_are_checked_by_workos() -> None:
    calls: list[tuple[str, str, bytes]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.raw_path.decode(), request.content))
        if request.url.path.endswith("/challenge"):
            return httpx.Response(201, json={"id": "auth_challenge_1"})
        return httpx.Response(200, json={"challenge": {}, "valid": True})

    workos = two_step.WorkOSSecondFactors(
        httpx.AsyncClient(transport=httpx.MockTransport(answer)), "sk", "https://api.workos.com"
    )
    assert await workos.challenge("auth_factor_1") == "auth_challenge_1"
    assert await workos.verify("auth_challenge_1", "123456") is True
    assert [(m, p) for m, p, _ in calls] == [
        ("POST", "/auth/factors/auth_factor_1/challenge"),
        ("POST", "/auth/challenges/auth_challenge_1/verify"),
    ]
    assert json.loads(calls[1][2]) == {"code": "123456"}


# --- the API ----------------------------------------------------------------------------


@pytest.fixture
def factors() -> two_step.LocalSecondFactors:
    return two_step.LocalSecondFactors()


@pytest.fixture
def texts() -> code_senders.LocalCodeSender:
    return code_senders.LocalCodeSender()


@pytest.fixture
def whatsapp() -> code_senders.LocalCodeSender:
    return code_senders.LocalCodeSender()


@pytest.fixture
async def client(
    test_db: DbHandles,
    factors: two_step.LocalSecondFactors,
    texts: code_senders.LocalCodeSender,
    whatsapp: code_senders.LocalCodeSender,
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci", two_step_provider="local", step_up_provider_requires_mfa=True
    )
    senders: dict[code_senders.Channel, code_senders.CodeSender] = {
        "sms": texts,
        "whatsapp": whatsapp,
    }
    async for c in make_client(
        test_db, settings=settings, second_factors=factors, code_senders=senders
    ):
        yield c


def signed_in(sub: str, ago: int = 0) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(sub, auth_time=int(time.time()) - ago)}"}


def app_of(client: AsyncClient) -> FastAPI:
    transport = client._transport
    assert isinstance(transport, ASGITransport)
    app = transport.app
    assert isinstance(app, FastAPI)
    return app


async def events(test_db: DbHandles, org: Org) -> list[tuple[str, dict[str, Any]]]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action.like("user.second_step_%"))
            .order_by(AuditEvent.seq)
        )
        return [(e.action, e.data) for e in rows]


async def add_phone(
    client: AsyncClient, sub: str, sender: code_senders.LocalCodeSender, channel: str, number: str
) -> None:
    started = await client.post(
        "/api/v1/me/second-step/phone",
        json={"number": number, "channel": channel},
        headers=signed_in(sub),
    )
    assert started.status_code == 200, started.text
    code = sender.last_code(second_step.normalize_phone(number))
    done = await client.post(
        "/api/v1/me/second-step/phone/verify",
        json={"challenge_id": started.json()["challenge_id"], "code": code},
        headers=signed_in(sub),
    )
    assert done.status_code == 204, done.text


@pytest.mark.integration
async def test_a_number_is_kept_once_its_code_comes_back(
    client: AsyncClient, test_db: DbHandles, whatsapp: code_senders.LocalCodeSender
) -> None:
    org = await make_org(client)
    url = "/api/v1/me/second-step"
    empty = (await client.get(url, headers=signed_in(org.owner))).json()
    assert empty == {"methods": [], "channels": ["sms", "whatsapp"], "required_for_everyone": True}
    started = await client.post(
        url + "/phone",
        json={"number": "+91 98765 43210", "channel": "whatsapp"},
        headers=signed_in(org.owner),
    )
    assert started.status_code == 200, started.text
    assert (started.json()["sent_to"], started.json()["expires_in"]) == ("•••• 3210", 600)
    challenge = started.json()["challenge_id"]
    code = whatsapp.last_code("+919876543210")
    assert len(code) == 6
    assert code.isdigit()
    # Not kept before the code comes back, and the code is never stored as text.
    assert (await client.get(url, headers=signed_in(org.owner))).json()["methods"] == []
    async with user_session(await user_id_of(client, org.owner), test_db.app_maker) as session:
        row = await session.get(SecondStepChallenge, UUID(challenge))
        assert row is not None
        assert row.code_hash is not None
        assert code not in row.code_hash
        assert len(row.code_hash) == 64
    wrong = "000000" if code != "000000" else "111111"
    bad = await client.post(
        url + "/phone/verify",
        json={"challenge_id": challenge, "code": wrong},
        headers=signed_in(org.owner),
    )
    assert (bad.status_code, bad.json()["code"]) == (400, "second_step_code_wrong")
    good = await client.post(
        url + "/phone/verify",
        json={"challenge_id": challenge, "code": code},
        headers=signed_in(org.owner),
    )
    assert good.status_code == 204, good.text
    again = await client.post(
        url + "/phone/verify",
        json={"challenge_id": challenge, "code": code},
        headers=signed_in(org.owner),
    )
    assert again.status_code == 400  # once only
    methods = (await client.get(url, headers=signed_in(org.owner))).json()["methods"]
    assert [(m["method"], m["sent_to"]) for m in methods] == [("whatsapp", "•••• 3210")]
    assert await events(test_db, org) == [("user.second_step_added", {"method": "whatsapp"})]


@pytest.mark.integration
async def test_sign_in_by_text_code_marks_the_step_done_once(
    client: AsyncClient, test_db: DbHandles, texts: code_senders.LocalCodeSender
) -> None:
    org = await make_org(client)
    await add_phone(client, org.owner, texts, "sms", "+919876543210")
    passed: list[str] = []

    async def done(_request: Request, principal: Principal) -> None:
        passed.append(principal.subject)

    app_of(client).state.second_step_done = done
    listed = (await client.get("/api/v1/sign-in/second-step", headers=signed_in(org.owner))).json()
    assert [m["method"] for m in listed["methods"]] == ["sms"]
    started = await client.post(
        "/api/v1/sign-in/second-step/start", json={"method": "sms"}, headers=signed_in(org.owner)
    )
    assert started.status_code == 200, started.text
    body = {
        "challenge_id": started.json()["challenge_id"],
        "code": texts.last_code("+919876543210"),
    }
    url = "/api/v1/sign-in/second-step/verify"
    ok = await client.post(url, json=body, headers=signed_in(org.owner))
    assert ok.status_code == 204, ok.text
    assert passed == [org.owner]
    replay = await client.post(url, json=body, headers=signed_in(org.owner))
    assert replay.status_code == 400
    assert passed == [org.owner]
    # Someone else can't use another person's challenge, even with its code.
    other = await make_org(client)
    stolen = await client.post(url, json=body, headers=signed_in(other.owner))
    assert stolen.status_code == 400
    assert [a for a, _ in await events(test_db, org)] == [
        "user.second_step_added",
        "user.second_step_passed",
    ]


@pytest.mark.integration
async def test_five_wrong_tries_spend_the_code_and_old_codes_expire(
    client: AsyncClient, test_db: DbHandles, texts: code_senders.LocalCodeSender
) -> None:
    org = await make_org(client)
    await add_phone(client, org.owner, texts, "sms", "+919876543210")
    start = "/api/v1/sign-in/second-step/start"
    url = "/api/v1/sign-in/second-step/verify"
    started = await client.post(start, json={"method": "sms"}, headers=signed_in(org.owner))
    challenge = started.json()["challenge_id"]
    code = texts.last_code("+919876543210")
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        r = await client.post(
            url, json={"challenge_id": challenge, "code": wrong}, headers=signed_in(org.owner)
        )
        assert r.status_code == 400
    late = await client.post(
        url, json={"challenge_id": challenge, "code": code}, headers=signed_in(org.owner)
    )
    assert late.status_code == 400
    assert ("user.second_step_locked", {"method": "sms"}) in await events(test_db, org)

    started = await client.post(start, json={"method": "sms"}, headers=signed_in(org.owner))
    challenge = started.json()["challenge_id"]
    user_id = await user_id_of(client, org.owner)
    async with user_session(user_id, test_db.app_maker) as session:
        await session.execute(
            update(SecondStepChallenge)
            .where(SecondStepChallenge.id == UUID(challenge))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    expired = await client.post(
        url,
        json={"challenge_id": challenge, "code": texts.last_code("+919876543210")},
        headers=signed_in(org.owner),
    )
    assert expired.status_code == 400


@pytest.mark.integration
async def test_codes_are_limited_per_person(
    client: AsyncClient, texts: code_senders.LocalCodeSender
) -> None:
    org = await make_org(client)
    await add_phone(client, org.owner, texts, "sms", "+919876543210")  # one send
    start = "/api/v1/sign-in/second-step/start"
    for _ in range(2):
        ok = await client.post(start, json={"method": "sms"}, headers=signed_in(org.owner))
        assert ok.status_code == 200
    more = await client.post(start, json={"method": "sms"}, headers=signed_in(org.owner))
    assert (more.status_code, more.json()["code"]) == (429, "second_step_too_many")
    assert len(texts.sent) == 3
    # Another person has their own allowance.
    other = await make_org(client)
    first = await client.post(
        "/api/v1/me/second-step/phone",
        json={"number": "+919876500000", "channel": "sms"},
        headers=signed_in(other.owner),
    )
    assert first.status_code == 200


@pytest.mark.integration
async def test_changing_methods_needs_a_fresh_sign_in_and_keeps_one(
    client: AsyncClient,
    test_db: DbHandles,
    factors: two_step.LocalSecondFactors,
    texts: code_senders.LocalCodeSender,
) -> None:
    org = await make_org(client)
    factors.enrol(org.owner)
    url = "/api/v1/me/second-step"
    stale = await client.post(
        url + "/phone",
        json={"number": "+919876543210", "channel": "sms"},
        headers=signed_in(org.owner, ago=900),
    )
    assert (stale.status_code, stale.json()["code"]) == (401, "insufficient_user_authentication")
    await add_phone(client, org.owner, texts, "sms", "+919876543210")
    methods = (await client.get(url, headers=signed_in(org.owner))).json()["methods"]
    assert [m["method"] for m in methods] == ["app", "sms"]
    gone = await client.delete(url + "/phone/sms", headers=signed_in(org.owner, ago=900))
    assert gone.status_code == 401
    gone = await client.delete(url + "/phone/sms", headers=signed_in(org.owner))
    assert gone.status_code == 204, gone.text
    assert ("user.second_step_removed", {"method": "sms"}) in await events(test_db, org)
    # With only one way left it stays while two-step is required for everyone.
    await factors.remove_all(org.owner)
    await add_phone(client, org.owner, texts, "sms", "+919876543210")
    last = await client.delete(url + "/phone/sms", headers=signed_in(org.owner))
    assert (last.status_code, last.json()["code"]) == (409, "second_step_last_method")


@pytest.mark.integration
async def test_app_codes_and_a_first_number_at_sign_in(
    client: AsyncClient,
    factors: two_step.LocalSecondFactors,
    whatsapp: code_senders.LocalCodeSender,
) -> None:
    org = await make_org(client)
    passed: list[str] = []

    async def done(_request: Request, principal: Principal) -> None:
        passed.append(principal.subject)

    app_of(client).state.second_step_done = done
    base = "/api/v1/sign-in/second-step"
    no_app = await client.post(
        base + "/start", json={"method": "app"}, headers=signed_in(org.owner)
    )
    assert (no_app.status_code, no_app.json()["code"]) == (404, "second_step_method_not_set_up")
    # Someone with no method yet sets up a number at sign-in, which passes the step.
    started = await client.post(
        base + "/phone",
        json={"number": "+919876543210", "channel": "whatsapp"},
        headers=signed_in(org.owner),
    )
    assert started.status_code == 200, started.text
    code = whatsapp.last_code("+919876543210")
    first = await client.post(
        base + "/phone/verify",
        json={"challenge_id": started.json()["challenge_id"], "code": code},
        headers=signed_in(org.owner),
    )
    assert first.status_code == 204
    assert passed == [org.owner]
    again = await client.post(
        base + "/phone",
        json={"number": "+919876500000", "channel": "sms"},
        headers=signed_in(org.owner),
    )
    assert (again.status_code, again.json()["code"]) == (409, "second_step_already_set_up")
    # The app: the provider checks the code.
    factors.enrol(org.owner)
    app_start = await client.post(
        base + "/start", json={"method": "app"}, headers=signed_in(org.owner)
    )
    assert app_start.status_code == 200, app_start.text
    assert app_start.json()["sent_to"] is None
    ok = await client.post(
        base + "/verify",
        json={"challenge_id": app_start.json()["challenge_id"], "code": "123456"},
        headers=signed_in(org.owner),
    )
    assert ok.status_code == 204
    assert passed == [org.owner, org.owner]
