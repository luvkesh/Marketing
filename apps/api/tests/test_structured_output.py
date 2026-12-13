"""Structured output (backlog 2.1.2): the schema goes to the provider, every answer is
validated, an invalid answer is repaired on the same route, and invalid JSON never reaches
the caller."""

import json
from collections.abc import AsyncIterator
from datetime import date
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

import httpx2
import pytest
from httpx import AsyncClient
from pydantic import BaseModel, Field
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import tenant_session
from mos.model_gateway import routing
from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.providers.fake import FakeProvider
from mos.model_gateway.service import REPAIR_PROMPT, Gateway, build_gateway
from mos.model_gateway.types import (
    Completion,
    Message,
    ModelRequest,
    ProviderUnavailableError,
    Route,
)
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import (
    BACKUP_PRICES,
    OPUS,
    PRICES,
    REQUEST,
    ROUTES,
    Scripted,
    _client,
    _message,
    done,
    ledger,
)


class Channel(StrEnum):
    instagram = "instagram"
    whatsapp = "whatsapp"


class Variant(BaseModel):
    headline: str = Field(min_length=3, max_length=60)
    channel: Channel


class Brief(BaseModel):
    kind: Literal["brief"]
    title: str
    starts_on: date
    budget_minor: int = Field(ge=0)
    variants: list[Variant] = Field(min_length=2)
    notes: str | None = None


VALID = json.dumps(
    {
        "kind": "brief",
        "title": "Monsoon fares",
        "starts_on": "2026-07-01",
        "budget_minor": 500_000,
        "variants": [
            {"headline": "Goa for less", "channel": "instagram"},
            {"headline": "Fly to Kochi", "channel": "whatsapp"},
        ],
    }
)
# A wrong type that carries customer data, and a missing field.
INVALID = json.dumps({"kind": "brief", "title": "Monsoon", "budget_minor": "Priya +91 98xxxx"})


class Recording(Scripted):
    def __init__(self, *outcomes: Exception | Completion) -> None:
        super().__init__(*outcomes)
        self.requests: list[ModelRequest] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        self.requests.append(request)
        return await super().complete(route, request)


# --- providers -----------------------------------------------------------------------------


async def test_the_claude_api_provider_constrains_output_to_the_schema() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_message(content=[{"type": "text", "text": VALID}]))

    schema = Brief.model_json_schema()
    request = ModelRequest("default", "Plan.", (Message("user", "Brief"),), output_schema=schema)
    completion = await AnthropicProvider(_client(handler)).complete(OPUS, request)
    assert Brief.model_validate_json(completion.text).title == "Monsoon fares"
    (body,) = sent
    output = body["output_config"]
    assert output["effort"] == "medium"
    assert output["format"]["type"] == "json_schema"
    sent_schema = output["format"]["schema"]
    # The SDK moves constraints the API does not enforce (lengths, bounds) into descriptions,
    # which is why the gateway validates every answer itself.
    assert sent_schema["additionalProperties"] is False
    assert set(sent_schema["required"]) >= {"kind", "title", "starts_on", "variants"}


class Bounds(BaseModel):
    positive: int = Field(gt=0)
    debt: int = Field(lt=0)
    code: str = Field(max_length=2)
    share: float = Field(le=-0.5)
    flag: bool
    either: int | str


async def test_the_fake_provider_answers_with_a_valid_instance() -> None:
    fake, route = FakeProvider(), Route("fake", "fake-echo")
    Bounds.model_validate_json((await fake.complete(route, request_for(Bounds))).text)
    brief = Brief.model_validate_json((await fake.complete(route, request_for(Brief))).text)
    assert (brief.kind, len(brief.variants), brief.notes) == ("brief", 2, None)
    assert len(brief.variants[0].headline) >= 3


def request_for(model: type[BaseModel]) -> ModelRequest:
    return ModelRequest(
        "default", "Plan.", (Message("user", "x"),), output_schema=model.model_json_schema()
    )


# --- the gateway ---------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def generate(
    test_db: DbHandles, org: Org, primary: Scripted, backup: Scripted, max_repairs: int = 1
) -> Any:
    gateway = Gateway(
        {"anthropic": primary, "backup": backup}, ROUTES, BACKUP_PRICES, max_repairs=max_repairs
    )
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await gateway.generate(session, ctx, REQUEST, brand_id=org.brand_id, output=Brief)


async def audit_status(test_db: DbHandles, org: Org, generation_id: UUID) -> Any:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == generation_id)
        )
    assert event is not None
    return event.data["status"]


