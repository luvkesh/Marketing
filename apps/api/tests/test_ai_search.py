"""AI search visibility: a person lists the questions customers ask AI assistants; a check
asks each assistant (twins for demo) and reads every answer in code; numbers are sampled
and an assistant that did not answer is unavailable, not zero."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID
from zoneinfo import ZoneInfo

import anthropic
import httpx
import httpx2
import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.ai_search import advice as advising
from mos.ai_search import detect, service
from mos.ai_search.models import AiSearchAnswer
from mos.api.ai_search_routes import tally_out
from mos.audit.models import AuditEvent
from mos.connectors import ai_search as assistants
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.orchestration import client as temporal
from mos.orchestration.ai_search import AiSearchCheckReport, AiSearchCheckWorkflow
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.worker import Dependencies, build_worker
from mos.outbox.models import OutboxEvent
from mos.outbox.relay import relay_batch
from mos.research.models import ResearchSource
from mos.tenancy.models import Brand
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_outbox_relay import drain


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture(autouse=True)
def no_claude_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Claude is asked with the platform's Claude API key. A developer's machine may have
    one set; these tests say which keys exist, so the environment's is taken away."""
    monkeypatch.delenv("MOS_ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_names_are_matched_as_whole_words() -> None:
    names = ["Aertrip", "Aer Trip"]
    assert detect.first_name("Try AERTRIP, or Yatra.", names) == "Aertrip"
    assert detect.first_name("Book with aer  trip today", names) == "Aer Trip"
    assert detect.first_name("Aertrips is a different company", names) is None
    assert detect.first_name("superaertrip.com", names) is None
    assert detect.first_name("Café Délice is lovely", ["Cafe Delice"]) == "Cafe Delice"
    assert detect.first_name("an AB test", ["AB"]) is None  # too short to match safely
    assert detect.first_name("Yatra first, then Aertrip", ["Aertrip", "Yatra"]) == "Yatra"
    # Bug t2-12: in Devanagari a vowel sign or virama is part of the word.
    assert detect.first_name("हमने कपूरा होटल देखा", ["कपूर"]) is None
    assert detect.first_name("सबसे अच्छा पतर", ["पत्र"]) is None
    assert detect.first_name("हमने कपूर होटल देखा", ["कपूर"]) == "कपूर"
    assert detect.first_name("जयपुर यात्रा से बुक करें।", ["जयपुर यात्रा"]) == "जयपुर यात्रा"


def test_the_repeated_question_does_not_name_the_business() -> None:
    """Bug t2-1: an answer that only repeats the question does not name the business."""
    question = "where to order pune cakes online for a birthday"
    answer = f"For “{question}” in India, people often pick:\n1. Example Travels\n2. Sample Tours"
    rival = detect.Rival("c1", "Birthday", [])
    facts = detect.read(
        answer, [], names=["Pune Cakes"], domains=[], rivals=[rival], question=question
    )
    assert (facts.named, facts.named_as, facts.competitors) == (False, None, [])
    listed = f"For “{question}”: 1. Pune Cakes, 2. Sample Tours"
    facts = detect.read(listed, [], names=["Pune Cakes"], domains=[], rivals=[], question=question)
    assert facts.named_as == "Pune Cakes"
    assert detect.METHOD == "ai_search@2"


def test_an_answer_is_read_in_code() -> None:
    rival = detect.Rival("c1", "RivalTrips", ["rivaltrips.example"])
    quiet = detect.Rival("c2", "QuietCo", ["quiet.example"])
    facts = detect.read(
        "1. RivalTrips\n2. See www.aertrip.com for fares",
        [
            ("https://blog.aertrip.com/goa", "Goa guide", "blog.aertrip.com"),
            (
                "https://vertexaisearch.cloud.google.com/r/abc",
                "rivaltrips.example",
                "rivaltrips.example",
            ),
            ("https://notaertrip.com/", "Other", "notaertrip.com"),
        ],
        names=["Aertrip Travel"],
        domains=["aertrip.com"],
        rivals=[rival, quiet],
    )
    assert facts.named
    assert facts.named_as == "aertrip.com"
    assert facts.cited
    assert [s["own"] for s in facts.sources] == [True, False, False]
    assert facts.sources[1]["competitor_id"] == "c1"
    assert facts.competitors == [
        {"competitor_id": "c1", "name": "RivalTrips", "named": True, "cited": True}
    ]
    nothing = detect.read("Try Yatra.", [], names=["Aertrip"], domains=[], rivals=[rival])
    assert (nothing.named, nothing.cited, nothing.competitors) == (False, False, [])


async def test_twins_repeat_and_move() -> None:
    world = assistants.World("Hillside Travels", "hillside.example", [("RivalTrips", None)])
    asked = "best travel agent in Delhi"
    first = await assistants.SimulatedAssistant("chatgpt", world, 0).ask(asked, "IN")
    again = await assistants.SimulatedAssistant("chatgpt", world, 0).ask(asked, "IN")
    assert first == again
    assert "in India, people often pick" in first.text
    elsewhere = await assistants.SimulatedAssistant("chatgpt", world, 0).ask(asked, "ZZ")
    assert elsewhere.text.startswith(f"For “{asked}”, people often pick")
    seen = set()
    for n in range(8):
        got = await assistants.SimulatedAssistant("gemini", world, n).ask(asked, "IN")
        assert "RivalTrips" in got.text
        assert got.suggestions_html
        seen.add("Hillside Travels" in got.text)
    assert seen == {True, False}
    assert assistants.reader("chatgpt", "live", world) is None
    assert [p.available for p in service.providers("live")] == [False] * 5
    assert all(p.needs for p in service.providers("live"))
    assert [p.simulated for p in service.providers("demo")] == [True] * 5


@pytest.mark.integration
async def test_questions_and_names(t: Team) -> None:
    r = await t.call("viewer", "POST", "/ai-search-questions", {"text": "best hotel deals"})
    assert r.status_code == 403
    q = await t.made("marketer", "POST", "/ai-search-questions", {"text": " Best  hotel deals? "})
    assert q["text"] == "Best hotel deals?"
    r = await t.call("marketer", "POST", "/ai-search-questions", {"text": "best hotel DEALS?"})
    assert (r.status_code, r.json()["code"]) == (409, "already_asked")
    # Bug t2-1: a question with the business's own name in it is refused.
    me = (await t.call("viewer", "GET", "/ai-search/profile")).json()["names"][0]
    r = await t.call("marketer", "POST", "/ai-search-questions", {"text": f"is {me} any good?"})
    assert (r.status_code, r.json()["code"]) == (422, "names_business")
    paused = await t.made(
        "marketer", "PATCH", f"/ai-search-questions/{q['id']}", {"status": "paused"}
    )
    assert paused["status"] == "paused"
    r = await t.call("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert (r.status_code, r.json()["code"]) == (409, "no_questions")
    listed = (await t.call("viewer", "GET", "/ai-search-questions?status=active")).json()
    assert listed == []

    start = (await t.call("viewer", "GET", "/ai-search/profile")).json()
    assert len(start["names"]) == 1
    assert start["country"] == "IN"
    assert start["domains"] == []
    body = {"names": ["Hill Side", "hill side"], "domains": ["https://www.Hillside.example/x"]}
    saved = await t.made("marketer", "PUT", "/ai-search/profile", {**body, "country": "in"})
    assert saved["names"] == [start["names"][0], "Hill Side"]
    assert saved["domains"] == ["hillside.example"]
    assert saved["country"] == "IN"
    for bad in (
        {"names": ["ab"]},
        {"domains": ["not a domain"]},
        {"country": "1N"},
        {"country": "ZZ"},
        {"country": "UK"},
    ):
        r = await t.call("marketer", "PUT", "/ai-search/profile", bad)
        assert r.status_code == 422, bad
    assert (await t.call("viewer", "PUT", "/ai-search/profile", body)).status_code == 403


@pytest.mark.integration
async def test_a_demo_check_counts_sampled_answers(t: Team, test_db: DbHandles) -> None:
    await t.made(
        "owner", "POST", "/competitors", {"name": "RivalTrips", "domains": ["rivaltrips.example"]}
    )
    await t.made(
        "marketer", "PUT", "/ai-search/profile", {"domains": ["hillside.example"], "country": "IN"}
    )
    for text in ("best travel agent in Delhi", "cheap Goa packages", "who books visas [fail]"):
        await t.made("marketer", "POST", "/ai-search-questions", {"text": text})

    r = await t.call("marketer", "POST", "/ai-search-checks", {"realm": "live"})
    assert (r.status_code, r.json()["code"]) == (409, "no_assistant_reachable")
    assert set(r.json()["detail"]) == set(assistants.PROVIDERS)
    assert (
        await t.call("viewer", "POST", "/ai-search-checks", {"realm": "demo"})
    ).status_code == 403

    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert (check["status"], check["sampled"], check["method"]) == ("done", True, "ai_search@2")
    assert check["data_realm"] == "demo"
    assert check["domains"] == ["hillside.example"]
    answers = check["answers"]
    assert len(answers) == 15
    failed = [a for a in answers if a["status"] == "failed"]
    assert len(failed) == 5
    assert all(a["named"] is None and a["reason"] for a in failed)
    got = [a for a in answers if a["status"] == "answered"]
    assert len(got) == 10
    for a in got:
        assert a["named"] == (check["names"][0] in a["answer"])
        assert a["cited"] == any(s["own"] for s in a["sources"])
        assert [c["name"] for c in a["competitors"]] == ["RivalTrips"]
        assert (a["suggestions_html"] is not None) == (a["provider"] == "gemini")

    every, *each = check["tallies"]
    assert every["provider"] is None
    assert every["asked"] == 15
    assert every["answered"]["value"] == "10"  # the five that failed are not "not named"
    named = sum(1 for a in got if a["named"])
    assert every["named"]["value"] == str(named)
    assert every["named_share"]["value"] == f"{100 * named / 10:.1f}"
    assert every["named_share"]["classification"] == "calculated"  # bug t2-14
    assert every["named_share"]["notes"][0].startswith("Sampled")
    assert every["named"]["data_realm"] == "demo"
    assert [t_["provider"] for t_ in each] == list(assistants.PROVIDERS)
    assert all(t_["asked"] == 3 and t_["answered"]["value"] == "2" for t_ in each)
    assert check["competitors"][0]["answers"] == 10

    r = await t.call("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert (r.status_code, r.json()["code"]) == (409, "checked_today")
    one = (await t.call("viewer", "GET", f"/ai-search-checks/{check['id']}")).json()
    assert one["tallies"] == check["tallies"]
    assert len(one["answers"]) == 15
    listed = (await t.call("viewer", "GET", "/ai-search-checks?realm=demo")).json()
    assert [c["id"] for c in listed] == [check["id"]]
    assert "answers" not in listed[0]
    assert (await t.call("viewer", "GET", "/ai-search-checks?realm=live")).json() == []

    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("ai_search.%"), AuditEvent.organization_id == org)
                .order_by(AuditEvent.seq)
            )
        )
        # Only failed answers: every number is unavailable with a reason, never 0.
        rows = list(
            await session.scalars(
                select(AiSearchAnswer)
                .where(AiSearchAnswer.organization_id == org)
                .order_by(AiSearchAnswer.id)
            )
        )
        empty = service.tallies([r for r in rows if r.status == "failed"])[0]
    assert actions == [
        "ai_search.profile.changed",
        *["ai_search.question.added"] * 3,
        "ai_search.check.started",
    ]
    out = tally_out(empty, "demo", ["hillside.example"])
    assert (out.asked, out.named.status, out.named.value) == (5, "unavailable", None)
    assert out.named_share.reason == "no assistant answered in this check"


