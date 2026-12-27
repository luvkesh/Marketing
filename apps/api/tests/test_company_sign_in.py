"""Company sign-in (single sign-on, mos.iam.company_sign_in): a work email whose company
signs in through its own identity provider names the login provider's organization to sign
in at; any other address answers "not set up", the same whether WorkOS knows it or not."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from starlette.requests import Request

from mos.api import company_sign_in_routes
from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam import company_sign_in
from mos.main import create_app
from tests.conftest import DbHandles
from tests.helpers import make_client


def test_settings_refuse_a_local_provider_when_hosted_and_workos_without_a_key() -> None:
    with pytest.raises(ValueError, match="local and CI only"):
        Settings(
            environment="staging",
            av_scanner="clamd",
            embedding_provider="bedrock_cohere",
            execution_token_secret=SecretStr("s" * 40),
            company_sign_in_provider="local",
        )
    with pytest.raises(ValueError, match="MOS_WORKOS_API_KEY"):
        Settings(environment="ci", company_sign_in_provider="workos")
    assert company_sign_in.build_company_directory(Settings(environment="ci")) is None


@pytest.mark.parametrize(
    ("email", "domain"),
    [
        ("Asha@Acme.co.in", "acme.co.in"),
        ("  ravi@sub.example.com ", "sub.example.com"),
        ("no-at-sign", None),
        ("two@@example.com", None),
        ("a@localhost", None),
        ("a@-bad.com", None),
        ("a@" + "x" * 250 + ".com", None),
    ],
)
def test_domain_of(email: str, domain: str | None) -> None:
    assert company_sign_in.domain_of(email) == domain


def test_local_ids_look_like_workos_ids() -> None:
    org = company_sign_in.local_organization_id("acme.test")
    assert org.startswith("org_")
    assert len(org) == 30
    assert org[4:].isalnum()
    assert org[4:].isupper()
    assert org == company_sign_in.local_organization_id("acme.test")


# --- WorkOS -----------------------------------------------------------------------------


class FakeWorkOS:
    """Organizations: acme.test verified with an active connection, pending.test pending,
    noconn.test verified but without an active connection."""

    def __init__(self, *, status: int = 200) -> None:
        self.status = status
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk_test"
        path = request.url.path
        self.calls.append(path)
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "nope"})
        if path == "/organizations":
            domain = request.url.params["domains"]
            orgs = {
                "acme.test": ("org_ACME", "verified"),
                "pending.test": ("org_PENDING", "pending"),
                "noconn.test": ("org_NOCONN", "verified"),
            }
            if domain not in orgs:
                return httpx.Response(200, json={"object": "list", "data": []})
            org_id, state = orgs[domain]
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": org_id, "domains": [{"domain": domain, "state": state}]}],
                },
            )
        assert path == "/connections"
        assert request.url.params["state"] == "active"
        active = request.url.params["organization_id"] == "org_ACME"
        data = [{"id": "conn_1", "state": "active"}] if active else []
        return httpx.Response(200, json={"object": "list", "data": data})


def directory(fake: FakeWorkOS) -> company_sign_in.WorkOSCompanyDirectory:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return company_sign_in.WorkOSCompanyDirectory(http, "sk_test", "https://workos.test")


async def test_workos_names_only_verified_domains_with_an_active_connection() -> None:
    fake = FakeWorkOS()
    found = directory(fake)
    assert await found.organization_for("acme.test") == "org_ACME"
    assert await found.organization_for("pending.test") is None
    assert await found.organization_for("noconn.test") is None
    assert await found.organization_for("unknown.test") is None


async def test_workos_answers_are_kept_for_a_while() -> None:
    fake = FakeWorkOS()
    found = directory(fake)
    await found.organization_for("acme.test")
    await found.organization_for("acme.test")
    await found.organization_for("unknown.test")
    await found.organization_for("unknown.test")
    assert fake.calls == ["/organizations", "/connections", "/organizations"]


async def test_workos_failure_is_unavailable_and_not_kept() -> None:
    fake = FakeWorkOS(status=500)
    found = directory(fake)
    with pytest.raises(ProblemError) as raised:
        await found.organization_for("acme.test")
    assert raised.value.status == 503
    fake.status = 200
    assert await found.organization_for("acme.test") == "org_ACME"


# --- API --------------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        environment="ci",
        company_sign_in_provider="local",
        company_sign_in_local_domains=("acme.test",),
    )
    async for c in make_client(test_db, settings=settings):
        yield c


async def test_a_company_email_names_its_organization_without_signing_in(
    client: AsyncClient,
) -> None:
    resp = await client.post("/api/v1/sign-in/company", json={"email": "Asha@ACME.test"})
    assert resp.status_code == 200
    assert resp.json() == {"organization_id": company_sign_in.local_organization_id("acme.test")}


@pytest.mark.parametrize("email", ["ravi@other.test", "not an email"])
async def test_other_addresses_are_not_set_up(client: AsyncClient, email: str) -> None:
    resp = await client.post("/api/v1/sign-in/company", json={"email": email})
    assert resp.status_code == 404
    assert resp.json()["code"] == "company_sign_in_not_set_up"


def lookup_app(test_db: DbHandles, *domains: str) -> FastAPI:
    settings = Settings(
        environment="ci",
        company_sign_in_provider="local",
        company_sign_in_local_domains=domains,
    )
    return create_app(settings, {}, maker=test_db.app_maker, stock_libraries={})


@asynccontextmanager
async def from_client(app: FastAPI, ip: str) -> AsyncIterator[AsyncClient]:
    """A client that reaches the API from ``ip`` (as uvicorn reports it behind the web tier)."""
    transport = ASGITransport(app=app, client=(ip, 40_000))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def fresh_ip() -> str:
    """A client address of its own each run: the request budgets live in Redis between runs."""
    n = uuid4().int
    return f"10.{n % 250 + 1}.{(n >> 8) % 250 + 1}.{(n >> 16) % 250 + 1}"


async def lookup(c: AsyncClient, email: str) -> int:
    return (await c.post("/api/v1/sign-in/company", json={"email": email})).status_code


def test_a_client_is_counted_by_its_address_and_an_ipv6_one_by_its_64() -> None:
    def request(host: str | None) -> Request:
        return Request({"type": "http", "client": (host, 1) if host else None})

    assert company_sign_in_routes.client_of(request("203.0.113.7")) == "203.0.113.7"
    assert company_sign_in_routes.client_of(request("2001:db8:1:2:aaaa::1")) == (
        company_sign_in_routes.client_of(request("2001:db8:1:2:bbbb::9"))
    )
    assert company_sign_in_routes.client_of(request("2001:db8:1:2::1")) != (
        company_sign_in_routes.client_of(request("2001:db8:1:3::1"))
    )
    assert company_sign_in_routes.client_of(request("::ffff:203.0.113.7")) == "203.0.113.7"
    assert company_sign_in_routes.client_of(request(None)) == "unknown"


async def test_one_client_asks_about_one_domain_only_a_few_times(test_db: DbHandles) -> None:
    domain = f"{uuid4().hex}.test"
    app = lookup_app(test_db, domain)
    async with from_client(app, fresh_ip()) as c:
        for _ in range(company_sign_in_routes.LOOKUP_BURST):
            assert await lookup(c, f"a@{domain}") == 200
        resp = await c.post("/api/v1/sign-in/company", json={"email": f"b@{domain}"})
        assert resp.status_code == 429
        assert resp.headers["Retry-After"]
        # The same client may still ask about another domain.
        assert await lookup(c, f"a@x{domain}") == 404


async def test_one_client_running_out_does_not_lock_the_domain_for_everybody(
    test_db: DbHandles,
) -> None:
    """pub #5: a visitor spending a company's budget kept its people out of sign-in."""
    domain = f"{uuid4().hex}.test"
    app = lookup_app(test_db, domain)
    async with from_client(app, fresh_ip()) as attacker:
        for _ in range(company_sign_in_routes.LOOKUP_BURST + 5):
            await lookup(attacker, f"a@{domain}")
        assert await lookup(attacker, f"a@{domain}") == 429
    async with from_client(app, fresh_ip()) as employee:
        assert await lookup(employee, f"asha@{domain}") == 200


