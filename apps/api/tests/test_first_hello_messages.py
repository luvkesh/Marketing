"""First Hello on Instagram and Messenger private messages (part 4, step 5c): with a
platform's message switch on, the newest message of each chat is sorted at once, with the
customer's earlier waiting messages; code decides as for comments, reading the whole of what
they wrote. A reply asked of the gateway starts with the disclosure in the brand's assistant's
name, goes only inside 24 hours, and answers the earlier messages too. Turning the switch off
stops what has not gone."""

from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.community import first_hello, messages, replies
from mos.community.models import CommunityComment
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.orchestration import agent_tasks
from mos.tenancy.models import Brand
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import send
from tests.test_first_hello import HUMAN, Manager, answers, level, open_triage, reply_of, sort
from tests.test_meta_messages import read_messages, system
from tests.test_publications import connect

pytestmark = pytest.mark.integration


def managers(active: int) -> list[AgentDefinition]:
    folder = registry.DEFINITIONS_DIR / "community"
    found = []
    for n in range(1, 6):
        raw = yaml.safe_load((folder / f"d9.community_manager.v{n}.yaml").read_text())
        found.append(
            AgentDefinition.model_validate(
                {**raw, "status": "active" if n == active else "retired"}
            )
        )
    return found


@pytest.fixture
def manager_v5(monkeypatch: pytest.MonkeyPatch) -> None:
    real = [d for d in registry.registry().versions() if d.id != first_hello.AGENT]
    agents = registry.Registry(real + managers(5))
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


async def switch(t: Team, platform: str, kind: str, on: bool) -> httpx.Response:
    return await t.call("owner", "PUT", f"/first-hello/switches/{platform}/{kind}", {"enabled": on})


async def one_chat(
    t: Team, test_db: DbHandles, store: S3ObjectStore, ref: str, *texts: str
) -> list[CommunityComment]:
    """A practice Instagram account's chat, its messages set to ``texts`` written in the
    last minutes (oldest first), every other chat moved two days back."""
    account = await connect(t, "simulated_instagram", ref)
    dms = await read_messages(t, test_db, store, account["id"], days=20)
    # The newest chat with a message for each text. The practice chats differ for every new
    # organization, and about one time in fifty the newest of all holds a single message.
    sizes = Counter(c.post_ref for c in dms)
    big_enough = [c for c in dms if sizes[c.post_ref] >= len(texts)]
    assert big_enough, "the practice account had no chat with enough messages in 20 days"
    chat = max(big_enough, key=lambda c: c.commented_at).post_ref
    mine = sorted((c for c in dms if c.post_ref == chat), key=lambda c: c.commented_at)
    now = datetime.now(UTC)
    async with tenant_session(system(t), test_db.app_maker) as s:
        # The account was connected before these messages came in.
        await s.execute(
            update(CommunityComment)
            .where(
                CommunityComment.integration_account_id == mine[0].integration_account_id,
                CommunityComment.post_ref != chat,
            )
            .values(commented_at=now - timedelta(days=2))
        )
        kept = mine[-len(texts) :]
        for n, (row, text) in enumerate(zip(kept, texts, strict=True)):
            await s.execute(
                update(CommunityComment)
                .where(CommunityComment.id == row.id)
                .values(
                    text=text,
                    status="new",
                    category=None,
                    decided_at=None,
                    decided_by=None,
                    categorized_by=None,
                    triage_id=None,
                    suggested_reply=None,
                    suggestion_note=None,
                    suggestion_confidence=None,
                    escalated_because=None,
                    note=None,
                    commented_at=now - timedelta(minutes=len(texts) - n),
                )
            )
        for row in mine[: -len(texts)]:
            await s.execute(
                update(CommunityComment)
                .where(CommunityComment.id == row.id)
                .values(status="handled", decided_at=now, commented_at=now - timedelta(hours=1))
            )
        await s.execute(
            update(IntegrationAccount)
            .where(IntegrationAccount.id == mine[0].integration_account_id)
            .values(connected_at=now - timedelta(days=30))
        )
    return kept