@pytest.mark.integration
async def test_without_a_website_cited_is_unavailable_and_the_day_is_the_brands(
    t: Team, test_db: DbHandles
) -> None:
    """Bug t2-8: with no website on record, "cited" is unavailable with a reason, not a
    measured 0. Bug t2-9: the check's day is the brand's (IST), not UTC's."""
    await t.made("marketer", "POST", "/ai-search-questions", {"text": "cheap Goa packages"})
    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert check["domains"] == []
    for tally in check["tallies"]:
        assert tally["named"]["status"] == "ok"
        assert (tally["cited"]["status"], tally["cited"]["value"]) == ("unavailable", None)
        assert tally["cited"]["reason"].startswith("no website on record")
    org = UUID(t.org)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        brand = UUID(t.brand)
        late = datetime(2026, 12, 24, 19, 30, tzinfo=UTC)  # 01:00 IST on 25 Dec
        assert str(await service.brand_today(session, brand, now=late)) == "2026-12-25"
    today = (await t.call("viewer", "GET", "/ai-search-checks?realm=demo")).json()[0]
    assert today["checked_on"] == datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


# --- live assistants (AS.2) --------------------------------------------------------------------

OPENAI_ANSWER = {
    "model": "gpt-6.3-astra",
    "output": [
        {"type": "web_search_call", "id": "ws_1", "status": "completed"},
        {
            "type": "message",
            "role": "assistant",
            "content": [
                {
                    "type": "output_text",
                    "text": "Hillside Travels and RivalTrips are popular.",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "start_index": 0,
                            "end_index": 16,
                            "url": "https://www.hillside.example/about",
                            "title": "About Hillside",
                        },
                        {"type": "url_citation", "url": "https://www.hillside.example/about"},
                        {"type": "file_citation", "url": "https://ignored.example/"},
                    ],
                }
            ],
        },
    ],
}
GEMINI_ANSWER = {
    "candidates": [
        {
            "content": {
                "role": "model",
                "parts": [{"text": "Try RivalTrips. "}, {"text": "Or others."}],
            },
            "groundingMetadata": {
                "webSearchQueries": ["best travel agent delhi"],
                "searchEntryPoint": {"renderedContent": "<div>chips</div>"},
                "groundingChunks": [
                    {
                        "web": {
                            "uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/x1",
                            "title": "rivaltrips.example",
                        }
                    }
                ],
            },
        }
    ]
}
PERPLEXITY_ANSWER = {
    "model": "perplexity/sonar",
    "status": "completed",
    "output": [
        {
            "type": "search_results",
            "results": [{"id": 1, "title": "Top agents", "url": "https://citymag.example/top"}],
        },
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "Hillside Travels.", "annotations": []}],
        },
    ],
}
SECRET = SecretStr("test-key-not-real")


