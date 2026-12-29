"""First Hello (instant replies to comments): with it on, new comments are sorted by the
community manager as soon as a sync keeps them, and code decides what becomes of each
suggestion. Praise and simple questions with a checked reply are asked of the Action Gateway
in the agent's name, so the brand's level decides: a suggestion at L1, an approval at L2/L3,
sent alone at L4. Complaints, escalations and replies with a number, a link or a promise go
to a person; turning it off or a person answering first stops a reply that has not gone."""

import json
import re
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.audit.models import AuditEvent
from mos.community import first_hello, replies
from mos.community.models import CommunityTriage
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest, Approval
from mos.integrations.models import IntegrationAccount
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.leads import api as leads_api
from mos.leads.hunter_models import LeadSignal
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, community_triage
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.types import CommunityTriageRequest
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import body, commented, send
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_trend_flow import owner_ctx

INPUT = re.compile(r'<input contract="community.triage_request@1">\n(.*)\n</input>', re.S)
PRAISE = "Loved the Manali trip, thank you!"
THANKS = "Thank you for travelling with us!"
QUESTION = "Do you run trips to Spiti?"
PRICE = "How much is the Goa trip?"
UNSURE = "Is the Ladakh trip good for kids?"
DIRTY = "The bus was late and nobody called us back"
HUMAN = "Please let me talk to a human"
SPAM = "Buy 10k followers now at cheap-followers.example"


class Manager:
    """Answers each comment by its words, highly confident unless the comment is unsure."""

    name = "scripted"

    def __init__(self, answer: Callable[[str], tuple[str, str, str | None]] | None = None) -> None:
        self.inputs: list[dict[str, Any]] = []
        # (category, confidence, reply) by the item's text, in place of the comments' script.
        self.answer = answer

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        answers = []
        for c in given["comments"]:
            text = c["text"]
            category, confidence = "question", "high"
            reply: str | None = "Yes! We run them every month."
            if text == PRAISE:
                category, reply = "praise", THANKS
            elif text == PRICE:
                reply = "It starts at 4 nights for two."
            elif text == UNSURE:
                reply, confidence = "Yes, families love it.", "medium"
            elif text == DIRTY:
                category, reply = "complaint", "So sorry about the wait. We will message you."
            elif text == HUMAN:
                category, reply = "question", "Sure, a teammate will message you."
            elif text == SPAM:
                category, reply = "spam", None
            if self.answer is not None:
                category, confidence, reply = self.answer(text)
            answers.append(
                {
                    "ref": c["ref"],
                    "category": category,
                    "confidence": confidence,
                    "reply": reply,
                    "rationale": f"The comment reads as {category}.",
                }
            )
        return done(json.dumps({"comments": answers}))


def managers() -> list[AgentDefinition]:
    """Both versions as the repository has them, version 1 retired and version 2 active."""
    folder = registry.DEFINITIONS_DIR / "community"
    one = yaml.safe_load((folder / "d9.community_manager.v1.yaml").read_text())
    two = yaml.safe_load((folder / "d9.community_manager.v2.yaml").read_text())
    return [
        AgentDefinition.model_validate({**one, "status": "retired"}),
        AgentDefinition.model_validate({**two, "status": "active"}),
    ]


@pytest.fixture
def active_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    real = [d for d in registry.registry().versions() if d.id != first_hello.AGENT]
    agents = registry.Registry(real + managers())
    monkeypatch.setattr(first_hello, "agent_registry", lambda: agents)
    monkeypatch.setattr(replies, "agent_registry", lambda: agents)
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def level(t: Team, test_db: DbHandles, n: int) -> None:
    ctx = await owner_ctx(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await helpers.set_level(session, ctx, n, department="community")


async def turn(t: Team, on: bool, who: str = "owner") -> Any:
    return await t.call(who, "PUT", "/first-hello/comments", {"enabled": on})


async def open_triage(t: Team, test_db: DbHandles) -> CommunityTriage | None:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await session.scalar(
            select(CommunityTriage).where(CommunityTriage.status == "requested")
        )


async def sort(t: Team, test_db: DbHandles, row: CommunityTriage, provider: Manager) -> str:
    """The CommunityTriage workflow's steps, as the worker runs them."""
    ctx = system(t)
    request = CommunityTriageRequest(org_id=UUID(t.org), triage_id=row.id)
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await community_triage.prepare(session, ctx, request, f"test/{row.id}")
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session,
            ctx,
            AgentServices(gateway, LocalHashingEmbedder()),
            step.task_id,
            final_attempt=True,
        )
        assert ran.execution is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        done_step = await community_triage.record(session, ctx, request, step.task_id)
    return done_step.status


