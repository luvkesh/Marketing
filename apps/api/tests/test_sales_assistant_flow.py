"""The WhatsApp sales assistant, part 2 (backlog S.1.2): the assistant answers a customer's
message from the catalog and code decides what becomes of it. At the default level its
answer waits as a draft; at L3 a person approves it; at L4 a routine answer is sent through
the Action Gateway in the agent's name and verified on the twin. An order, an unsure answer
or an invented price goes to a person and nothing is sent."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.audit.models import AuditEvent
from mos.community import replies, sales_assistant
from mos.community.models import CommunityComment, CommunityReply
from mos.connectors.simulated.whatsapp import SAMPLE_MESSAGES
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest, Approval
from mos.integrations.models import IntegrationAccount
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks
from mos.orchestration import sales_assistant as flow
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import (
    ReplyReport,
    ReplyRequest,
    SalesAssistantReport,
    SalesAssistantRequest,
)
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import ReplyWorkflow, SalesAssistantWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_publications import connect
from tests.test_publish_engine import TOKENS
from tests.test_reply_workflow import settings, temporal_client  # noqa: F401 (fixtures)
from tests.test_sales_assistant import answers, assistants, product, turn
from tests.test_trend_flow import owner_ctx
from tests.test_whatsapp_inbox import body, inbox_of, read, send, twin

INPUT = re.compile(r'<input contract="sales.answer_request@1">\n(.*)\n</input>', re.S)
ASHA = SAMPLE_MESSAGES[0][0]
QUESTION = "Do you have fares to Shimla this weekend?"
ANSWER = "Yes! Our Shimla weekend for 2 nights is ₹8,999."
BOOK = "Please book it for me"
CHEAPER = "Is there a cheaper one?"
MAYBE = "Maybe something in the hills?"


class Assistant:
    """Answers by the customer's words: the catalog's price for Shimla, a hand-off for a
    booking, an invented price for "cheaper", and an unsure answer for "maybe"."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        text = given["message"]
        out: dict[str, Any] = {
            "intent": "product_question",
            "answer": ANSWER,
            "product_refs": ["SHIMLA-2N"],
            "handoff": False,
            "confidence": "high",
            "rationale": "The catalog states the price.",
        }
        if "book" in text:
            out |= {
                "intent": "order_or_booking",
                "answer": None,
                "product_refs": [],
                "handoff": True,
                "handoff_reason": "The customer wants to book the Shimla weekend.",
            }
        elif "cheaper" in text:
            out |= {"answer": "Sure, we can do Shimla for ₹4,999."}
        elif "Maybe" in text:
            out |= {"confidence": "medium"}
        return done(json.dumps(out))