def test_documented_answers_are_parsed() -> None:
    got = assistants.parse_openai(OPENAI_ANSWER, "asked-model")
    assert got.text == "Hillside Travels and RivalTrips are popular."
    assert got.sources == [
        assistants.Source(
            "https://www.hillside.example/about", "About Hillside", "hillside.example"
        )
    ]
    assert got.model == "gpt-6.3-astra"
    gem = assistants.parse_gemini(GEMINI_ANSWER, "gemini-3.8-flash")
    assert gem.text == "Try RivalTrips. Or others."
    # The link is Google's redirect; the site is the title Google gives.
    assert gem.sources[0].domain == "rivaltrips.example"
    assert gem.suggestions_html == "<div>chips</div>"
    assert gem.model == "gemini-3.8-flash"
    pplx = assistants.parse_perplexity(PERPLEXITY_ANSWER, "fast")
    assert (pplx.text, pplx.sources[0].domain) == ("Hillside Travels.", "citymag.example")
    for parse in (assistants.parse_openai, assistants.parse_gemini, assistants.parse_perplexity):
        with pytest.raises(assistants.ReadFailedError) as err:
            parse({"output": [], "candidates": []}, "m")
        assert err.value.code == "no_answer"


async def test_live_readers_send_the_question_only() -> None:
    seen: list[httpx.Request] = []
    answers = {
        "api.openai.com": OPENAI_ANSWER,
        "generativelanguage.googleapis.com": GEMINI_ANSWER,
        "api.perplexity.ai": PERPLEXITY_ANSWER,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answers[request.url.host])

    keys = assistants.Keys(openai=SECRET, gemini=SECRET, perplexity=SECRET)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        for provider in ("chatgpt", "gemini", "perplexity"):
            reader = assistants.live_reader(provider, keys, http)
            assert reader is not None
            assert not reader.simulated
            await reader.ask("best travel agent in Delhi", "IN")
        assert assistants.live_reader("chatgpt", assistants.Keys(), http) is None
    openai, gemini, pplx = (json.loads(r.content) for r in seen)
    assert seen[0].url == "https://api.openai.com/v1/responses"
    assert seen[0].headers["authorization"] == "Bearer test-key-not-real"
    assert openai == {
        "model": "gpt-6.3-astra",
        "tools": [
            {"type": "web_search", "user_location": {"type": "approximate", "country": "IN"}}
        ],
        "tool_choice": "required",
        "input": "best travel agent in Delhi",
    }
    assert seen[1].url.path == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert seen[1].headers["x-goog-api-key"] == "test-key-not-real"
    assert "key" not in str(seen[1].url)
    assert gemini == {
        "contents": [{"parts": [{"text": "best travel agent in Delhi"}]}],
        "tools": [{"google_search": {}}],
    }
    assert seen[2].url == "https://api.perplexity.ai/v1/agent"
    assert pplx == {"effort": "fast", "input": "best travel agent in Delhi"}


