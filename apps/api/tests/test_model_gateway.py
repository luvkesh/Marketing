"""Model gateway (backlog 2.1.1, 2.1.4; P2 exit criterion 7): exact prices, provider error
mapping, fallback only when a provider is unavailable, and every attempt in the ledger."""

import json
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import anthropic
import httpx2
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.model_gateway import pricing, routing
from mos.model_gateway.models import ModelUsage
from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.providers.bedrock import BedrockProvider
from mos.model_gateway.service import Gateway, UnknownTaskTypeError, build_gateway
from mos.model_gateway.types import (
    Completion,
    Message,
    ModelRequest,
    ProviderRejectedError,
    ProviderUnavailableError,
    Route,
    Usage,
)
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org

PRICES = pricing.standard_prices()
OPUS = Route("anthropic", "claude-opus-5-5")
REQUEST = ModelRequest("default", "You write marketing copy.", (Message("user", "Hello"),))


# --- prices --------------------------------------------------------------------------------


def test_published_prices_convert_to_exact_nanos() -> None:
    opus = PRICES.price("anthropic", "claude-opus-5-5")
    assert opus is not None
    assert opus.standard == pricing.Rates(4_000, 5_000, 8_000, 200, 20_000)
    haiku = PRICES.price("anthropic", "claude-haiku-5-5")
    assert haiku is not None
    assert haiku.standard.cache_read == 10
    # The pricing page's worked example: 50,000 input and 15,000 output tokens = $0.50,
    # and with 40,000 of the input read from cache = $0.348.
    assert opus.cost(Usage(input_tokens=50_000, output_tokens=15_000)) == 500_000_000
    cached = Usage(input_tokens=10_000, cache_read_tokens=40_000, output_tokens=15_000)
    assert opus.cost(cached) == 348_000_000


def test_long_prompts_pay_the_long_prompt_rates_for_the_whole_call() -> None:
    haiku = PRICES.price("anthropic", "claude-haiku-5-5")
    assert haiku is not None
    at_limit = Usage(input_tokens=60_000, cache_read_tokens=40_000, output_tokens=1_000)
    over = Usage(input_tokens=60_001, cache_read_tokens=40_000, output_tokens=1_000)
    assert haiku.cost(at_limit) == 60_000 * 100 + 40_000 * 10 + 1_000 * 500
    assert haiku.cost(over) == 60_001 * 500 + 40_000 * 50 + 1_000 * 2_500


