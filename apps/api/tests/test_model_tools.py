"""Tool use through the model gateway (backlog 2.3.3 prerequisite): tools go to the provider,
tool calls come back, a tool-calling turn is replayed unchanged, results go back in one user
message, and tool turns are recorded redacted. The gateway never runs a tool."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import tenant_session
from mos.model_gateway.models import ModelTranscript
from mos.model_gateway.providers.anthropic import AnthropicProvider
from mos.model_gateway.providers.fake import FakeProvider
from mos.model_gateway.service import Gateway, prompt_bound
from mos.model_gateway.types import (
    Completion,
    Message,
    ModelRequest,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
)
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_api_governance import Org
from tests.test_connector_sync import make_org
from tests.test_model_gateway import BACKUP_PRICES, OPUS, ROUTES, Scripted, _client, _message, done
from tests.test_structured_output import VALID, Brief, Recording

SEARCH = ToolSpec(
    "knowledge_search",
    "Search the brand's confirmed knowledge.",
    {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
)
QUESTION = Message("user", "Which fares should we promote?")
TOOL_TURN: list[dict[str, Any]] = [
    {"type": "thinking", "thinking": "", "signature": "sig-abc"},
    {"type": "text", "text": "Let me look."},
    {"type": "tool_use", "id": "toolu_1", "name": "knowledge_search", "input": {"query": "Goa"}},
    {"type": "tool_use", "id": "toolu_2", "name": "knowledge_search", "input": {"query": "Kochi"}},
]


def calling(*calls: ToolCall) -> Completion:
    return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=calls)


# --- the Claude API provider ---------------------------------------------------------------


async def test_tools_are_sent_and_tool_calls_come_back() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_message(content=TOOL_TURN, stop_reason="tool_use"))

    request = ModelRequest("default", "Plan.", (QUESTION,), tools=(SEARCH,))
    completion = await AnthropicProvider(_client(handler)).complete(OPUS, request)
    (body,) = sent
    assert body["tools"] == [
        {
            "name": SEARCH.name,
            "description": SEARCH.description,
            "input_schema": SEARCH.input_schema,
        }
    ]
    # Forcing a tool call is a 400 on Claude Opus 5.5: tool_choice stays at its default.
    assert "tool_choice" not in body
    assert completion.stop_reason == "tool_use"
    assert completion.text == "Let me look."
    assert completion.tool_calls == (
        ToolCall("toolu_1", "knowledge_search", {"query": "Goa"}),
        ToolCall("toolu_2", "knowledge_search", {"query": "Kochi"}),
    )
    assert completion.provider_content is not None
    assert [b["type"] for b in completion.provider_content] == [
        "thinking",
        "text",
        "tool_use",
        "tool_use",
    ]


async def test_without_tools_no_tools_are_sent() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_message())

    completion = await AnthropicProvider(_client(handler)).complete(
        OPUS, ModelRequest("default", "Plan.", (QUESTION,))
    )
    assert "tools" not in sent[0]
    assert completion.tool_calls == ()
    assert completion.provider_content is None


async def test_a_tool_turn_is_replayed_unchanged_with_all_results_first() -> None:
    sent: list[dict[str, Any]] = []
    responses = [
        _message(content=TOOL_TURN, stop_reason="tool_use"),
        _message(content=[{"type": "text", "text": "Promote Goa."}]),
    ]

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=responses[len(sent) - 1])

    provider = AnthropicProvider(_client(handler))
    first = ModelRequest("default", "Plan.", (QUESTION,), tools=(SEARCH,))
    turn = await provider.complete(OPUS, first)
    results = Message(
        "user",
        "Answer now.",
        tool_results=(
            ToolResult("toolu_1", "Goa fares from 3,999"),
            ToolResult("toolu_2", "no results", is_error=True),
        ),
    )
    second = ModelRequest(
        "default", "Plan.", (QUESTION, turn.as_message("anthropic"), results), tools=(SEARCH,)
    )
    answer = await provider.complete(OPUS, second)
    assert answer.text == "Promote Goa."
    _, assistant, user = sent[1]["messages"]
    # Thinking blocks and their signatures go back exactly as they came.
    assert assistant == {"role": "assistant", "content": TOOL_TURN}
    assert user["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "Goa fares from 3,999",
         "is_error": False},
        {"type": "tool_result", "tool_use_id": "toolu_2", "content": "no results",
         "is_error": True},
        {"type": "text", "text": "Answer now."},
    ]  # fmt: skip


async def test_a_turn_from_another_provider_is_rebuilt_from_its_calls() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=_message())

    other = calling(ToolCall("fake-1", "knowledge_search", {"query": "Goa"}))
    request = ModelRequest(
        "default",
        "Plan.",
        (
            QUESTION,
            other.as_message("fake"),
            Message("user", tool_results=(ToolResult("fake-1", "found"),)),
        ),
        tools=(SEARCH,),
    )
    await AnthropicProvider(_client(handler)).complete(OPUS, request)
    assistant = sent[0]["messages"][1]
    assert assistant["content"] == [
        {"type": "tool_use", "id": "fake-1", "name": "knowledge_search", "input": {"query": "Goa"}}
    ]


# --- the fake provider ---------------------------------------------------------------------


async def test_the_fake_provider_calls_the_first_tool_once_then_answers() -> None:
    fake = FakeProvider()
    request = ModelRequest(
        "default", "Plan.", (QUESTION,), output_schema=Brief.model_json_schema(), tools=(SEARCH,)
    )
    turn = await fake.complete(OPUS, request)
    assert turn.stop_reason == "tool_use"
    (call,) = turn.tool_calls
    assert call.name == "knowledge_search"
    assert isinstance(call.arguments["query"], str)
    results = Message("user", tool_results=(ToolResult(call.id, "found"),))
    answer = await fake.complete(
        OPUS, ModelRequest(
            "default", "Plan.", (QUESTION, turn.as_message("fake"), results),
            output_schema=Brief.model_json_schema(), tools=(SEARCH,),
        ),
    )  # fmt: skip
    assert answer.tool_calls == ()
    Brief.model_validate_json(answer.text)


# --- the gateway ---------------------------------------------------------------------------


def test_the_prompt_bound_counts_tools_and_tool_turns() -> None:
    plain = ModelRequest("default", "Plan.", (QUESTION,))
    with_tools = ModelRequest("default", "Plan.", (QUESTION,), tools=(SEARCH,))
    assert prompt_bound(with_tools) > prompt_bound(plain) + len(SEARCH.description)
    turn = Completion(
        "", "tool_use", Usage(), "m",
        tool_calls=(ToolCall("t1", "knowledge_search", {"query": "Goa"}),),
        provider_content=tuple(TOOL_TURN),
    )  # fmt: skip
    long_result = "x" * 5_000
    history = ModelRequest(
        "default",
        "Plan.",
        (
            QUESTION,
            turn.as_message("anthropic"),
            Message("user", tool_results=(ToolResult("t1", long_result),)),
        ),
        tools=(SEARCH,),
    )
    assert prompt_bound(history) > prompt_bound(with_tools) + 5_000 + len("sig-abc")


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


@pytest.mark.integration
async def test_a_tool_turn_is_not_validated_but_the_final_answer_is(
    test_db: DbHandles, org: Org
) -> None:
    call = ToolCall("toolu_1", "knowledge_search", {"query": "write to priya@example.com"})
    primary = Recording(calling(call), done(VALID))
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = org.ctx()
    request = ModelRequest("default", "Plan.", (QUESTION,), tools=(SEARCH,))
    async with tenant_session(ctx, test_db.app_maker) as session:
        turn = await gateway.generate(session, ctx, request, output=Brief)
    assert turn.status == "succeeded"
    assert turn.parsed is None
    assert turn.completion is not None
    assert turn.completion.tool_calls == (call,)

    results = Message("user", tool_results=(ToolResult("toolu_1", "Call +91 98765 43210"),))
    follow = ModelRequest(
        "default",
        "Plan.",
        (QUESTION, turn.completion.as_message("anthropic"), results),
        tools=(SEARCH,),
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        final = await gateway.generate(session, ctx, follow, output=Brief)
    assert final.status == "succeeded"
    assert isinstance(final.parsed, Brief)
    assert primary.requests[1].messages[1].tool_calls == (call,)

    async with tenant_session(ctx, test_db.app_maker) as session:
        first = await session.scalar(
            select(ModelTranscript).where(ModelTranscript.usage_id == turn.attempts[0].usage_id)
        )
        second = await session.scalar(
            select(ModelTranscript).where(ModelTranscript.usage_id == final.attempts[0].usage_id)
        )
    assert first is not None
    assert second is not None
    assert first.tool_calls is not None
    (recorded,) = first.tool_calls
    assert recorded["name"] == "knowledge_search"
    assert "priya@example.com" not in recorded["arguments"]
    assert first.redactions.get("email") == 1
    assert second.tool_calls is None
    entry = second.messages[2]
    assert entry["tool_results"][0]["call_id"] == "toolu_1"
    assert "98765" not in entry["tool_results"][0]["content"]
    assert second.messages[1]["tool_calls"][0]["id"] == "toolu_1"


@pytest.mark.integration
async def test_an_invalid_final_answer_after_tools_is_still_repaired(
    test_db: DbHandles, org: Org
) -> None:
    primary = Recording(done('{"kind": "brief"}'), done(VALID))
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = org.ctx()
    request = ModelRequest("default", "Plan.", (QUESTION,), tools=(SEARCH,))
    async with tenant_session(ctx, test_db.app_maker) as session:
        generation = await gateway.generate(session, ctx, request, output=Brief)
    assert generation.status == "succeeded"
    assert len(primary.requests) == 2
    assert primary.requests[1].tools == (SEARCH,)