MESSAGES_ANSWER: dict[str, Any] = {
    # The documented Messages API shape with the web search tool (Claude; DeepSeek's
    # endpoint answers in the same blocks).
    "model": "claude-opus-5-5",
    "stop_reason": "end_turn",
    "content": [
        {"type": "text", "text": "I'll look that up. "},
        {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}},
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srvtoolu_1",
            "content": [
                {
                    "type": "web_search_result",
                    "url": "https://citymag.example/best",
                    "title": "Best",
                },
                {
                    "type": "web_search_result",
                    "url": "https://www.hillside.example/",
                    "title": "Hillside",
                },
            ],
        },
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srvtoolu_2",
            "content": {"type": "web_search_tool_result_error", "error_code": "unavailable"},
        },
        {
            "type": "text",
            "text": "Hillside Travel is a common pick.",
            "citations": [
                {
                    "type": "web_search_result_location",
                    "url": "https://www.hillside.example/",
                    "title": "Hillside",
                    "cited_text": "Hillside Travel plans trips",
                }
            ],
        },
    ],
}


def test_a_messages_answer_is_parsed() -> None:
    got = assistants.parse_messages("Claude", MESSAGES_ANSWER, "asked-model")
    assert got.text == "I'll look that up. Hillside Travel is a common pick."
    # The cited page first, each page once; a failed search has no pages.
    assert [(s.url, s.domain) for s in got.sources] == [
        ("https://www.hillside.example/", "hillside.example"),
        ("https://citymag.example/best", "citymag.example"),
    ]
    assert got.model == "claude-opus-5-5"
    with pytest.raises(assistants.ReadFailedError) as refused:
        assistants.parse_messages("Claude", {"stop_reason": "refusal", "content": []}, "m")
    assert refused.value.code == "refused"
    with pytest.raises(assistants.ReadFailedError) as empty:
        assistants.parse_messages("DeepSeek", {"content": []}, "m")
    assert empty.value.code == "no_answer"


