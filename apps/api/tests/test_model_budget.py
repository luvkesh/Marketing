"""Per-call spend limits: the gateway lowers max_tokens so an attempt cannot cost more than
what is left of the limit, and stops before an attempt that cannot fit."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import tenant_session
from mos.model_gateway.pricing import ModelPrice
from mos.model_gateway.service import (
    MIN_OUTPUT_TOKENS,
    PROMPT_ALLOWANCE_TOKENS,
    Gateway,
    prompt_bound,
)
from mos.model_gateway.types import (
    Message,
    ModelRequest,
    ProviderUnavailableError,
    Usage,
)
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, PRICES, REQUEST, ROUTES, Scripted, done, ledger
from tests.test_structured_output import INVALID, VALID, Brief, Recording


def _price(model: str) -> ModelPrice:
    price = PRICES.price("anthropic", model)
    assert price is not None
    return price


OPUS = _price("claude-opus-5-5")
SONNET = _price("claude-sonnet-5-5")
HAIKU = _price("claude-haiku-5-5")
USD = 10**9


# --- pricing -------------------------------------------------------------------------------


def test_max_output_is_the_most_output_that_fits() -> None:
    # Opus 5.5: $4 input and $20 output per million tokens = 4,000 and 20,000 nanos a token.
    budget = USD // 10  # $0.10
    prompt = 5_000  # $0.02
    tokens = OPUS.max_output(prompt, budget, 128_000)
    assert tokens == (budget - prompt * 4_000) // 20_000 == 4_000
    assert OPUS.cost(Usage(input_tokens=prompt, output_tokens=tokens)) <= budget
    assert OPUS.cost(Usage(input_tokens=prompt, output_tokens=tokens + 1)) > budget


def test_max_output_respects_the_cap_and_the_prompt() -> None:
    assert OPUS.max_output(1_000, USD, 2_000) == 2_000
    assert OPUS.max_output(1_000, 4_000_000, 100) == 0
    assert OPUS.max_output(1_000, 3_999_999, 100) == -1


def test_max_output_uses_the_long_prompt_rates() -> None:
    budget = USD // 10
    short = HAIKU.max_output(100_000, budget, 1_000_000)
    long = HAIKU.max_output(100_001, budget, 1_000_000)
    assert HAIKU.cost(Usage(input_tokens=100_001, output_tokens=long)) <= budget
    assert long < short


def test_the_prompt_bound_counts_bytes_schema_and_the_allowance() -> None:
    request = ModelRequest("default", "Plan ₹", (Message("user", "héllo"),))
    assert prompt_bound(request) == len(b"Plan ") + 3 + len(b"hllo") + 2 + PROMPT_ALLOWANCE_TOKENS
    structured = ModelRequest(
        "default", "x", (Message("user", "y"),), output_schema=Brief.model_json_schema()
    )
    assert prompt_bound(structured) > 2 + PROMPT_ALLOWANCE_TOKENS + 500


# --- the gateway ---------------------------------------------------------------------------


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


async def generate(
    test_db: DbHandles,
    org: Org,
    primary: Scripted,
    backup: Scripted,
    limit: int | None,
    *,
    structured: bool = False,
) -> Any:
    gateway = Gateway({"anthropic": primary, "backup": backup}, ROUTES, BACKUP_PRICES)
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await gateway.generate(
            session,
            ctx,
            REQUEST,
            brand_id=org.brand_id,
            output=Brief if structured else None,
            max_cost_nanos=limit,
        )


async def audit_data(test_db: DbHandles, org: Org, generation_id: UUID) -> Any:
    async with tenant_session(org.ctx(), test_db.app_maker) as session:
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.entity_id == generation_id)
        )
    assert event is not None
    return event.data


@pytest.mark.integration
async def test_without_a_limit_max_tokens_is_the_route_default(
    test_db: DbHandles, org: Org
) -> None:
    primary = Recording(done())
    generation = await generate(test_db, org, primary, Scripted(), None)
    assert generation.status == "succeeded"
    assert primary.requests[0].max_tokens is None


@pytest.mark.integration
async def test_a_limit_lowers_max_tokens_to_what_fits(test_db: DbHandles, org: Org) -> None:
    limit = USD // 10
    primary = Recording(done())
    generation = await generate(test_db, org, primary, Scripted(), limit)
    assert generation.status == "succeeded"
    expected = OPUS.max_output(prompt_bound(REQUEST), limit, 16_000)
    assert MIN_OUTPUT_TOKENS <= expected < 16_000
    assert primary.requests[0].max_tokens == expected
    assert not generation.over_limit
    assert (await audit_data(test_db, org, generation.generation_id))["max_cost_nanos"] == limit


@pytest.mark.integration
async def test_a_generous_limit_keeps_the_route_maximum(test_db: DbHandles, org: Org) -> None:
    primary = Recording(done())
    await generate(test_db, org, primary, Scripted(), USD)
    assert primary.requests[0].max_tokens == 16_000


@pytest.mark.integration
async def test_a_limit_too_small_for_one_attempt_calls_nothing(
    test_db: DbHandles, org: Org
) -> None:
    primary = Scripted()
    backup = Scripted()
    # The prompt bound alone costs more than this on Opus.
    limit = prompt_bound(REQUEST) * 4_000 - 1
    generation = await generate(test_db, org, primary, backup, limit)
    assert generation.status == "over_budget"
    assert generation.completion is None
    assert primary.calls == backup.calls == []
    assert await ledger(test_db, org, generation.generation_id) == []
    assert (await audit_data(test_db, org, generation.generation_id))["status"] == "over_budget"


@pytest.mark.integration
async def test_the_limit_stops_a_repair_it_cannot_afford(test_db: DbHandles, org: Org) -> None:
    # The first answer is invalid and uses up nearly all of the limit.
    limit = USD // 10
    spent = done(INVALID, input_tokens=5_000, output_tokens=3_990)
    primary = Recording(spent, done(VALID))
    generation = await generate(test_db, org, primary, Scripted(), limit, structured=True)
    assert generation.status == "over_budget"
    assert generation.parsed is None
    assert generation.completion is None
    assert len(primary.requests) == 1
    (row,) = await ledger(test_db, org, generation.generation_id)
    assert row.status == "invalid"
    assert generation.cost_nanos == row.cost_nanos <= limit


@pytest.mark.integration
async def test_a_repair_gets_only_what_is_left(test_db: DbHandles, org: Org) -> None:
    # Enough for the route maximum (16,000 output tokens) once, not after the first answer.
    limit = 35 * USD // 100
    first = done(INVALID, input_tokens=5_000, output_tokens=1_000)
    primary = Recording(first, done(VALID))
    generation = await generate(test_db, org, primary, Scripted(), limit, structured=True)
    assert generation.status == "succeeded"
    assert OPUS.cost(first.usage) == 40_000_000
    repair = primary.requests[1]
    assert repair.max_tokens == OPUS.max_output(prompt_bound(repair), limit - 40_000_000, 16_000)
    assert repair.max_tokens is not None
    assert primary.requests[0].max_tokens == 16_000
    assert repair.max_tokens < 16_000


@pytest.mark.integration
async def test_an_outage_costs_nothing_and_the_fallback_gets_the_whole_limit(
    test_db: DbHandles, org: Org
) -> None:
    limit = USD // 10
    primary = Recording(ProviderUnavailableError("overloaded"))
    backup = Recording(done())
    generation = await generate(test_db, org, primary, backup, limit)
    assert generation.status == "succeeded"
    assert backup.requests[0].max_tokens == SONNET.max_output(prompt_bound(REQUEST), limit, 16_000)


@pytest.mark.integration
async def test_a_cost_above_the_limit_is_reported(test_db: DbHandles, org: Org) -> None:
    # A provider that bills more than the prompt bound allows (the bound was wrong).
    limit = USD // 10
    primary = Recording(done(input_tokens=1_000_000, output_tokens=10))
    generation = await generate(test_db, org, primary, Scripted(), limit)
    assert generation.status == "succeeded"
    assert generation.over_limit


async def test_the_limit_must_be_positive() -> None:
    gateway = Gateway({"anthropic": Scripted(), "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    with pytest.raises(ValueError, match="max_cost_nanos"):
        await gateway.generate(None, None, REQUEST, max_cost_nanos=0)  # type: ignore[arg-type]