async def test_one_client_cannot_sweep_many_domains(test_db: DbHandles) -> None:
    """pub #5: each new domain had a fresh budget, so a sweep was never slowed."""
    app = lookup_app(test_db)
    async with from_client(app, fresh_ip()) as c:
        answers = [
            await lookup(c, f"a@{uuid4().hex}.test")
            for _ in range(company_sign_in_routes.CLIENT_LOOKUP_BURST + 1)
        ]
    assert answers[:-1] == [404] * company_sign_in_routes.CLIENT_LOOKUP_BURST
    assert answers[-1] == 429
    # Another client is not held up.
    async with from_client(app, fresh_ip()) as other:
        assert await lookup(other, f"a@{uuid4().hex}.test") == 404


async def test_a_domain_still_has_a_ceiling_for_everybody(test_db: DbHandles) -> None:
    domain = f"{uuid4().hex}.test"
    app = lookup_app(test_db, domain)
    ceiling = company_sign_in_routes.DOMAIN_LOOKUP_BURST
    per_client = company_sign_in_routes.LOOKUP_BURST
    answers: list[int] = []
    # The bucket refills while the test runs, so ask until it runs dry (well before twice).
    while 429 not in answers and len(answers) < 2 * ceiling:
        async with from_client(app, fresh_ip()) as c:
            answers += [await lookup(c, f"a@{domain}") for _ in range(per_client)]
    assert answers[:ceiling] == [200] * ceiling
    assert 429 in answers


async def test_not_offered_without_a_provider(test_db: DbHandles) -> None:
    async for c in make_client(test_db):
        resp = await c.post("/api/v1/sign-in/company", json={"email": "a@acme.test"})
        assert resp.status_code == 404
        assert resp.json()["code"] == "company_sign_in_not_offered"