async def test_deepseek_is_sent_the_question_only() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={**MESSAGES_ANSWER, "model": "deepseek-flash"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        reader = assistants.live_reader("deepseek", assistants.Keys(deepseek=SECRET), http)
        assert reader is not None
        got = await reader.ask("best travel agent in Delhi", "IN")
    assert seen[0].url == "https://api.deepseek.com/anthropic/v1/messages"
    assert seen[0].headers["x-api-key"] == "test-key-not-real"
    assert json.loads(seen[0].content) == {
        "model": "deepseek-flash",
        "max_tokens": 4096,
        "messages": [{"role": "user", "content": "best travel agent in Delhi"}],
        "tools": [{"type": "deepseek_web_search", "name": "deepseek_web_search"}],
    }
    assert got.model == "deepseek-flash"


class FakeMessage:
    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body

    def model_dump(self, mode: str = "python") -> dict[str, Any]:
        return self.body


class FakeMessages:
    def __init__(self, script: list[Any]) -> None:
        self.script, self.calls = script, list[dict[str, Any]]()

    async def create(self, **kwargs: Any) -> FakeMessage:
        self.calls.append(json.loads(json.dumps(kwargs)))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return FakeMessage(step)


class FakeClaude:
    def __init__(self, script: list[Any]) -> None:
        self.messages = FakeMessages(script)


async def test_claude_is_sent_the_question_and_a_paused_turn_goes_on() -> None:
    paused = {
        "stop_reason": "pause_turn",
        "content": [
            {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}}
        ],
    }
    client = FakeClaude([paused, MESSAGES_ANSWER])
    reader = assistants.ClaudeAssistant(SECRET, "claude-opus-5-5", cast(Any, client))
    got = await reader.ask("best travel agent in Delhi", "IN")
    first, second = client.messages.calls
    assert first == {
        "model": "claude-opus-5-5",
        "max_tokens": 4096,
        "output_config": {"effort": "low"},
        "messages": [{"role": "user", "content": "best travel agent in Delhi"}],
        "tools": [
            {
                "type": "web_search_20260318",
                "name": "web_search",
                "max_uses": 3,
                "allowed_callers": ["direct"],
                "user_location": {"type": "approximate", "country": "IN"},
            }
        ],
    }
    # The paused turn is sent back unchanged, with no extra user message.
    assert second["messages"][1:] == [{"role": "assistant", "content": paused["content"]}]
    assert got.text.endswith("Hillside Travel is a common pick.")
    assert got.sources[0].domain == "hillside.example"


async def test_a_claude_refusal_never_shows_the_key() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.AuthenticationError(
        "invalid x-api-key test-key-not-real",
        response=httpx2.Response(401, request=request),
        body=None,
    )
    reader = assistants.ClaudeAssistant(SECRET, "m", cast(Any, FakeClaude([error])))
    with pytest.raises(assistants.ReadFailedError) as failed:
        await reader.ask("best travel agent in Delhi", "IN")
    assert (failed.value.code, failed.value.retry) == ("key_refused", False)
    assert "test-key-not-real" not in str(failed.value)