def _table(**model: Any) -> dict[str, Any]:
    rates = {"input": "1", "cache_write_5m": "1", "cache_write_1h": "1", "cache_read": "1"}
    entry = {"provider": "p", "model": "m", **rates, "output": "1", **model}
    return {
        "version": 1,
        "currency": "USD",
        "source": "x",
        "read_on": "2026-12-13",
        "models": [entry],
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"input": "0.0001"}, "not a whole number of nanos"),
        ({"long_prompt_threshold": 10}, "long_prompt needs"),
    ],
)
def test_price_tables_are_checked(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        pricing.parse(_table(**change))
    twice = _table()
    twice["models"].append(dict(twice["models"][0]))
    with pytest.raises(ValueError, match="priced twice"):
        pricing.parse(twice)
    assert pricing.parse(_table(input="0.001")).prices[("p", "m")].standard.input == 1


def test_every_route_is_priced_and_configured() -> None:
    PRICES.require_routes(routing.standard_table().all_routes())
    table = routing.RoutingTable(1, {"default": (Route("anthropic", "claude-unpriced"),)})
    with pytest.raises(ValueError, match="no price for anthropic/claude-unpriced"):
        Gateway({"anthropic": Scripted()}, table, PRICES)
    with pytest.raises(ValueError, match="unconfigured providers: anthropic"):
        Gateway({}, routing.standard_table(), PRICES)


def test_fake_gateway_is_local_and_ci_only() -> None:
    build_gateway(Settings(environment="ci"))
    hosted = Settings(
        environment="staging",
        av_scanner="clamd",
        embedding_provider="bedrock_cohere",
        execution_token_secret=SecretStr("s" * 40),
    )
    with pytest.raises(ValueError, match="local and CI only"):
        build_gateway(hosted)
    with pytest.raises(ValueError, match="MOS_ANTHROPIC_API_KEY"):
        build_gateway(
            hosted.model_copy(update={"model_gateway": "anthropic", "anthropic_api_key": None})
        )
    keyed = hosted.model_copy(
        update={"model_gateway": "anthropic", "anthropic_api_key": SecretStr("sk-test")}
    )
    assert build_gateway(keyed) is not None


def test_claude_on_bedrock_backs_up_the_claude_api_at_the_same_price() -> None:
    """OD-08 (decided 2026-12-14): the Claude API first, Claude on Amazon Bedrock second."""
    table = routing.standard_table()
    assert [(r.provider, r.model) for r in table.for_task("default")] == [
        ("anthropic", "claude-opus-5-5"),
        ("bedrock", "global.anthropic.claude-opus-5-5"),
    ]
    assert PRICES.price("bedrock", "global.anthropic.claude-opus-5-5") == PRICES.price(
        "anthropic", "claude-opus-5-5"
    )


# --- the Claude API provider -------------------------------------------------------------


def _client(handler: Callable[[httpx2.Request], httpx2.Response]) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(
        api_key="sk-test",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )


def _message(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": "Monsoon fares "},
            {"type": "text", "text": "to Goa"},
        ],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 120,
            "output_tokens": 40,
            "cache_creation_input_tokens": 1_000,
            "cache_read_input_tokens": 2_000,
            "cache_creation": {"ephemeral_5m_input_tokens": 700, "ephemeral_1h_input_tokens": 300},
        },
    }
    body.update(overrides)
    return body


async def test_anthropic_provider_maps_requests_and_usage() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_message(), headers={"request-id": "req_123"})

    route = Route("anthropic", "claude-opus-5-5", effort="high", max_tokens=8_000)
    request = ModelRequest(
        "default",
        "Be brief.",
        (Message("user", "Hi"), Message("assistant", "Hello"), Message("user", "Fares?")),
    )
    completion = await AnthropicProvider(_client(handler)).complete(route, request)
    assert completion == Completion(
        text="Monsoon fares to Goa",
        stop_reason="end_turn",
        usage=Usage(
            120, 40, cache_write_5m_tokens=700, cache_write_1h_tokens=300, cache_read_tokens=2_000
        ),
        model="claude-opus-5-5",
        provider_request_id="req_123",
    )
    (body,) = sent
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == 8_000
    assert body["system"] == "Be brief."
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert body["output_config"] == {"effort": "high"}
    assert body["cache_control"] == {"type": "ephemeral"}
    # API version 2026-10-21 rejects sampling parameters; thinking stays the model default.
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(body)


async def test_anthropic_refusals_carry_their_category() -> None:
    refused = _message(
        content=[],
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": "declined"},
    )
    provider = AnthropicProvider(_client(lambda r: httpx2.Response(200, json=refused)))
    completion = await provider.complete(OPUS, REQUEST)
    assert (completion.stop_reason, completion.refusal_category, completion.text) == (
        "refusal",
        "cyber",
        "",
    )


