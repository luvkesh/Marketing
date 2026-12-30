"""First Hello part 4, PR 6: a customer who asks about the brand's products in an Instagram or
Messenger private message is answered by the sales assistant from the catalog, with
WhatsApp's checks, when First Hello answers that platform's private messages. Code decides
which messages go to it (a price or availability word, a figure, a product's name); the
community manager answers the rest. The answer starts with the chat's automation notice and
is asked of the Action Gateway as a private-message reply on the account's channel."""

import dataclasses
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.catalog.models import Product
from mos.community import first_hello, replies, sales_assistant
from mos.community.assistant_models import SalesAssistantAnswer
from mos.community.models import CommunityComment, CommunityReply
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.orchestration import agent_tasks
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import send
from tests.test_first_hello import level, open_triage, reply_of
from tests.test_first_hello_messages import managers, one_chat, switch
from tests.test_meta_messages import system
from tests.test_sales_assistant import product
from tests.test_sales_assistant_flow import ANSWER, Assistant, run

pytestmark = pytest.mark.integration


def assistant_v3() -> AgentDefinition:
    source = registry.DEFINITIONS_DIR / "community" / "d9.sales_assistant.v3.yaml"
    raw = yaml.safe_load(source.read_text())
    return AgentDefinition.model_validate({**raw, "status": "active"})