@pytest.mark.parametrize(
    ("status", "code", "retry"),
    [
        (401, "key_refused", False),
        (429, "rate_limited", True),
        (503, "provider_down", True),
        (400, "provider_error", False),
    ],
)
async def test_a_refusal_never_shows_the_key(status: int, code: str, retry: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "test-key-not-real is bad"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        reader = assistants.OpenAiAssistant(SECRET, "m", http)
        with pytest.raises(assistants.ReadFailedError) as err:
            await reader.ask("anything at all", "IN")
    assert (err.value.code, err.value.retry) == (code, retry)
    assert "test-key" not in err.value.detail


class Scripted:
    """A live reader that answers from a script, in order."""

    simulated = False

    def __init__(self, provider: str, script: list[assistants.Reading | Exception]) -> None:
        self.provider = provider
        self.script = script
        self.asked: list[tuple[str, str]] = []

    async def ask(self, question: str, country: str) -> assistants.Reading:
        self.asked.append((question, country))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture
async def keyed(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    """The API with an OpenAI key only."""
    settings = Settings(environment="ci", openai_api_key=SECRET)
    async for c in make_client(test_db, settings=settings):
        yield c


@pytest.mark.integration
async def test_a_live_check_waits_for_the_worker(keyed: AsyncClient, test_db: DbHandles) -> None:
    t = await team(keyed, test_db)
    reach = (await t.call("viewer", "GET", "/ai-search/assistants")).json()
    assert [(p["key"], p["available"], p["simulated"]) for p in reach] == [
        ("chatgpt", True, False),
        ("gemini", False, False),
        ("perplexity", False, False),
        ("claude", False, False),
        ("deepseek", False, False),
    ]
    assert reach[0]["needs"] is None
    assert "Gemini API key" in reach[1]["needs"]
    for text in ("best travel agent in Delhi", "cheap Goa packages", "who books visas"):
        await t.made("marketer", "POST", "/ai-search-questions", {"text": text})
    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "live"})
    assert (check["status"], check["finished_at"], check["data_realm"]) == ("running", None, "live")
    by = {(a["provider"], a["question"]): a for a in check["answers"]}
    assert {a["status"] for a in by.values() if a["provider"] == "chatgpt"} == {"waiting"}
    others = [a for a in by.values() if a["provider"] != "chatgpt"]
    assert {a["status"] for a in others} == {"unavailable"}
    assert all(a["reason"].startswith("needs_key") for a in others)
    # Nothing answered yet: unavailable, not 0.
    assert check["tallies"][0]["named"]["status"] == "unavailable"

    org, check_id = UUID(t.org), UUID(check["id"])
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.event_type == service.CHECK_REQUESTED,
                    OutboxEvent.organization_id == org,
                )
            )
        )
    assert [(e.entity_id, e.data["waiting"]) for e in events] == [(check_id, 3)]

    ids = await service.waiting_ids(test_db.app_maker, org, check_id)
    assert len(ids) == 3
    name = check["names"][0]
    reader = Scripted(
        "chatgpt",
        [
            assistants.Reading(f"Try {name} first.", [], "gpt-test"),
            assistants.ReadFailedError("rate_limited", "busy", retry=True),
            assistants.ReadFailedError("rate_limited", "busy", retry=True),
            assistants.ReadFailedError("key_refused", "refused"),
        ],
    )

    def reader_for(provider: str) -> assistants.Reader | None:
        return reader if provider == "chatgpt" else None

    ask = service.ask
    assert await ask(test_db.app_maker, org, ids[0], reader_for, last_try=False) == "answered"
    # Busy and not the last try: still waiting, so the worker asks again.
    assert await ask(test_db.app_maker, org, ids[1], reader_for, last_try=False) == "waiting"
    assert await ask(test_db.app_maker, org, ids[1], reader_for, last_try=True) == "failed"
    assert await ask(test_db.app_maker, org, ids[2], reader_for, last_try=False) == "failed"
    # Asked already: not asked twice.
    assert await ask(test_db.app_maker, org, ids[0], reader_for) == "answered"
    assert len(reader.asked) == 4
    assert {country for _, country in reader.asked} == {"IN"}
    assert all(name not in question for question, _ in reader.asked)

    await service.finish(test_db.app_maker, org, check_id)
    await service.finish(test_db.app_maker, org, check_id)  # once
    done = (await t.call("viewer", "GET", f"/ai-search-checks/{check['id']}")).json()
    assert done["status"] == "done"
    assert done["finished_at"] is not None
    every, only = done["tallies"][0], done["tallies"][1]
    assert (only["provider"], only["asked"]) == ("chatgpt", 3)
    assert (every["asked"], every["answered"]["value"], every["named"]["value"]) == (15, "1", "1")
    reasons = sorted(a["reason"] for a in done["answers"] if a["status"] == "failed")
    assert reasons == ["key_refused: refused", "rate_limited: busy"]
    async with tenant_session(ctx, test_db.app_maker) as session:
        finished = list(
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.action == "ai_search.check.finished",
                    AuditEvent.organization_id == org,
                )
            )
        )
    assert len(finished) == 1


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.mark.temporal
async def test_the_workers_ask_a_live_check(
    keyed: AsyncClient,
    temporal_client: Client,
    test_db: DbHandles,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    settings = Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")
    t = await team(keyed, test_db)
    await t.made("marketer", "POST", "/ai-search-questions", {"text": "best travel agent in Delhi"})
    await drain(relay_maker)
    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "live"})

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=OPENAI_ANSWER)

    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=None,  # type: ignore[arg-type]
        limiter=None,
        ai_search_keys=assistants.Keys(openai=SECRET),
        ai_search_http=http,
    )
    try:
        async with (
            build_worker(temporal_client, settings, "orchestration", deps),
            build_worker(temporal_client, settings, "connectors", deps),
        ):
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                AiSearchCheckWorkflow.run, f"ai-search-check:{check['id']}"
            )
            report: AiSearchCheckReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.aclose()
        await http.aclose()
    assert (report.asked, report.answered) == (1, 1)
    done = (await t.call("viewer", "GET", f"/ai-search-checks/{check['id']}")).json()
    assert done["status"] == "done"
    (answer,) = [a for a in done["answers"] if a["provider"] == "chatgpt"]
    assert (answer["status"], answer["model"]) == ("answered", "gpt-6.3-astra")
    assert answer["sources"][0]["domain"] == "hillside.example"


