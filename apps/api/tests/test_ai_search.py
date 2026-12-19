"""AI search visibility: a person lists the questions customers ask AI assistants; a check
asks each assistant (twins for demo) and reads every answer in code; numbers are sampled
and an assistant that did not answer is unavailable, not zero."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.ai_search import detect, service
from mos.ai_search.models import AiSearchAnswer
from mos.api.ai_search_routes import tally_out
from mos.audit.models import AuditEvent
from mos.connectors import ai_search as assistants
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_names_are_matched_as_whole_words() -> None:
    names = ["Aertrip", "Aer Trip"]
    assert detect.first_name("Try AERTRIP, or Yatra.", names) == "Aertrip"
    assert detect.first_name("Book with aer  trip today", names) == "Aer Trip"
    assert detect.first_name("Aertrips is a different company", names) is None
    assert detect.first_name("superaertrip.com", names) is None
    assert detect.first_name("Café Délice is lovely", ["Cafe Delice"]) == "Cafe Delice"
    assert detect.first_name("an AB test", ["AB"]) is None  # too short to match safely
    assert detect.first_name("Yatra first, then Aertrip", ["Aertrip", "Yatra"]) == "Yatra"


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
    seen = set()
    for n in range(8):
        got = await assistants.SimulatedAssistant("gemini", world, n).ask(asked, "IN")
        assert "RivalTrips" in got.text
        assert got.suggestions_html
        seen.add("Hillside Travels" in got.text)
    assert seen == {True, False}
    assert assistants.reader("chatgpt", "live") is None
    assert [p.available for p in service.providers("live")] == [False, False, False]
    assert all(p.needs for p in service.providers("live"))
    assert [p.simulated for p in service.providers("demo")] == [True, True, True]


@pytest.mark.integration
async def test_questions_and_names(t: Team) -> None:
    r = await t.call("viewer", "POST", "/ai-search-questions", {"text": "best hotel deals"})
    assert r.status_code == 403
    q = await t.made("marketer", "POST", "/ai-search-questions", {"text": " Best  hotel deals? "})
    assert q["text"] == "Best hotel deals?"
    r = await t.call("marketer", "POST", "/ai-search-questions", {"text": "best hotel DEALS?"})
    assert (r.status_code, r.json()["code"]) == (409, "already_asked")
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
    for bad in ({"names": ["ab"]}, {"domains": ["not a domain"]}, {"country": "1N"}):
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
    assert set(r.json()["detail"]) == {"chatgpt", "gemini", "perplexity"}
    assert (
        await t.call("viewer", "POST", "/ai-search-checks", {"realm": "demo"})
    ).status_code == 403

    check = await t.made("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert (check["status"], check["sampled"], check["method"]) == ("done", True, "ai_search@1")
    assert check["data_realm"] == "demo"
    assert check["domains"] == ["hillside.example"]
    answers = check["answers"]
    assert len(answers) == 9
    failed = [a for a in answers if a["status"] == "failed"]
    assert len(failed) == 3
    assert all(a["named"] is None and a["reason"] for a in failed)
    got = [a for a in answers if a["status"] == "answered"]
    assert len(got) == 6
    for a in got:
        assert a["named"] == (check["names"][0] in a["answer"])
        assert a["cited"] == any(s["own"] for s in a["sources"])
        assert [c["name"] for c in a["competitors"]] == ["RivalTrips"]
        assert (a["suggestions_html"] is not None) == (a["provider"] == "gemini")

    every, *each = check["tallies"]
    assert every["provider"] is None
    assert every["asked"] == 9
    assert every["answered"]["value"] == "6"  # the three that failed are not "not named"
    named = sum(1 for a in got if a["named"])
    assert every["named"]["value"] == str(named)
    assert every["named_share"]["value"] == f"{100 * named / 6:.1f}"
    assert every["named_share"]["classification"] == "estimated"
    assert every["named_share"]["notes"][0].startswith("Sampled")
    assert every["named"]["data_realm"] == "demo"
    assert [t_["provider"] for t_ in each] == ["chatgpt", "gemini", "perplexity"]
    assert all(t_["asked"] == 3 and t_["answered"]["value"] == "2" for t_ in each)
    assert check["competitors"][0]["answers"] == 6

    r = await t.call("marketer", "POST", "/ai-search-checks", {"realm": "demo"})
    assert (r.status_code, r.json()["code"]) == (409, "checked_today")
    one = (await t.call("viewer", "GET", f"/ai-search-checks/{check['id']}")).json()
    assert one["tallies"] == check["tallies"]
    assert len(one["answers"]) == 9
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
    out = tally_out(empty, "demo")
    assert (out.asked, out.named.status, out.named.value) == (3, "unavailable", None)
    assert out.named_share.reason == "no assistant answered in this check"