@pytest.mark.integration
async def test_a_valid_answer_comes_back_parsed(test_db: DbHandles, org: Org) -> None:
    primary = Recording(done(VALID))
    generation = await generate(test_db, org, primary, Scripted())
    assert generation.status == "succeeded"
    assert isinstance(generation.parsed, Brief)
    assert generation.parsed.starts_on == date(2026, 7, 1)
    assert primary.requests[0].output_schema == Brief.model_json_schema()
    (row,) = await ledger(test_db, org, generation.generation_id)
    assert (row.status, row.error_kind) == ("succeeded", None)


@pytest.mark.integration
async def test_an_invalid_answer_is_repaired_on_the_same_route(
    test_db: DbHandles, org: Org
) -> None:
    primary = Recording(done(INVALID), done(VALID))
    backup = Scripted()
    generation = await generate(test_db, org, primary, backup)
    assert generation.status == "succeeded"
    assert generation.parsed.title == "Monsoon fares"
    assert backup.calls == []
    first, repair = primary.requests
    assert repair.messages[: len(first.messages)] == first.messages
    answer, ask = repair.messages[len(first.messages) :]
    assert answer == Message("assistant", INVALID)
    assert ask.role == "user"
    assert ask.text.startswith(REPAIR_PROMPT.split("{")[0])
    assert "- budget_minor: Input should be a valid integer" in ask.text
    assert "- starts_on: Field required" in ask.text
    invalid, repaired = await ledger(test_db, org, generation.generation_id)
    assert (invalid.status, invalid.error_kind, invalid.attempt) == (
        "invalid",
        "schema_mismatch",
        1,
    )
    assert (repaired.status, repaired.attempt) == ("succeeded", 2)
    # The problems say where and what, never the values (they can hold customer data).
    assert invalid.error_detail is not None
    assert "Priya" not in invalid.error_detail
    assert "Priya" not in ask.text.split("Problems:")[1]
    # Both answers were billed.
    assert invalid.cost_nanos > 0
    assert generation.cost_nanos == invalid.cost_nanos + repaired.cost_nanos


@pytest.mark.integration
async def test_invalid_output_never_reaches_the_caller(test_db: DbHandles, org: Org) -> None:
    backup = Scripted(done(VALID))
    generation = await generate(test_db, org, Recording(done(INVALID), done("not json")), backup)
    assert (generation.status, generation.completion, generation.parsed) == ("invalid", None, None)
    assert backup.calls == []  # another model is not asked to answer the same request
    rows = await ledger(test_db, org, generation.generation_id)
    assert [(r.status, r.error_kind) for r in rows] == [
        ("invalid", "schema_mismatch"),
        ("invalid", "schema_mismatch"),
    ]
    assert await audit_status(test_db, org, generation.generation_id) == "invalid"
    no_repairs = await generate(test_db, org, Recording(done(INVALID)), Scripted(), max_repairs=0)
    assert (no_repairs.status, len(no_repairs.attempts)) == ("invalid", 1)


@pytest.mark.integration
async def test_refusals_are_not_repaired(test_db: DbHandles, org: Org) -> None:
    primary = Recording(done("", stop="refusal"))
    generation = await generate(test_db, org, primary, Scripted())
    assert (generation.status, generation.parsed) == ("refused", None)
    assert generation.completion.stop_reason == "refusal"
    assert len(primary.requests) == 1


@pytest.mark.integration
async def test_a_repair_outage_starts_over_on_the_next_route(test_db: DbHandles, org: Org) -> None:
    primary = Recording(done(INVALID), ProviderUnavailableError("overloaded"))
    backup = Recording(done(VALID))
    generation = await generate(test_db, org, primary, backup)
    assert generation.status == "succeeded"
    assert generation.route == ROUTES.for_task("default")[1]
    assert backup.requests[0].messages == REQUEST.messages  # the original request
    rows = await ledger(test_db, org, generation.generation_id)
    assert [(r.status, r.attempt) for r in rows] == [
        ("invalid", 1),
        ("failed", 2),
        ("succeeded", 3),
    ]


@pytest.mark.integration
async def test_the_fake_gateway_returns_valid_structured_output(
    test_db: DbHandles, org: Org
) -> None:
    gateway = build_gateway(Settings(environment="ci"))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        generation = await gateway.generate(session, ctx, REQUEST, output=Brief)
    assert generation.status == "succeeded"
    assert isinstance(generation.parsed, Brief)


def test_repairs_cannot_be_negative() -> None:
    with pytest.raises(ValueError, match="max_repairs"):
        Gateway({"fake": FakeProvider()}, routing.fake_table(), PRICES, max_repairs=-1)
