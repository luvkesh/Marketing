"""Company sign-in (single sign-on, mos.iam.company_sign_in): a work email whose company
signs in through its own identity provider names the login provider's organization to sign
in at; any other address answers "not set up", the same whether WorkOS knows it or not."""

from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from mos.core.config import Settings
from mos.core.errors import ProblemError
from mos.iam import company_sign_in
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


async def test_each_domain_has_a_small_request_budget(test_db: DbHandles) -> None:
    # A fresh domain each run: the request budget lives in Redis between runs.
    domain = f"{uuid4().hex}.test"
    settings = Settings(
        environment="ci",
        company_sign_in_provider="local",
        company_sign_in_local_domains=(domain,),
    )
    async for c in make_client(test_db, settings=settings):
        for _ in range(10):
            ok = await c.post("/api/v1/sign-in/company", json={"email": f"a@{domain}"})
            assert ok.status_code == 200
        resp = await c.post("/api/v1/sign-in/company", json={"email": f"b@{domain}"})
        assert resp.status_code == 429
        # Another domain has its own budget.
        other = await c.post("/api/v1/sign-in/company", json={"email": f"a@x{domain}"})
        assert other.status_code == 404


async def test_not_offered_without_a_provider(test_db: DbHandles) -> None:
    async for c in make_client(test_db):
        resp = await c.post("/api/v1/sign-in/company", json={"email": "a@acme.test"})
        assert resp.status_code == 404
        assert resp.json()["code"] == "company_sign_in_not_offered"