@pytest.fixture(autouse=True)
def agents(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the manager's v5 and the sales assistant's v3 active."""
    real = [
        d
        for d in registry.registry().versions()
        if d.id not in (first_hello.AGENT, sales_assistant.AGENT)
    ]
    found = registry.Registry([*real, *managers(5), assistant_v3()])
    for module in (first_hello, replies, sales_assistant):
        monkeypatch.setattr(module, "agent_registry", lambda: found)
    monkeypatch.setattr(agent_tasks, "registry", lambda: found)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def test_code_decides_which_private_messages_are_about_products() -> None:
    catalog = [
        Product(sku="SHIMLA-2N", name="Shimla weekend, 2 nights", currency="INR"),
        Product(sku="GOA-4N", name="Goa beach holiday", currency="INR"),
    ]
    for text in (
        "whats the price for shimla?",
        "how much is it",
        "Is Goa available in May?",
        "₹ kitna hai",
        "शिमला का कीमत?",
    ):
        assert sales_assistant.asks_about_products(text, catalog), text
    for text in (
        "Hello!",
        "Thanks so much",
        "Do you run trips to Spiti?",
        "I want to talk to someone",
    ):
        assert not sales_assistant.asks_about_products(text, catalog), text


async def test_a_product_question_in_a_private_message_is_answered_from_the_catalog(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await product(t)
    _, asked = await one_chat(
        t, test_db, s3_store, "ig-fh-sales-1", "Hi!", "Do you have fares to Shimla this weekend?"
    )
    (thanks,) = await one_chat(t, test_db, s3_store, "ig-fh-sales-2", "Thank you so much!")
    r = await switch(t, "instagram", "messages", True)
    assert r.status_code == 200, r.text

    # The product question went to the sales assistant; the thank-you to the manager.
    async with tenant_session(system(t), test_db.app_maker) as s:
        (row,) = list(await s.scalars(select(SalesAssistantAnswer)))
        assert (row.comment_id, row.status) == (asked.id, "requested")
    triage = await open_triage(t, test_db)
    assert triage is not None
    assert asked.id not in triage.comment_ids
    assert thanks.id in triage.comment_ids

    provider = Assistant()
    assert await run(t, test_db, str(row.id), provider) == "replied"
    (given,) = provider.inputs
    assert given["channel"] == "instagram_dm"
    assert [p["ref"] for p in given["products"]] == ["SHIMLA-2N"]
    # Instagram counts bytes: the room left is kept short, after the automation notice.
    assert 100 <= given["reply_limit"] < 1000 // 3
    async with tenant_session(system(t), test_db.app_maker) as s:
        done = await s.get(SalesAssistantAnswer, row.id)
        assert done is not None
        assert done.reply_id is not None
        reply_id = done.reply_id
    reply = await reply_of(t, str(reply_id))
    assert reply["text"].endswith(ANSWER)
    assert "automated assistant" in reply["text"]
    assert await send(t, test_db, s3_store, str(reply_id)) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as s:
        (action,) = list(
            await s.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "community.message_reply")
            )
        )
        assert (action.requester_type, action.channel, action.autonomy_level) == (
            "agent",
            "instagram",
            4,
        )


async def test_off_or_taken_over_the_assistant_does_not_answer(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await product(t)
    (asked,) = await one_chat(t, test_db, s3_store, "ig-fh-sales-3", "How much is Shimla?")
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    async with tenant_session(system(t), test_db.app_maker) as s:
        (row,) = list(await s.scalars(select(SalesAssistantAnswer)))
    # A person takes the chat over before the assistant answers: nothing goes.
    took: Any = await t.call(
        "owner", "PUT", f"/inbox/chats/{asked.id}/take-over", {"taken_over": True}
    )
    assert took.status_code == 200, took.text
    assert await run(t, test_db, str(row.id), Assistant()) == "skipped"
    async with tenant_session(system(t), test_db.app_maker) as s:
        found = await s.get(SalesAssistantAnswer, row.id)
        assert found is not None
        assert (found.reason, found.reply_id) == (sales_assistant.TAKEN_OVER, None)
    # Off: no private message is given to it.
    assert (await switch(t, "instagram", "messages", False)).status_code == 200
    await one_chat(t, test_db, s3_store, "ig-fh-sales-4", "Price of the Shimla weekend?")
    async with tenant_session(system(t), test_db.app_maker) as s:
        assert len(list(await s.scalars(select(SalesAssistantAnswer)))) == 1
    assert UUID(str(row.id))


HOLDING = "Thanks for wanting to book the Shimla weekend! A teammate will reply here soon."


class Holding(Assistant):
    """Hands a booking to a person with ``holding`` written for this customer."""

    def __init__(self, holding: str = HOLDING) -> None:
        super().__init__()
        self.holding = holding

    async def complete(self, route: Any, request: Any) -> Any:
        done = await super().complete(route, request)
        out = json.loads(done.text)
        if out["handoff"]:
            out["holding"] = self.holding
        return dataclasses.replace(done, text=json.dumps(out))


async def _handed(t: Team, test_db: DbHandles, s3_store: S3ObjectStore, ref: str) -> UUID:
    """A product question that the assistant will hand to a person, given to it as First
    Hello's switch for Instagram private messages goes on."""
    (asked,) = await one_chat(t, test_db, s3_store, ref, "How much to book the Shimla trip?")
    assert (await switch(t, "instagram", "messages", False)).status_code == 200
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.scalar(
            select(SalesAssistantAnswer).where(SalesAssistantAnswer.comment_id == asked.id)
        )
        assert row is not None
    return row.id


async def test_a_hand_off_in_a_private_message_sends_the_assistants_holding_message(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await product(t)
    answer_id = await _handed(t, test_db, s3_store, "ig-fh-hold-1")
    assert await run(t, test_db, str(answer_id), Holding()) == "handed_off"
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(SalesAssistantAnswer, answer_id)
        assert row is not None
        assert row.reply_id is not None
        assert row.reason is not None
        assert row.reason.endswith(sales_assistant.HELD)
        reply_id = row.reply_id
    reply = await reply_of(t, str(reply_id))
    async with tenant_session(system(t), test_db.app_maker) as s:
        kept = await s.get(CommunityReply, reply_id)
        assert kept is not None
        assert kept.holding
    assert "automated assistant" in reply["text"]
    assert reply["text"].endswith(HOLDING)
    assert await send(t, test_db, s3_store, str(reply_id)) == "sent"
    # The message still waits for a person.
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(SalesAssistantAnswer, answer_id)
        assert row is not None
        comment = await s.get(CommunityComment, row.comment_id)
        assert comment is not None
        assert (row.status, comment.status) == ("handed_off", "escalated")


async def test_no_holding_message_below_level_4_or_when_it_is_not_fit_to_send(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    await product(t)
    first = await _handed(t, test_db, s3_store, "ig-fh-hold-2")
    assert await run(t, test_db, str(first), Holding()) == "handed_off"
    await level(t, test_db, 4)
    # A figure, a link or a promise: code does not send it, and the person answers.
    second = await _handed(t, test_db, s3_store, "ig-fh-hold-3")
    promise = "We will book Shimla for you at ₹8,999, a teammate will confirm."
    assert await run(t, test_db, str(second), Holding(promise)) == "handed_off"
    async with tenant_session(system(t), test_db.app_maker) as s:
        for answer_id in (first, second):
            row = await s.get(SalesAssistantAnswer, answer_id)
            assert row is not None
            assert row.reply_id is None
        assert not list(await s.scalars(select(CommunityReply)))


async def test_a_holding_message_does_not_go_once_a_person_takes_the_chat_over(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await product(t)
    answer_id = await _handed(t, test_db, s3_store, "ig-fh-hold-4")
    assert await run(t, test_db, str(answer_id), Holding()) == "handed_off"
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(SalesAssistantAnswer, answer_id)
        assert row is not None
        assert row.reply_id is not None
        reply_id, comment_id = row.reply_id, row.comment_id
    took: Any = await t.call(
        "owner", "PUT", f"/inbox/chats/{comment_id}/take-over", {"taken_over": True}
    )
    assert took.status_code == 200, took.text
    assert await send(t, test_db, s3_store, str(reply_id)) == "failed"
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(SalesAssistantAnswer, answer_id)
        assert row is not None
        assert row.status == "handed_off"