def _error(status: int, kind: str) -> Callable[[httpx2.Request], httpx2.Response]:
    body = {"type": "error", "error": {"type": kind, "message": "nope"}, "request_id": "req_err"}
    return lambda request: httpx2.Response(status, json=body, headers={"request-id": "req_err"})


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (500, "api_error", "server_error"),
        (504, "timeout_error", "server_error"),
        (529, "overloaded_error", "overloaded"),
        (429, "rate_limit_error", "rate_limited"),
        (401, "authentication_error", "credentials"),
        (403, "permission_error", "credentials"),
        (404, "not_found_error", "model_not_found"),
        (402, "billing_error", "status_402"),
    ],
)
async def test_provider_outages_mean_try_the_next_route(
    status: int, kind: str, expected: str
) -> None:
    with pytest.raises(ProviderUnavailableError) as exc:
        await AnthropicProvider(_client(_error(status, kind))).complete(OPUS, REQUEST)
    assert exc.value.kind == expected
    assert "req_err" in exc.value.detail
    assert "Hello" not in exc.value.detail  # never the prompt


@pytest.mark.parametrize(
    ("status", "kind"), [(400, "invalid_request_error"), (413, "request_too_large")]
)
async def test_invalid_requests_are_rejected_without_fallback(status: int, kind: str) -> None:
    with pytest.raises(ProviderRejectedError) as exc:
        await AnthropicProvider(_client(_error(status, kind))).complete(OPUS, REQUEST)
    assert exc.value.kind == f"status_{status}"


# --- Claude on Amazon Bedrock --------------------------------------------------------------

BEDROCK_OPUS = Route("bedrock", "global.anthropic.claude-opus-5-5", effort="high", max_tokens=8_000)


def _bedrock(handler: Callable[[httpx2.Request], httpx2.Response]) -> BedrockProvider:
    return BedrockProvider(
        anthropic.AsyncAnthropicBedrock(
            aws_access_key="AKIDEXAMPLE",
            aws_secret_key="not-a-real-secret",  # noqa: S106 - signs requests to a mock
            aws_region="ap-south-1",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
        )
    )


async def test_bedrock_signs_and_sends_the_messages_request_to_the_global_profile() -> None:
    sent: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=_message(), headers={"x-amzn-requestid": "aws-req-1"})

    completion = await _bedrock(handler).complete(BEDROCK_OPUS, REQUEST)
    assert completion.text == "Monsoon fares to Goa"
    assert completion.usage.cache_read_tokens == 2_000
    (request,) = sent
    assert request.url.host == "bedrock-runtime.ap-south-1.amazonaws.com"
    assert request.url.path == "/model/global.anthropic.claude-opus-5-5/invoke"
    assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
    body = json.loads(request.content)
    assert body["anthropic_version"] == "2026-10-21"
    assert "model" not in body
    # No automatic caching on bedrock-runtime: the system prompt carries the breakpoint.
    assert "cache_control" not in body
    assert body["system"] == [
        {
            "type": "text",
            "text": "You write marketing copy.",
            "cache_control": {"type": "ephemeral"},
        }
    ]
    assert body["output_config"] == {"effort": "high"}
    assert body["max_tokens"] == 8_000


def _aws_error(status: int, kind: str) -> Callable[[httpx2.Request], httpx2.Response]:
    body = {"message": "Malformed input: You write marketing copy. Hello"}
    headers = {
        "x-amzn-errortype": f"{kind}:http://internal.amazon.com/coral/",
        "x-amzn-requestid": "aws-err",
    }
    return lambda request: httpx2.Response(status, json=body, headers=headers)


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (429, "ThrottlingException", "rate_limited"),
        (429, "ModelNotReadyException", "rate_limited"),
        (408, "ModelTimeoutException", "status_408"),
        (424, "ModelErrorException", "model_error"),
        (500, "InternalServerException", "server_error"),
        (503, "ServiceUnavailableException", "server_error"),
        (403, "AccessDeniedException", "credentials"),
        (404, "ResourceNotFoundException", "model_not_found"),
        (400, "ServiceQuotaExceededException", "quota"),
    ],
)
async def test_bedrock_outages_are_unavailable(status: int, kind: str, expected: str) -> None:
    with pytest.raises(ProviderUnavailableError) as exc:
        await _bedrock(_aws_error(status, kind)).complete(BEDROCK_OPUS, REQUEST)
    assert exc.value.kind == expected
    assert exc.value.detail == f"{status} {kind} request_id=aws-err"