# --- what to fix (AS.3) ------------------------------------------------------------------------


def _a(n: int, provider: str, named: bool, **more: Any) -> advising.Answer:
    base: dict[str, Any] = {"cited": False, "sources": [], "competitors": []}
    return advising.Answer(
        id=f"a{n}",
        question_id=more.pop("q", "q1"),
        question=more.pop("question", "cheap Goa holiday packages"),
        provider=provider,
        named=named,
        **{**base, **more},
    )


def test_what_to_fix_is_found_in_code() -> None:
    names = dict(assistants.NAMES)
    outside = [
        {"url": "https://citymag.example/top", "domain": "citymag.example", "own": False},
        {"url": "https://rivaltrips.example/", "domain": "rivaltrips.example", "own": False},
    ]
    rival = [{"competitor_id": "c1", "name": "RivalTrips", "named": True, "cited": True}]
    answers = [
        _a(1, "chatgpt", False, sources=outside, competitors=rival),
        _a(2, "gemini", False, sources=outside[:1]),
        _a(3, "perplexity", True),
    ]
    # No page of the site is about it: make one, and get listed where the answers came from.
    make, listed = advising.advise(answers, [], {}, names)
    assert (make.kind, make.missing, make.answer_ids) == (
        "make_page",
        ["chatgpt", "gemini"],
        ["a1", "a2"],
    )
    assert make.text.startswith("ChatGPT and Gemini did not name you")
    assert "no page of your site" in make.text
    # Bug t2-8: without a website on record the advice does not speak of "your site".
    no_site = advising.advise(answers, [], {}, names, has_site=False)[0]
    assert "no website on record" in no_site.text
    assert "your site" not in no_site.text
    assert listed.kind == "get_listed"
    assert listed.sources == [
        {"domain": "citymag.example", "answers": 2},
        {"domain": "rivaltrips.example", "answers": 1},
    ]
    assert listed.competitors == ["RivalTrips"]

    pages = [
        advising.Page("https://hillside.example/about", "About us"),
        advising.Page("https://hillside.example/goa-packages/", "Goa holiday packages from Delhi"),
        advising.Page("https://hillside.example/goa", "Goa"),
    ]
    issues = {"hillside.example/goa-packages": ["The page has no description."]}
    improve = advising.advise(answers, pages, issues, names)[0]
    assert (improve.kind, improve.page_url) == (
        "improve_page",
        "https://hillside.example/goa-packages/",
    )
    assert improve.issues == ["The page has no description."]
    # One matching word is not enough to call a page a match.
    assert advising.closest("cheap Goa holiday packages", pages[:1] + pages[2:]) is None

    # Named everywhere: nothing to fix, unless a cited page of its own has open problems.
    own = [{"url": "https://www.hillside.example/goa-packages", "domain": "x", "own": True}]
    fine = [_a(4, "chatgpt", True, cited=True, sources=own)]
    assert advising.advise(fine, pages, {}, names) == []
    (fix,) = advising.advise(fine, pages, issues, names)
    assert (fix.kind, fix.answer_ids, fix.missing) == ("fix_cited_page", ["a4"], [])
    # One full stop between the problems and the next sentence, and one item for the page
    # however many questions it answered to.
    assert ".." not in fix.text
    assert fix.text.endswith(
        "open problems: The page has no description. Fix them so what they quote is right."
    )
    again = [*fine, _a(6, "gemini", True, cited=True, sources=own, q="q2", question="Goa trips")]
    (one,) = advising.advise(again, pages, issues, names)
    assert (one.kind, one.answer_ids) == ("fix_cited_page", ["a4", "a6"])

    # The question most assistants missed comes first.
    mixed = [*answers, _a(5, "chatgpt", False, q="q0", question="visa help for Europe trips")]
    assert [s.question_id for s in advising.advise(mixed, [], {}, names)] == ["q1", "q1", "q0"]