async def answers(t: Team) -> dict[str, dict[str, Any]]:
    comments = {c["id"]: c["text"] for c in (await t.call("viewer", "GET", "/comments")).json()}
    rows = (await t.call("viewer", "GET", "/first-hello-answers")).json()
    return {comments[r["comment_id"]]: r for r in rows}


async def reply_of(t: Team, reply_id: str) -> dict[str, Any]:
    (row,) = [r for r in (await t.call("viewer", "GET", "/replies")).json() if r["id"] == reply_id]
    return dict(row)


# --- what code decides -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "confidence", "comment", "reply", "expected"),
    [
        ("praise", "high", PRAISE, THANKS, ("ask", None)),
        ("question", "high", QUESTION, "Yes! Message us and we'll share the plan.", ("ask", None)),
        ("escalate", "high", "I'll sue", None, ("handed_off", "escalated")),
        ("question", "high", HUMAN, "Sure!", ("handed_off", "escalated")),
        ("complaint", "high", DIRTY, "So sorry.", ("handed_off", "complaint")),
        ("spam", "high", SPAM, None, ("skipped", None)),
        ("praise", "high", PRAISE, None, ("skipped", None)),
        ("praise", "medium", PRAISE, THANKS, ("handed_off", "not_confident")),
        ("question", "high", PRICE, "From ₹4,999.", ("handed_off", "needs_check")),
        ("question", "high", QUESTION, "See skyline.example/spiti", ("handed_off", "needs_check")),
        (
            "question",
            "high",
            QUESTION,
            "Yes, and we guarantee a seat.",
            ("handed_off", "always_human"),
        ),
    ],
)
def test_only_checked_replies_to_praise_and_simple_questions_are_asked(
    category: str, confidence: str, comment: str, reply: str | None, expected: tuple[str, Any]
) -> None:
    found = first_hello.decide(
        category=category, confidence=confidence, comment=comment, reply=reply
    )
    assert (found.status, found.code) == expected
    assert found.status == "ask" or found.reason


BOOKING = "https://app.example.com/book/skyline/7Kq2xZ"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (f"Happy to help! Book a call here: {BOOKING}", "ask"),
        (f"Book a call: {BOOKING}.", "ask"),
        # Anything added to the link, another link or a number still goes to a person.
        (f"Book a call: {BOOKING}?ref=1", "handed_off"),
        (f"Book a call: {BOOKING}x", "handed_off"),
        (f"Book a call: {BOOKING} or see skyline.example/kerala", "handed_off"),
        (f"Book a call: {BOOKING}, from ₹4,999.", "handed_off"),
    ],
)
def test_only_the_leads_own_booking_link_may_go_without_a_person(reply: str, expected: str) -> None:
    found = first_hello.decide(
        category="question",
        confidence="high",
        comment=QUESTION,
        reply=reply,
        allowed_links=[BOOKING],
    )
    assert found.status == expected
    # Without the lead's link, the same reply waits for a person.
    without = first_hello.decide(
        category="question", confidence="high", comment=QUESTION, reply=reply
    )
    assert (without.status, without.code) == ("handed_off", "needs_check")


# --- the setting -----------------------------------------------------------------------------


@pytest.fixture
def draft_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """Version 2 as a draft (before its eval): version 1 is delegated nothing."""
    real = [d for d in registry.registry().versions() if d.id != first_hello.AGENT]
    one, two = managers()
    agents = registry.Registry(
        [
            *real,
            one.model_copy(update={"status": "active"}),
            two.model_copy(update={"status": "draft"}),
        ]
    )
    monkeypatch.setattr(first_hello, "agent_registry", lambda: agents)