async def test_bedrock_validation_errors_are_rejected_without_quoting_the_prompt() -> None:
    with pytest.raises(ProviderRejectedError) as exc:
        await _bedrock(_aws_error(400, "ValidationException")).complete(BEDROCK_OPUS, REQUEST)
    assert exc.value.kind == "status_400"
    assert "marketing copy" not in str(exc.value)


async def test_bedrock_without_aws_credentials_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    for name in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_PROFILE",
        "AWS_BEARER_TOKEN_BEDROCK",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
        "AWS_CONTAINER_CREDENTIALS_FULL_URI",
        "AWS_WEB_IDENTITY_TOKEN_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))

    def never(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("nothing is sent unsigned")

    provider = BedrockProvider(
        anthropic.AsyncAnthropicBedrock(
            aws_region="eu-west-3",  # a region no other test signs for (the SDK caches sessions)
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(never)),
        )
    )
    with pytest.raises(ProviderUnavailableError) as exc:
        await provider.complete(BEDROCK_OPUS, REQUEST)
    assert exc.value.kind == "credentials"


@pytest.mark.parametrize(
    ("raised", "expected"),
    [(httpx2.ReadTimeout("slow"), "timeout"), (httpx2.ConnectError("down"), "connection")],
)
async def test_network_failures_are_outages(raised: Exception, expected: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise raised

    with pytest.raises(ProviderUnavailableError) as exc:
        await AnthropicProvider(_client(handler)).complete(OPUS, REQUEST)
    assert exc.value.kind == expected


# --- the gateway ---------------------------------------------------------------------------


class Scripted:
    """A provider that plays back outcomes: an exception to raise or a completion."""

    name = "scripted"

    def __init__(self, *outcomes: Exception | Completion) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[Route] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        self.calls.append(route)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


ROUTES = routing.RoutingTable(
    7,
    {
        "default": (
            Route("anthropic", "claude-opus-5-5"),
            Route("backup", "claude-sonnet-5-5", effort="high"),
        )
    },
)
BACKUP_PRICES = pricing.PriceTable(
    PRICES.version,
    "USD",
    {
        **PRICES.prices,
        ("backup", "claude-sonnet-5-5"): PRICES.prices[("anthropic", "claude-sonnet-5-5")],
    },
)


def done(text: str = "ok", stop: str = "end_turn", **usage: int) -> Completion:
    return Completion(
        text, stop, Usage(**(usage or {"input_tokens": 1_000, "output_tokens": 100})), "m"
    )


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def run(
    test_db: DbHandles, org: Org, primary: Scripted, backup: Scripted, task: str = "default"
) -> Any:
    gateway = Gateway({"anthropic": primary, "backup": backup}, ROUTES, BACKUP_PRICES)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await gateway.generate(
            session,
            ctx,
            REQUEST.__class__(task, REQUEST.system, REQUEST.messages),
            brand_id=org.brand_id,
        )


async def ledger(test_db: DbHandles, org: Org, generation_id: UUID) -> list[ModelUsage]:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        rows = await session.scalars(
            select(ModelUsage)
            .where(ModelUsage.generation_id == generation_id)
            .order_by(ModelUsage.attempt)
        )
        return list(rows)


@pytest.mark.integration
async def test_an_outage_falls_back_and_every_attempt_is_costed(
    test_db: DbHandles, org: Org
) -> None:
    primary = Scripted(ProviderUnavailableError("overloaded", "529 overloaded_error request_id=r1"))
    backup = Scripted(
        done("Monsoon fares", input_tokens=1_000, output_tokens=200, cache_read_tokens=5_000)
    )
    generation = await run(test_db, org, primary, backup)
    assert generation.status == "succeeded"
    assert generation.completion.text == "Monsoon fares"
    assert generation.route == Route("backup", "claude-sonnet-5-5", effort="high")
    # Sonnet 5.5: $2 input, $0.10 cache reads, $10 output per million tokens.
    cost = 1_000 * 2_000 + 5_000 * 100 + 200 * 10_000
    assert generation.cost_nanos == cost
    failed, served = await ledger(test_db, org, generation.generation_id)
    assert (failed.status, failed.error_kind, failed.cost_nanos, failed.input_tokens) == (
        "failed",
        "overloaded",
        0,
        0,
    )
    assert (failed.provider, failed.model, failed.attempt) == ("anthropic", "claude-opus-5-5", 1)
    assert (served.status, served.cost_nanos, served.cache_read_tokens, served.effort) == (
        "succeeded",
        cost,
        5_000,
        "high",
    )
    assert (served.routing_version, served.price_version, served.currency) == (
        7,
        PRICES.version,
        "USD",
    )
    assert (served.brand_id, served.requested_by_type) == (org.brand_id, "user")
    assert Decimal(served.cost_nanos) / 10**9 == Decimal("0.0045")
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == generation.generation_id)
        )
    assert event is not None
    assert event.action == "model.generation"
    assert event.data["attempts"] == 2
    assert event.data["cost_nanos"] == cost
    assert "Hello" not in json.dumps(event.data)  # prompts are not logged