@pytest.fixture
def active_assistant(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the sales assistant active."""
    real = [d for d in registry.registry().versions() if d.id != sales_assistant.AGENT]
    agents = registry.Registry(real + assistants())
    monkeypatch.setattr(sales_assistant, "agent_registry", lambda: agents)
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


def services(provider: Assistant) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def level(t: Team, test_db: DbHandles, n: int) -> None:
    ctx = await owner_ctx(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await helpers.set_level(session, ctx, n, department="community")


async def opened(t: Team) -> tuple[dict[str, Any], str]:
    """A brand with a product, the assistant on and a WhatsApp number whose first read
    brought Asha's question (given to the assistant) and Ravi's STOP."""
    await product(t)
    await turn(t, True)
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    assert (await read(t, account))["comments_new"] == 2
    return account, ref


async def writes(t: Team, account: dict[str, Any], ref: str, text: str) -> None:
    twin().receive(ref, ASHA, "Asha", text)
    assert (await read(t, account))["comments_new"] == 1


async def answer_of(t: Team, text: str) -> dict[str, Any]:
    comment = (await inbox_of(t))[text]
    (row,) = [a for a in await answers(t) if a["comment_id"] == comment["id"]]
    return row


async def run(
    t: Team, test_db: DbHandles, answer_id: str, provider: Assistant, *, before: Any = None
) -> str:
    """The workflow's steps, one after another: prepare, the agent, record. ``before`` runs
    between the agent and record (what happened while the assistant was reading)."""
    ctx = system(t)
    request = SalesAssistantRequest(org_id=UUID(t.org), answer_id=UUID(answer_id))
    async with tenant_session(ctx, test_db.app_maker) as session:
        step = await flow.prepare(session, ctx, request, f"test/{uuid7()}")
    if step.next == "done":
        return step.status
    assert step.task_id is not None
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, step.task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(
            session, ctx, services(provider), step.task_id, final_attempt=True
        )
        assert ran.execution is not None
    if before is not None:
        await before()
    async with tenant_session(ctx, test_db.app_maker) as session:
        return (await flow.record(session, ctx, request, step.task_id)).status


pytestmark = [pytest.mark.usefixtures("active_assistant")]


@pytest.mark.integration
async def test_at_the_default_level_the_answer_waits_as_a_draft_and_nothing_is_sent(
    t: Team, test_db: DbHandles
) -> None:
    _, ref = await opened(t)
    asked = await answer_of(t, QUESTION)
    provider = Assistant()
    assert await run(t, test_db, asked["id"], provider) == "drafted"
    row = await answer_of(t, QUESTION)
    assert (row["status"], row["answer"], row["product_refs"]) == (
        "drafted",
        ANSWER,
        ["SHIMLA-2N"],
    )
    assert (row["intent"], row["confidence"], row["agent_ref"]) == (
        "product_question",
        "high",
        "d9.sales_assistant@1",
    )
    assert (row["reason"], row["reply_id"]) == (sales_assistant.DRAFT_ONLY, None)
    # The message still waits in the inbox for a person; nothing went to the customer.
    assert (await inbox_of(t))[QUESTION]["status"] == "new"
    assert (await t.call("viewer", "GET", "/replies")).json() == []
    assert twin().sent(ref) == []
    # The agent saw the message and the catalog, and no phone number.
    (given,) = provider.inputs
    assert given["message"] == QUESTION
    assert [p["ref"] for p in given["products"]] == ["SHIMLA-2N"]
    assert ASHA not in json.dumps(given)
    # Running the steps again changes nothing.
    assert await run(t, test_db, asked["id"], provider) == "drafted"
    assert len(provider.inputs) == 1


@pytest.mark.integration
async def test_at_l4_a_routine_answer_is_sent_in_the_agents_name_and_a_booking_gets_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, ref = await opened(t)
    await level(t, test_db, 4)
    state = (await t.call("viewer", "GET", "/whatsapp-assistant")).json()
    assert (state["level"], state["sends_alone"]) == (4, True)
    asked = await answer_of(t, QUESTION)
    provider = Assistant()
    assert await run(t, test_db, asked["id"], provider) == "replied"
    row = await answer_of(t, QUESTION)
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    assert (row["reply_id"], row["reason"]) == (reply["id"], None)
    assert (reply["status"], reply["text"], reply["requested_by_agent"]) == (
        "queued",
        ANSWER,
        "d9.sales_assistant@1",
    )
    assert twin().sent(ref) == []

    # The Reply workflow's step: the gateway allows it as the agent, the twin takes it.
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    (message,) = twin().sent(ref)
    assert (message.to, message.text) == (ASHA, ANSWER)
    question = (await inbox_of(t))[QUESTION]
    assert (question["status"], question["note"], question["decided_by"]) == (
        "handled",
        replies.BY_ASSISTANT,
        None,
    )
    async with tenant_session(system(t), test_db.app_maker) as session:
        (request,) = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "whatsapp.reply")
            )
        )
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("sales_assistant.%"))
                .order_by(AuditEvent.seq)
            )
        )
    assert (request.requester_type, request.requester_ref, request.decision) == (
        "agent",
        "d9.sales_assistant@1",
        "allow",
    )
    assert (request.autonomy_level, request.department) == (4, "community")
    # The customer's number is in neither the request nor the audit log.
    assert ASHA not in json.dumps(request.payload) + json.dumps(request.target_ref)
    assert [e.action.removeprefix("sales_assistant.") for e in events] == [
        "turned_on",
        "requested",
        "answering",
        "replied",
    ]
    assert all(ASHA not in json.dumps(e.data) for e in events)

    # She asks to book: the assistant hands the chat to a person, and sends nothing.
    await writes(t, account, ref, BOOK)
    booking = await answer_of(t, BOOK)
    assert await run(t, test_db, booking["id"], provider) == "handed_off"
    row = await answer_of(t, BOOK)
    assert (row["status"], row["handoff_code"], row["answer"], row["reply_id"]) == (
        "handed_off",
        "assistant_asked",
        None,
        None,
    )
    assert row["reason"] == "The customer wants to book the Shimla weekend."
    comment = (await inbox_of(t))[BOOK]
    assert (comment["status"], comment["category"]) == ("escalated", "escalate")
    assert comment["escalated_because"] == f"d9.sales_assistant@1: {row['reason']}"
    assert len(twin().sent(ref)) == 1
    # It was given the chat so far: her question and the answer that was sent.
    assert provider.inputs[-1]["conversation"] == [
        {"role": "customer", "text": QUESTION},
        {"role": "brand", "text": ANSWER},
    ]
    # While a person is needed in the chat, the assistant stays out of it.
    await writes(t, account, ref, "Hello? Anyone there?")
    assert len(await answers(t)) == 2


@pytest.mark.integration
async def test_at_l3_a_person_approves_the_answer_before_it_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, ref = await opened(t)
    await level(t, test_db, 3)
    asked = await answer_of(t, QUESTION)
    assert await run(t, test_db, asked["id"], Assistant()) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    assert await send(t, test_db, s3_store, reply["id"]) == "awaiting_approval"
    assert twin().sent(ref) == []
    async with tenant_session(system(t), test_db.app_maker) as session:
        approval = await session.scalar(
            select(Approval).where(Approval.action_request_id.isnot(None))
        )
        assert approval is not None
    decided = await t.call(
        "approver", "POST", f"/approvals/{approval.id}/decision", {"decision": "approve"}
    )
    assert decided.status_code == 200, decided.text
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    assert [m.text for m in twin().sent(ref)] == [ANSWER]


@pytest.mark.integration
async def test_past_the_daily_cap_an_answer_is_not_routine_and_waits_for_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replies, "MAX_AGENT_REPLIES_PER_DAY", 1)
    account, ref = await opened(t)
    await level(t, test_db, 4)
    provider = Assistant()
    first = await answer_of(t, QUESTION)
    assert await run(t, test_db, first["id"], provider) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    await writes(t, account, ref, "And Shimla next weekend?")
    second = await answer_of(t, "And Shimla next weekend?")
    assert await run(t, test_db, second["id"], provider) == "replied"
    later = (await answer_of(t, "And Shimla next weekend?"))["reply_id"]
    assert await send(t, test_db, s3_store, later) == "awaiting_approval"
    assert len(twin().sent(ref)) == 1
    async with tenant_session(system(t), test_db.app_maker) as session:
        reasons = [
            [r["code"] for r in request.reasons]
            for request in await session.scalars(
                select(ActionRequest)
                .where(ActionRequest.action_type == "whatsapp.reply")
                .order_by(ActionRequest.created_at, ActionRequest.id)
            )
        ]
    assert reasons == [[], ["not_routine"]]


@pytest.mark.integration
async def test_an_invented_price_or_an_unsure_answer_goes_to_a_person(
    t: Team, test_db: DbHandles
) -> None:
    account, ref = await opened(t)
    await level(t, test_db, 5)
    provider = Assistant()
    # The first message's answer would be fine: skip it by letting a person handle it.
    await writes(t, account, ref, CHEAPER)
    cheaper = await answer_of(t, CHEAPER)
    assert await run(t, test_db, cheaper["id"], provider) == "handed_off"
    row = await answer_of(t, CHEAPER)
    # The invented price is not kept, even as a draft.
    assert (row["handoff_code"], row["answer"], row["reply_id"]) == ("invalid_answer", None, None)
    assert row["reason"] == "Its answer failed the checks (unsupported_figure)."
    assert (await inbox_of(t))[CHEAPER]["status"] == "escalated"
    # Asha's first question was overtaken by her newer message.
    first = await answer_of(t, QUESTION)
    assert await run(t, test_db, first["id"], provider) == "skipped"
    assert (await answer_of(t, QUESTION))["reason"] == sales_assistant.WROTE_AGAIN
    assert len(provider.inputs) == 1

    # An unsure answer on another number: kept for the person, never sent.
    other_ref = f"waba-{uuid4().hex[:8]}"
    other = await connect(t, "simulated_whatsapp", other_ref)
    twin().receive(other_ref, "919811100099", "Meera", MAYBE)
    assert (await read(t, other))["comments_new"] == 3
    unsure = await answer_of(t, MAYBE)
    assert await run(t, test_db, unsure["id"], provider) == "handed_off"
    row = await answer_of(t, MAYBE)
    assert (row["handoff_code"], row["answer"]) == ("not_confident", ANSWER)
    assert twin().sent(ref) == []
    assert twin().sent(other_ref) == []
    assert (await t.call("viewer", "GET", "/replies")).json() == []


@pytest.mark.integration
async def test_an_answer_nobody_needs_any_more_is_skipped(t: Team, test_db: DbHandles) -> None:
    _, ref = await opened(t)
    await level(t, test_db, 4)
    asked = await answer_of(t, QUESTION)
    provider = Assistant()

    async def a_person_gets_there_first() -> None:
        r = await t.call(
            "marketer",
            "POST",
            f"/comments/{asked['comment_id']}/decision",
            {"status": "dismissed", "note": "Answered by phone."},
        )
        assert r.status_code == 200, r.text

    status = await run(t, test_db, asked["id"], provider, before=a_person_gets_there_first)
    assert status == "skipped"
    row = await answer_of(t, QUESTION)
    assert (row["reason"], row["reply_id"]) == (sales_assistant.HANDLED_FIRST, None)
    assert twin().sent(ref) == []

    # Turned off while a message waits: it is skipped before the agent runs.
    other_ref = f"waba-{uuid4().hex[:8]}"
    other = await connect(t, "simulated_whatsapp", other_ref)
    assert (await read(t, other))["comments_new"] == 2
    waiting = [a for a in await answers(t) if a["status"] == "requested"]
    assert len(waiting) == 1
    await turn(t, False)
    assert await run(t, test_db, waiting[0]["id"], provider) == "skipped"
    assert len(provider.inputs) == 1
    (row,) = [a for a in await answers(t) if a["id"] == waiting[0]["id"]]
    assert row["reason"] == sales_assistant.TURNED_OFF


@pytest.mark.integration
async def test_a_pause_stops_the_assistants_reply(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, ref = await opened(t)
    await level(t, test_db, 4)
    asked = await answer_of(t, QUESTION)
    assert await run(t, test_db, asked["id"], Assistant()) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    paused = await t.client.post(
        f"/api/v1/orgs/{t.org}/governance/pauses",
        json={"scope_type": "brand", "brand_id": t.brand, "reason": "Checking the catalog"},
        headers=helpers.auth(t.subs["owner"], mfa=True),
    )
    assert paused.status_code in (200, 201), paused.text
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []
    # The message stays in the inbox for a person.
    assert (await inbox_of(t))[QUESTION]["status"] == "new"


# --- the workflow ----------------------------------------------------------------------------


@pytest.mark.temporal
async def test_the_relay_starts_the_assistant_and_its_reply_is_sent(
    temporal_client: Client,  # noqa: F811
    settings: Settings,  # noqa: F811
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    await product(t)
    await turn(t, True)
    await level(t, test_db, 4)
    await drain(relay_maker)
    ref = f"waba-{uuid4().hex[:8]}"
    account = await connect(t, "simulated_whatsapp", ref)
    assert (await read(t, account))["comments_new"] == 2
    asked = await answer_of(t, QUESTION)
    request = SalesAssistantRequest(org_id=UUID(t.org), answer_id=UUID(asked["id"]))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        tokens=TOKENS,
        agents=services(Assistant()),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    agents = build_worker(temporal_client, settings, "agents", deps)
    connectors = build_worker(temporal_client, settings, "connectors", deps)
    try:
        async with orchestration, agents, connectors:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                SalesAssistantWorkflow.run, request.workflow_id
            )
            report: SalesAssistantReport = await asyncio.wait_for(handle.result(), timeout=120)
            assert (report.status, report.reason) == ("replied", None)
            # The reply it asked for starts the Reply workflow, which sends it.
            reply_id = (await answer_of(t, QUESTION))["reply_id"]
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            sending = temporal_client.get_workflow_handle_for(
                ReplyWorkflow.run, ReplyRequest(org_id=UUID(t.org), reply_id=reply_id).workflow_id
            )
            sent: ReplyReport = await asyncio.wait_for(sending.result(), timeout=60)
            assert (sent.status, sent.attempts) == ("sent", 1)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert [(m.to, m.text) for m in twin().sent(ref)] == [(ASHA, ANSWER)]


# --- checked again right before it goes (t4-07 .. t4-10) ------------------------------------


async def waiting_for_approval(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> tuple[dict[str, Any], Approval]:
    """At L3: the assistant's answer to Asha waits for an approval."""
    asked = await answer_of(t, QUESTION)
    assert await run(t, test_db, asked["id"], Assistant()) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    assert await send(t, test_db, s3_store, reply["id"]) == "awaiting_approval"
    async with tenant_session(system(t), test_db.app_maker) as session:
        approval = await session.scalar(
            select(Approval).where(Approval.action_request_id.isnot(None))
        )
    assert approval is not None
    return reply, approval


async def approve(t: Team, approval: Approval) -> None:
    decided = await t.call(
        "approver", "POST", f"/approvals/{approval.id}/decision", {"decision": "approve"}
    )
    assert decided.status_code in (200, 409), decided.text


async def reply_of(t: Team, reply_id: str) -> dict[str, Any]:
    (row,) = [r for r in (await t.call("viewer", "GET", "/replies")).json() if r["id"] == reply_id]
    return dict(row)


@pytest.mark.integration
@pytest.mark.parametrize("level_now", [3, 4])
async def test_a_person_who_answers_first_cancels_the_assistants_answer(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, level_now: int
) -> None:
    _, ref = await opened(t)
    await level(t, test_db, level_now)
    asked = await answer_of(t, QUESTION)
    assert await run(t, test_db, asked["id"], Assistant()) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    if level_now == 3:
        assert await send(t, test_db, s3_store, reply["id"]) == "awaiting_approval"
    comment = (await inbox_of(t))[QUESTION]
    mine = await t.call(
        "marketer", "POST", f"/comments/{comment['id']}/replies", body("A person here: 8,999.")
    )
    assert mine.status_code == 201, mine.text
    # The person's reply cancels the assistant's at once: it never goes, approved or not.
    assert (await reply_of(t, reply["id"]))["status"] == "failed"
    assert await send(t, test_db, s3_store, mine.json()["id"]) == "sent"
    if level_now == 3:
        async with tenant_session(system(t), test_db.app_maker) as session:
            approval = await session.scalar(
                select(Approval).where(Approval.action_request_id.isnot(None))
            )
        assert approval is not None
        await approve(t, approval)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert [m.text for m in twin().sent(ref)] == ["A person here: 8,999."]
    row = await answer_of(t, QUESTION)
    assert (row["status"], row["reason"]) == ("skipped", sales_assistant.PERSON_FIRST)
    assert (await reply_of(t, reply["id"]))["reason"] == sales_assistant.PERSON_FIRST


@pytest.mark.integration
@pytest.mark.parametrize(
    "newer",
    [
        "Actually forget Shimla, what about Manali?",
        "Please stop messaging me",
        "Cancel",
        "I want to talk to a human",
    ],
)
async def test_a_newer_message_stops_the_waiting_answer_at_l4_and_after_approval(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, newer: str
) -> None:
    account, ref = await opened(t)
    await level(t, test_db, 4)
    asked = await answer_of(t, QUESTION)
    assert await run(t, test_db, asked["id"], Assistant()) == "replied"
    (reply,) = (await t.call("viewer", "GET", "/replies")).json()
    # What the Reply workflow does: read the account, then attempt.
    twin().receive(ref, ASHA, "Asha", newer)
    await read(t, account)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []
    assert (await reply_of(t, reply["id"]))["reason"] == sales_assistant.WROTE_AGAIN
    assert (await answer_of(t, QUESTION))["status"] == "skipped"
    if newer != "Actually forget Shimla, what about Manali?":
        # Stop, cancel and a request for a person go to a person, never to the assistant.
        escalated = (await inbox_of(t))[newer]
        assert escalated["status"] == "escalated"
        assert escalated["id"] not in {a["comment_id"] for a in await answers(t)}


@pytest.mark.integration
async def test_at_l3_an_approved_answer_the_customer_overtook_is_not_sent(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, ref = await opened(t)
    await level(t, test_db, 3)
    reply, approval = await waiting_for_approval(t, test_db, s3_store)
    await writes(t, account, ref, "Actually forget Shimla, what about Manali?")
    await approve(t, approval)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []


@pytest.mark.integration
async def test_turning_the_assistant_off_stops_an_answer_waiting_for_approval(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, ref = await opened(t)
    await level(t, test_db, 3)
    reply, approval = await waiting_for_approval(t, test_db, s3_store)
    await turn(t, False)
    assert (await reply_of(t, reply["id"]))["status"] == "failed"
    await approve(t, approval)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []
    row = await answer_of(t, QUESTION)
    assert (row["status"], row["reason"]) == ("skipped", sales_assistant.NOT_SENT_OFF)
    # The message waits in the inbox for a person.
    assert (await inbox_of(t))[QUESTION]["status"] == "new"


@pytest.mark.integration
@pytest.mark.parametrize("change", [{"price_minor": 1_299_900}, {"status": "archived"}])
async def test_a_product_changed_before_the_answer_went_hands_it_to_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, change: dict[str, Any]
) -> None:
    _, ref = await opened(t)
    await level(t, test_db, 3)
    reply, approval = await waiting_for_approval(t, test_db, s3_store)
    (shimla,) = (await t.call("owner", "GET", "/products")).json()
    changed = await t.call("owner", "PATCH", f"/products/{shimla['id']}", change)
    assert changed.status_code == 200, changed.text
    await approve(t, approval)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []
    row = await answer_of(t, QUESTION)
    assert (row["status"], row["handoff_code"], row["reason"]) == (
        "handed_off",
        "invalid_answer",
        sales_assistant.PRODUCT_CHANGED,
    )
    assert (await inbox_of(t))[QUESTION]["status"] == "escalated"


@pytest.mark.integration
async def test_a_lower_level_stops_a_waiting_answer_or_asks_again(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    account, ref = await opened(t)
    await level(t, test_db, 3)
    reply, approval = await waiting_for_approval(t, test_db, s3_store)
    # Drafts only: it is not sent, and it becomes a draft for a person to send.
    await level(t, test_db, 1)
    await approve(t, approval)
    assert await send(t, test_db, s3_store, reply["id"]) == "failed"
    assert twin().sent(ref) == []
    row = await answer_of(t, QUESTION)
    assert (row["status"], row["reason"]) == ("drafted", sales_assistant.LOWERED)

    # Queued at L4, then the level is L3: the request is asked again and waits for a person.
    await level(t, test_db, 4)
    await writes(t, account, ref, "And Shimla next weekend?")
    second = await answer_of(t, "And Shimla next weekend?")
    assert await run(t, test_db, second["id"], Assistant()) == "replied"
    later = (await answer_of(t, "And Shimla next weekend?"))["reply_id"]
    async with tenant_session(system(t), test_db.app_maker) as session:
        queued = await session.get(CommunityReply, UUID(later))
        comment = await session.get(CommunityComment, UUID(second["comment_id"]))
        connected = await session.get(IntegrationAccount, UUID(account["id"]))
        assert queued is not None
        assert comment is not None
        assert connected is not None
        # Decided at L4 (allowed), not carried out yet.
        decided = await replies._gateway_request(session, queued, comment, connected)
        assert isinstance(decided, ActionRequest)
        assert (decided.decision, decided.autonomy_level) == ("allow", 4)
    await level(t, test_db, 3)
    assert await send(t, test_db, s3_store, later) == "awaiting_approval"
    assert twin().sent(ref) == []