async def start(t: Team, test_db: DbHandles) -> None:
    async with tenant_session(system(t), test_db.app_maker) as s:
        await first_hello.consider(s, system(t), UUID(t.brand))


@pytest.mark.usefixtures("manager_v5")
async def test_a_question_in_a_chat_is_answered_with_the_disclosure_and_answers_all(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    assert (
        await t.call("owner", "PUT", "/first-hello-assistant-name", {"name": "Tara"})
    ).status_code == 200
    earlier, newest = await one_chat(
        t, test_db, s3_store, "ig-fh-dm-1", "Hello!", "Do you run trips to Spiti?"
    )
    r = await switch(t, "instagram", "messages", True)
    assert r.status_code == 200, r.text
    row = await open_triage(t, test_db)
    assert row is not None
    # Only the newest message of the chat is sorted; the earlier one is read with it.
    assert row.comment_ids == [newest.id]
    provider = Manager()
    assert await sort(t, test_db, row, provider) == "answered"
    (given,) = provider.inputs[0]["comments"]
    assert (given["channel"], given["earlier"]) == ("instagram_dm", "Hello!")
    found = await answers(t)
    answered = found["Do you run trips to Spiti?"]
    assert answered["status"] == "replied"
    reply = await reply_of(t, answered["reply_id"])
    async with tenant_session(system(t), test_db.app_maker) as s:
        found_brand = await s.get(Brand, UUID(t.brand))
        assert found_brand is not None
        brand = found_brand.name
    assert (
        reply["text"]
        == f"Hi, Tara here, {brand}'s automated assistant. Yes! We run them every month."
    )
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as s:
        (asked,) = list(
            await s.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "community.message_reply")
            )
        )
        assert (asked.requester_type, asked.autonomy_level, asked.channel) == (
            "agent",
            4,
            "instagram",
        )
        before = await s.get(CommunityComment, earlier.id)
        assert before is not None
        assert before.status == "handled"
        # The next answer in the same chat, within the day, does not say it again.
        fresh = await s.get(CommunityComment, newest.id)
        assert fresh is not None
        assert not await messages.needs_disclosure(s, fresh)


@pytest.mark.usefixtures("manager_v5")
async def test_asking_for_a_person_earlier_in_the_chat_goes_to_a_person(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await one_chat(t, test_db, s3_store, "ig-fh-dm-2", HUMAN, "And what time is check-in?")
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    answered = (await answers(t))["And what time is check-in?"]
    assert (answered["status"], answered["handoff_code"]) == ("handed_off", "escalated")
    assert answered["reply_id"] is None


@pytest.mark.usefixtures("manager_v5")
async def test_off_switches_and_old_messages_are_never_answered_alone(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    (newest,) = await one_chat(t, test_db, s3_store, "ig-fh-dm-3", "Thank you, loved it!")
    # Facebook's messages on, Instagram's off: nothing is sorted.
    assert (await switch(t, "facebook", "messages", True)).status_code == 200
    assert await open_triage(t, test_db) is None
    # Instagram's on, but the message is older than Meta's 24 hours: nothing either.
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            update(CommunityComment)
            .where(CommunityComment.id == newest.id)
            .values(commented_at=datetime.now(UTC) - timedelta(hours=25))
        )
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    assert await open_triage(t, test_db) is None
    # Inside the window it is sorted; at L3 the reply waits, and turning it off stops it.
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            update(CommunityComment)
            .where(CommunityComment.id == newest.id)
            .values(commented_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    await start(t, test_db)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    answered = (await answers(t))["Thank you, loved it!"]
    assert await send(t, test_db, s3_store, answered["reply_id"]) == "awaiting_approval"
    assert (await switch(t, "instagram", "messages", False)).status_code == 200
    reply = await reply_of(t, answered["reply_id"])
    assert (reply["status"], reply["reason"]) == ("failed", first_hello.TURNED_OFF)