@pytest.mark.integration
async def test_advice_rests_on_the_newest_check(t: Team, test_db: DbHandles) -> None:
    empty = (await t.call("viewer", "GET", "/ai-search/advice?realm=demo")).json()
    assert (empty["check_id"], empty["suggestions"], empty["sampled"]) == (None, [], True)
    await t.made(
        "marketer", "PUT", "/ai-search/profile", {"domains": ["hillside.example"], "country": "IN"}
    )
    for text in ("cheap Goa holiday packages", "best travel agent in Delhi", "visa help [fail]"):
        await t.made("marketer", "POST", "/ai-search-questions", {"text": text})
    org, brand = UUID(t.org), UUID(t.brand)
    ctx = OrgContext(org_id=org, actor_type="system", actor_id=org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        session.add(
            ResearchSource(
                id=uuid7(),
                organization_id=org,
                brand_id=brand,
                kind="web_page",
                title="Goa holiday packages",
                url="https://www.hillside.example/goa-packages",
                retrieved_at=datetime.now(UTC),
                content_hash="0" * 64,
                snapshot_storage_key="test/goa.html",
                text_storage_key="test/goa.txt",
                max_grade="C",
                data_realm="live",
                created_by_type="agent",
            )
        )
    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    got = (await t.call("viewer", "GET", "/ai-search/advice?realm=demo")).json()
    assert (got["check_id"], got["method"], got["pages_known"]) == (
        check["id"],
        "ai_search_advice@1",
        1,
    )
    answers = {a["id"]: a for a in check["answers"]}
    missed = {
        a["question"] for a in answers.values() if a["status"] == "answered" and not a["named"]
    }
    kinds = {(s["question"], s["kind"]) for s in got["suggestions"]}
    assert {q for q, _ in kinds} == missed  # the failed question says nothing
    for s in got["suggestions"]:
        assert s["answer_ids"]
        assert all(answers[i]["named"] is False for i in s["answer_ids"])
        assert s["missing"] == sorted({answers[i]["provider"] for i in s["answer_ids"]})
    if "cheap Goa holiday packages" in missed:
        assert ("cheap Goa holiday packages", "improve_page") in kinds
    if "best travel agent in Delhi" in missed:
        assert ("best travel agent in Delhi", "make_page") in kinds
    assert (await t.call("viewer", "GET", "/ai-search/advice")).json()["check_id"] is None


# --- weekly (AS.4) -----------------------------------------------------------------------------


@pytest.mark.integration
async def test_a_scheduled_task_makes_the_check(t: Team) -> None:
    body = {"kind": "ai_search_check", "cadence": "weekly", "weekday": 1, "time_of_day": "09:00"}
    body["realm"] = "demo"
    assert (await t.call("viewer", "POST", "/scheduled-tasks", body)).status_code == 403
    task = await t.made("marketer", "POST", "/scheduled-tasks", body)
    assert (task["title"], task["data_realm"]) == ("AI search check", "demo")
    # No questions yet: nothing to do, not a failure.
    ran = await t.made("marketer", "POST", f"/scheduled-tasks/{task['id']}/run", None)
    assert (ran["status"], ran["reason_code"]) == ("skipped", "no_questions")
    await t.made("marketer", "POST", "/ai-search-questions", {"text": "best travel agent in Delhi"})
    ran = await t.made("marketer", "POST", f"/scheduled-tasks/{task['id']}/run", None)
    assert ran["status"] == "succeeded", ran
    (check,) = (await t.call("viewer", "GET", "/ai-search-checks?realm=demo")).json()
    assert (ran["result_ref_type"], ran["result_ref_id"]) == ("ai_search_check", check["id"])
    assert "sampled answers named the business" in ran["result"]
    # The same day again: one check a day, so the run is skipped.
    ran = await t.made("marketer", "POST", f"/scheduled-tasks/{task['id']}/run", None)
    assert (ran["status"], ran["reason_code"]) == ("skipped", "checked_today")
    # A live task with no key on the platform: skipped, with what is missing.
    live = await t.made("marketer", "POST", "/scheduled-tasks", {**body, "realm": "live"})
    ran = await t.made("marketer", "POST", f"/scheduled-tasks/{live['id']}/run", None)
    assert (ran["status"], ran["reason_code"]) == ("skipped", "no_assistant_reachable")


@pytest.mark.integration
async def test_a_check_is_dated_by_the_businesss_own_day(t: Team, test_db: DbHandles) -> None:
    """One check a day counts the brand's local date: a zone whose date differs from the
    UTC one now (east or west of UTC, whichever differs at this hour)."""
    now = datetime.now(UTC)
    zone = "Pacific/Kiritimati" if now.hour >= 10 else "Etc/GMT+12"  # UTC+14 or UTC-12
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(update(Brand).where(Brand.id == UUID(t.brand)).values(timezone=zone))
    await t.made("marketer", "POST", "/ai-search-questions", {"text": "cheap Goa packages"})
    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    local = datetime.now(ZoneInfo(zone)).date()
    assert local != now.date()
    assert check["checked_on"] == local.isoformat()
