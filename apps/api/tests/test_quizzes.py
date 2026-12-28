"""Quiz Hook (``mos.quizzes``): the result is worked out in code, details come after the
result, each offers box is its own opt-in, and a quiz never lifts a do-not-contact entry."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from mos.contacts.models import ConsentEvent, Contact
from mos.core.config import get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.leads.hunter_models import Lead, LeadSignal
from mos.paylinks import tokens
from mos.quizzes import service
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


def quiz(**fields: Any) -> dict[str, Any]:
    """Which trip suits you? Two questions, three results."""
    return {
        "title": "Which trip suits you?",
        "intro": "Three questions, one minute.",
        "questions": [
            {
                "key": "pace",
                "text": "Your perfect day?",
                "answers": [
                    {"key": "slow", "text": "A hammock", "points": {"beach": 2}},
                    {"key": "climb", "text": "A summit", "points": {"hills": 2}},
                    {"key": "walk", "text": "Old streets", "points": {"city": 2, "hills": 1}},
                ],
            },
            {
                "key": "food",
                "text": "Dinner?",
                "answers": [
                    {"key": "fish", "text": "Grilled fish", "points": {"beach": 1}},
                    {"key": "momo", "text": "Momos", "points": {"hills": 1}},
                    {"key": "chaat", "text": "Street chaat", "points": {"city": 2}},
                ],
            },
        ],
        "outcomes": [
            {"key": "beach", "title": "Beach days", "text": "Goa is calling."},
            {
                "key": "hills",
                "title": "Hill air",
                "text": "Try Manali.",
                "link_url": "https://trips.example/hills",
            },
            {"key": "city", "title": "City lights", "text": "Jaipur for you."},
        ],
        **fields,
    }


def test_the_result_is_the_most_points_and_a_tie_goes_to_the_first_listed() -> None:
    body = service.QuizIn.model_validate(quiz())
    questions, outcomes = service._checked(body)
    assert service.result_of(questions, outcomes, ["slow", "fish"]) == "beach"
    assert service.result_of(questions, outcomes, ["walk", "chaat"]) == "city"
    # hills 2 + 1 = 3 against beach 0, city 0
    assert service.result_of(questions, outcomes, ["climb", "momo"]) == "hills"
    # beach 2 + 0, hills 0 + 1 ... beach 2, hills 1: beach. Then a tie: walk (city 2, hills 1)
    # and fish (beach 1): city 2 beats hills 1 and beach 1.
    assert service.result_of(questions, outcomes, ["walk", "fish"]) == "city"
    # A real tie: slow (beach 2) and chaat (city 2) goes to beach, listed first.
    assert service.result_of(questions, outcomes, ["slow", "chaat"]) == "beach"
    for bad in (["slow"], ["slow", "nope"], ["slow", "fish", "momo"]):
        with pytest.raises(ProblemError) as refused:
            service.result_of(questions, outcomes, bad)
        assert refused.value.code == "invalid_answers"


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"asks_email": False, "asks_phone": False}, "ask for an email address"),
        ({"outcomes": quiz()["outcomes"] + [{"key": "x", "title": "X", "text": "x"}]}, "no answer"),
        ({"title": "   "}, "write something"),
    ],
)
def test_a_quiz_that_cannot_work_is_refused(change: dict[str, Any], words: str) -> None:
    with pytest.raises(ValidationError) as refused:
        service.QuizIn.model_validate(quiz(**change))
    assert words in str(refused.value)


def test_points_to_an_unlisted_result_are_refused() -> None:
    body = quiz()
    body["questions"][0]["answers"][0]["points"] = {"moon": 1}
    with pytest.raises(ValidationError) as refused:
        service.QuizIn.model_validate(body)
    assert "not listed" in str(refused.value)


def page(made: dict[str, Any]) -> str:
    base, token = made["url"].rsplit("/", 1)
    assert base.endswith("/pay/quiz")
    return f"/api/v1/pay/quiz/{token}"


async def contacts_of(test_db: DbHandles, t: Team) -> list[Contact]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        return list(await session.scalars(select(Contact).order_by(Contact.created_at)))


@pytest.mark.integration
async def test_a_quiz_goes_live_gives_a_result_and_keeps_details_with_each_box_its_own_opt_in(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    assert (await t.call("viewer", "POST", "/quizzes", quiz())).status_code == 403
    bad_link = quiz()
    bad_link["outcomes"][1]["link_url"] = "http://trips.example/hills"
    refused = await t.call("marketer", "POST", "/quizzes", bad_link)
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_url")
    made = await t.made("marketer", "POST", "/quizzes", quiz())
    assert (made["status"], made["version"], made["finished"]) == ("draft", 1, 0)
    # A draft is not on its page.
    assert (await client.get(page(made))).status_code == 404

    live = await t.made("marketer", "POST", f"/quizzes/{made['id']}/status", {"status": "live"})
    assert live["status"] == "live"
    shown = (await client.get(page(made))).json()
    assert shown["title"] == "Which trip suits you?"
    assert "points" not in shown["questions"][0]["answers"][0]
    assert "Tick a box only if you also want offers" in shown["notice"]

    result = await client.post(f"{page(made)}/answers", json={"answers": ["climb", "momo"]})
    assert result.status_code == 200, result.text
    out = result.json()
    assert (out["title"], out["link_url"]) == ("Hill air", "https://trips.example/hills")
    wrong = await client.post(f"{page(made)}/answers", json={"answers": ["climb"]})
    assert (wrong.status_code, wrong.json()["code"]) == (422, "invalid_answers")

    # An offers box needs the address it is for.
    lacking = await client.post(
        f"{page(made)}/details",
        json={
            "answer_token": out["answer_token"],
            "email": "asha@example.com",
            "whatsapp_ok": True,
        },
    )
    assert lacking.status_code == 422, lacking.text
    kept = await client.post(
        f"{page(made)}/details",
        json={
            "answer_token": out["answer_token"],
            "name": "Asha",
            "email": "Asha@Example.com",
            "phone": "98765 43210",
            "email_ok": True,
        },
    )
    assert kept.status_code == 200, kept.text
    again = await client.post(
        f"{page(made)}/details", json={"answer_token": out["answer_token"], "email": "x@y.in"}
    )
    assert (again.status_code, again.json()["code"]) == (409, "details_given")

    [asha] = await contacts_of(test_db, t)
    # Lead Hunter has the finished quiz as a buying sign on that contact, once.
    async with tenant_session(OrgContext(UUID(t.org), "system", None), test_db.app_maker) as s:
        signals = (
            await s.execute(
                select(LeadSignal.kind, LeadSignal.source_id, Lead.contact_id)
                .join(Lead, Lead.id == LeadSignal.lead_id)
                .where(LeadSignal.brand_id == UUID(t.brand))
            )
        ).all()
    assert [(k, c) for k, _, c in signals] == [("quiz_completed", asha.id)]
    assert (asha.email, asha.phone, asha.source, asha.name) == (
        "asha@example.com",
        "+919876543210",
        "form",
        "Asha",
    )
    assert "quiz" in asha.tags
    one = await t.made("marketer", "GET", f"/contacts/{asha.id}", None)
    assert one["channels"]["email"]["reachable"] is True
    assert one["channels"]["email"]["consent"]["method"] == "form"
    assert one["channels"]["email"]["consent"]["notice_version"] == (
        f"quiz-notice-1:{made['id']}:v1"
    )
    # Not ticked: no WhatsApp offers.
    assert one["channels"]["whatsapp"]["why"] == "no_consent"

    read = await t.made("viewer", "GET", f"/quizzes/{made['id']}", None)
    assert (read["finished"], read["left_details"], read["email_ok"], read["whatsapp_ok"]) == (
        1,
        1,
        1,
        0,
    )
    assert {o["key"]: o["finished"] for o in read["outcomes"]} == {
        "beach": 0,
        "hills": 1,
        "city": 0,
    }
    # Names are people's details: a viewer does not see who answered.
    assert (await t.call("viewer", "GET", f"/quizzes/{made['id']}/responses")).status_code == 403
    listed = await t.call("marketer", "GET", f"/quizzes/{made['id']}/responses")
    [answered] = listed.json()
    assert (answered["name"], answered["outcome_key"], answered["email_ok"]) == (
        "Asha",
        "hills",
        True,
    )

    # A change once live is a new version; a closed quiz takes no answers.
    changed = await t.made("marketer", "PUT", f"/quizzes/{made['id']}", quiz(title="Trip quiz"))
    assert changed["version"] == 2
    await t.made("marketer", "POST", f"/quizzes/{made['id']}/status", {"status": "closed"})
    ended = (await client.get(page(made))).json()
    assert (ended["status"], ended["questions"]) == ("closed", [])
    late = await client.post(f"{page(made)}/answers", json={"answers": ["slow", "fish"]})
    assert (late.status_code, late.json()["code"]) == (409, "quiz_closed")


@pytest.mark.integration
async def test_a_quiz_finds_the_contact_already_kept_and_never_lifts_a_stop(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    ravi = await t.made("marketer", "POST", "/contacts", {"name": "Ravi", "phone": "9123456789"})
    stop = {
        "channel": "whatsapp",
        "status": "opted_out",
        "method": "manual",
        "evidence": "Asked us on the phone",
    }
    await t.made("marketer", "POST", f"/contacts/{ravi['id']}/consent", stop)
    made = await t.made("marketer", "POST", "/quizzes", quiz())
    await t.made("marketer", "POST", f"/quizzes/{made['id']}/status", {"status": "live"})
    out = (await client.post(f"{page(made)}/answers", json={"answers": ["slow", "fish"]})).json()
    kept = await client.post(
        f"{page(made)}/details",
        json={
            "answer_token": out["answer_token"],
            "name": "Someone else",
            "phone": "+91 91234 56789",
            "whatsapp_ok": True,
        },
    )
    assert kept.status_code == 200, kept.text
    [only] = await contacts_of(test_db, t)
    # The same contact, its name kept, and still on the do-not-contact list.
    assert (str(only.id), only.name) == (ravi["id"], "Ravi")
    one = await t.made("marketer", "GET", f"/contacts/{ravi['id']}", None)
    assert one["channels"]["whatsapp"]["reachable"] is False
    assert one["channels"]["whatsapp"]["why"] == "suppressed"
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        methods = list(
            await session.scalars(
                select(ConsentEvent.method)
                .where(ConsentEvent.contact_id == only.id)
                .order_by(ConsentEvent.recorded_at, ConsentEvent.id)
            )
        )
    assert methods == ["manual", "form"]


@pytest.mark.integration
async def test_tokens_name_one_quiz_and_one_answer_only(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    other = await team(client, test_db)
    mine = await t.made("marketer", "POST", "/quizzes", quiz())
    theirs = await other.made("marketer", "POST", "/quizzes", quiz())
    for x, q in ((t, mine), (other, theirs)):
        await x.made("marketer", "POST", f"/quizzes/{q['id']}/status", {"status": "live"})
    out = (await client.post(f"{page(mine)}/answers", json={"answers": ["slow", "fish"]})).json()
    # My answer's token on their quiz's page: not found.
    cross = await client.post(
        f"{page(theirs)}/details", json={"answer_token": out["answer_token"], "email": "a@b.in"}
    )
    assert cross.status_code == 404
    # A quiz token is not an answer token, and a forged one is not read.
    key = get_settings().payment_link_token_key
    forged = tokens.token(key, UUID(t.org), UUID(mine["id"]), tokens.QUIZ_ANSWER_PURPOSE)
    as_answer = await client.post(
        f"{page(mine)}/details", json={"answer_token": forged, "email": "a@b.in"}
    )
    assert as_answer.status_code == 404
    unknown = tokens.token(key, UUID(t.org), uuid4(), tokens.QUIZ_PURPOSE)
    assert (await client.get(f"/api/v1/pay/quiz/{unknown}")).status_code == 404
    # Their quiz is not mine to read in the app.
    assert (await t.call("marketer", "GET", f"/quizzes/{theirs['id']}")).status_code == 404