@pytest.mark.integration
async def test_rejections_and_refusals_never_fall_back(test_db: DbHandles, org: Org) -> None:
    backup = Scripted(done())
    rejected = await run(
        test_db, org, Scripted(ProviderRejectedError("status_400", "invalid")), backup
    )
    assert (rejected.status, rejected.completion, len(rejected.attempts)) == ("rejected", None, 1)
    refused = await run(test_db, org, Scripted(done("", stop="refusal")), backup)
    assert (refused.status, refused.completion.stop_reason) == ("refused", "refusal")
    assert refused.cost_nanos == 1_000 * 4_000 + 100 * 20_000  # a refusal is still billed
    assert backup.calls == []
    (row,) = await ledger(test_db, org, refused.generation_id)
    assert (row.status, row.error_kind, row.stop_reason) == ("refused", None, "refusal")


@pytest.mark.integration
async def test_when_every_route_is_down_the_attempts_are_kept(test_db: DbHandles, org: Org) -> None:
    generation = await run(
        test_db,
        org,
        Scripted(ProviderUnavailableError("timeout")),
        Scripted(ProviderUnavailableError("rate_limited")),
    )
    assert (generation.status, generation.completion, generation.cost_nanos) == (
        "unavailable",
        None,
        0,
    )
    rows = await ledger(test_db, org, generation.generation_id)
    assert [(r.status, r.error_kind) for r in rows] == [
        ("failed", "timeout"),
        ("failed", "rate_limited"),
    ]
    with pytest.raises(UnknownTaskTypeError):
        await run(test_db, org, Scripted(), Scripted(), task="nonexistent")


@pytest.mark.integration
async def test_the_ledger_is_append_only_and_tenant_isolated(
    test_db: DbHandles, client: AsyncClient, org: Org
) -> None:
    generation = await run(test_db, org, Scripted(done()), Scripted())
    other = await make_org(client)
    assert await ledger(test_db, other, generation.generation_id) == []
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text("UPDATE model_usage SET cost_nanos = 0"))
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(text("DELETE FROM model_usage"))


@pytest.mark.integration
async def test_the_fake_gateway_answers_every_task_type(test_db: DbHandles, org: Org) -> None:
    gateway = build_gateway(Settings(environment="ci"))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        first = await gateway.generate(session, ctx, REQUEST)
        again = await gateway.generate(session, ctx, REQUEST)
    assert first.status == "succeeded"
    assert first.cost_nanos == 0
    assert first.completion is not None
    assert again.completion is not None
    assert first.completion.text == again.completion.text  # deterministic
    assert first.route == Route("fake", "fake-echo")