@pytest.mark.integration
@pytest.mark.usefixtures("draft_manager")
async def test_it_cannot_be_turned_on_before_the_manager_passed_its_eval(t: Team) -> None:
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    assert (state["enabled"], state["ready"]) == (False, False)
    refused = await turn(t, True)
    assert (refused.status_code, refused.json()["code"]) == (409, "assistant_not_ready")


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_only_people_with_the_right_turn_it_on_and_it_is_audited(
    t: Team, test_db: DbHandles
) -> None:
    assert (await turn(t, True, "viewer")).status_code == 403
    on = await turn(t, True, "marketer")
    assert on.status_code == 200, on.text
    assert (on.json()["enabled"], on.json()["ready"]) == (True, True)
    assert (
        await t.call("owner", "PUT", "/first-hello/nothing", {"enabled": True})
    ).status_code == 422
    off = await turn(t, False)
    assert off.json()["enabled"] is False
    async with tenant_session(system(t), test_db.app_maker) as session:
        actions = list(
            await session.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.action.like("first_hello.turned_%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert actions == ["first_hello.turned_on", "first_hello.turned_off"]


# --- sorting and deciding --------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_new_comments_are_sorted_at_once_and_at_l1_replies_stay_suggestions(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    owner = await owner_ctx(t)
    assert (await turn(t, True)).status_code == 200
    await commented(
        t, test_db, s3_store, "ig-fh-l1", PRAISE, PRICE, UNSURE, DIRTY, HUMAN, SPAM, "I'll sue you"
    )
    row = await open_triage(t, test_db)
    assert row is not None
    # Started by First Hello for the person who turned it on; the rule's escalation is left out.
    assert (row.auto, row.requested_by, len(row.comment_ids)) == (True, owner.user_id, 6)
    # One at a time: the button waits while First Hello's sorting runs.
    busy = await t.call("marketer", "POST", "/comment-triages")
    assert (busy.status_code, busy.json()["code"]) == (409, "too_many_requests")

    assert await sort(t, test_db, row, Manager()) == "answered"
    found = await answers(t)
    assert {k: (v["status"], v["handoff_code"]) for k, v in found.items()} == {
        PRAISE: ("suggested", None),
        PRICE: ("handed_off", "needs_check"),
        UNSURE: ("handed_off", "not_confident"),
        DIRTY: ("handed_off", "complaint"),
        HUMAN: ("handed_off", "escalated"),
        SPAM: ("skipped", None),
    }
    assert all(v["reason"] for v in found.values())
    assert found[PRAISE]["answer"] == THANKS
    # Nothing was asked of the gateway at L1.
    assert (await t.call("viewer", "GET", "/replies")).json() == []
    comments = {c["text"]: c for c in (await t.call("viewer", "GET", "/comments")).json()}
    assert comments[HUMAN]["status"] == "escalated"
    assert comments[HUMAN]["escalated_because"].startswith("sales_handoff_words@1")
    assert comments[PRAISE]["suggested_reply"] == THANKS
    assert found[PRAISE]["text"] == PRAISE
    assert found[PRAISE]["replied_in_seconds"] is None
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    speed = state["today"].pop("median_reply_seconds")
    assert state["today"] == {"replied": 0, "suggested": 1, "handed_off": 4, "skipped": 1}
    # Nothing was sent: unavailable, never zero (constraint 6).
    assert (speed["status"], speed["value"], speed["classification"]) == (
        "unavailable",
        None,
        "unavailable",
    )
    assert speed["reason"]
    assert [(c["channel"], c["level"], c["sends_alone"]) for c in state["channels"]] == [
        ("instagram", 1, False)
    ]


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_at_l4_thanks_go_out_alone_in_the_agents_name(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-fh-l4", PRAISE, DIRTY)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    found = await answers(t)
    assert found[DIRTY]["status"] == "handed_off"
    thanks = found[PRAISE]
    assert thanks["status"] == "replied"
    reply = await reply_of(t, thanks["reply_id"])
    assert (reply["status"], reply["text"], reply["requested_by_agent"]) == (
        "queued",
        THANKS,
        "d9.community_manager@2",
    )
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as session:
        (request,) = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "community.reply")
            )
        )
    assert (request.requester_type, request.requester_ref, request.decision) == (
        "agent",
        "d9.community_manager@2",
        "allow",
    )
    assert (request.autonomy_level, request.department, request.channel) == (
        4,
        "community",
        "instagram",
    )
    today = (await t.call("viewer", "GET", "/first-hello/comments")).json()["today"]
    assert today["replied"] == 1
    # How fast it went: from the comment's own time to the platform confirming the reply.
    took = (await answers(t))[PRAISE]["replied_in_seconds"]
    assert isinstance(took, int)
    assert took >= 0
    speed = today["median_reply_seconds"]
    assert (speed["status"], speed["value"], speed["unit"], speed["classification"]) == (
        "ok",
        str(took),
        "seconds",
        "calculated",
    )
    # The twin's comments are practice ones: badged demo.
    assert (speed["rows"], speed["data_realm"]) == (1, "demo")


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_at_l3_the_reply_waits_and_turning_it_off_stops_it(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-fh-l3", PRAISE)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    thanks = (await answers(t))[PRAISE]
    assert await send(t, test_db, s3_store, thanks["reply_id"]) == "awaiting_approval"
    async with tenant_session(system(t), test_db.app_maker) as session:
        assert await session.scalar(select(Approval).where(Approval.action_request_id.isnot(None)))
    assert (await turn(t, False)).status_code == 200
    reply = await reply_of(t, thanks["reply_id"])
    assert (reply["status"], reply["reason"]) == ("failed", first_hello.TURNED_OFF)
    after = (await answers(t))[PRAISE]
    assert (after["status"], after["reason"]) == ("skipped", first_hello.TURNED_OFF)


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_a_person_who_answers_first_stops_first_hellos_reply(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    assert (await turn(t, True)).status_code == 200
    _, _, (comment,) = await commented(t, test_db, s3_store, "ig-fh-first", PRAISE)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    thanks = (await answers(t))[PRAISE]
    mine = await t.call("marketer", "POST", f"/comments/{comment['id']}/replies", body("Thanks!"))
    assert mine.status_code == 201, mine.text
    assert (await reply_of(t, thanks["reply_id"]))["status"] == "failed"
    assert (await answers(t))[PRAISE]["status"] == "skipped"


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_a_lower_level_before_it_goes_keeps_it_as_a_suggestion(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-fh-lower", PRAISE)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    thanks = (await answers(t))[PRAISE]
    await level(t, test_db, 1)
    assert await send(t, test_db, s3_store, thanks["reply_id"]) == "failed"
    after = (await answers(t))[PRAISE]
    assert (after["status"], after["reason"]) == ("skipped", first_hello.LOWERED)


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_while_off_comments_wait_for_a_person_as_before(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await commented(t, test_db, s3_store, "ig-fh-off", PRAISE)
    assert await open_triage(t, test_db) is None
    # Turning it on starts it on what nobody has looked at yet.
    assert (await turn(t, True)).status_code == 200
    row = await open_triage(t, test_db)
    assert row is not None
    assert row.auto


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_comments_from_before_the_account_was_connected_are_never_answered_alone(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    pub, _, _ = await commented(t, test_db, s3_store, "ig-fh-history", PRAISE)
    # As if the account were connected after the comment was written: a month of comments
    # read on first connect is shown, not answered.
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            update(IntegrationAccount)
            .where(IntegrationAccount.id == UUID(pub["integration_account_id"]))
            .values(connected_at=datetime.now(UTC) + timedelta(hours=1))
        )
    assert (await turn(t, True)).status_code == 200
    assert await open_triage(t, test_db) is None


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_a_lead_ready_for_a_call_is_offered_the_booking_page_alone(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lead Hunter says which authors may be offered a call (mos.leads.api.booking_link_for,
    tested there): the agent sees that author's link, and only a reply holding exactly it goes
    without a person (any other link fails the agent's checks, test_agent_validation)."""
    asked: list[tuple[str, str]] = []

    async def booking_link_for(
        session: Any, brand_id: UUID, *, channel: str, author_ref: str, settings: Any = None
    ) -> str | None:
        asked.append((channel, author_ref))
        return BOOKING if author_ref == "u-0" else None

    monkeypatch.setattr(leads_api, "booking_link_for", booking_link_for)
    await level(t, test_db, 4)
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-fh-book", QUESTION, UNSURE)
    row = await open_triage(t, test_db)
    assert row is not None

    def answer(text: str) -> tuple[str, str, str | None]:
        if text == QUESTION:
            return "question", "high", f"Let's talk! Book a call: {BOOKING}"
        return "question", "high", "Yes, families love it."

    manager = Manager(answer)
    status = await sort(t, test_db, row, manager)
    async with tenant_session(system(t), test_db.app_maker) as session:
        kept = await session.get(CommunityTriage, row.id)
    assert status == "answered", kept and kept.reason
    (given,) = manager.inputs
    links = {c["text"]: c.get("booking_link") for c in given["comments"]}
    assert links == {QUESTION: BOOKING, UNSURE: None}
    # Read when the agent is asked, and again when its answer is kept.
    assert sorted(set(asked)) == [("instagram", "u-0"), ("instagram", "u-1")]
    assert len(asked) == 4
    found = await answers(t)
    assert found[QUESTION]["status"] == "replied"
    reply = await reply_of(t, found[QUESTION]["reply_id"])
    assert reply["text"] == f"Let's talk! Book a call: {BOOKING}"
    assert found[UNSURE]["status"] == "replied"


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_a_question_first_hello_read_is_noted_to_lead_hunter(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-fh-lead", QUESTION, PRAISE)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    question = next(
        c for c in (await t.call("viewer", "GET", "/comments")).json() if c["text"] == QUESTION
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        noted = list(await session.scalars(select(LeadSignal).where(LeadSignal.source == "note")))
    # Only the question, once: praise is not a buying sign.
    assert [s.source_id for s in noted] == [UUID(question["id"])]
    assert noted[0].excerpt == "Asked a question that First Hello read on Instagram."
