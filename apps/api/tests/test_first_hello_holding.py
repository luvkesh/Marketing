"""First Hello's holding message and a person taking a chat over (part 4, step 5d). A
private message a person must answer gets one holding message, the agent's own words for
that customer, checked in code and sent only at a level where First Hello sends alone, within
20 seconds of the message reaching us (Meta's 30 at the latest), once per wait; the message
still waits for the person. A person who replies to a chat, or takes it over, keeps First
Hello out of it, and its replies there that have not gone never go, until it is handed back."""

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import update

from mos.community import first_hello, messages
from mos.community.models import CommunityComment, CommunityTriage
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.model_gateway.types import Completion, ModelRequest, Route
from tests.conftest import DbHandles
from tests.test_calendar import Team
from tests.test_community_replies import body, send
from tests.test_first_hello import HUMAN, QUESTION, Manager, answers, level, open_triage, reply_of
from tests.test_first_hello import sort as run_sort
from tests.test_first_hello_messages import client, manager_v5, one_chat, start, switch, t
from tests.test_meta_messages import system
from tests.test_model_gateway import done

pytestmark = pytest.mark.integration
__all__ = ["client", "manager_v5", "t"]

HOLD = "Thanks for telling us about this. A teammate is looking at it and will reply here."


class Holder(Manager):
    """The scripted community manager, writing ``holding`` for every message."""

    def __init__(self, holding: str = HOLD) -> None:
        super().__init__()
        self.holding = holding

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        answered = await super().complete(route, request)
        out = json.loads(answered.text)
        for item in out["comments"]:
            item["holding"] = self.holding
        return done(json.dumps(out))


async def fresh(test_db: DbHandles, t: Team, comment_id: UUID, ago: timedelta) -> None:
    """The message reached us ``ago``."""
    async with tenant_session(system(t), test_db.app_maker) as s:
        await s.execute(
            update(CommunityComment)
            .where(CommunityComment.id == comment_id)
            .values(created_at=datetime.now(UTC) - ago)
        )


async def sort(
    t: Team, test_db: DbHandles, row: CommunityTriage, provider: Manager, ago: timedelta
) -> str:
    for comment_id in row.comment_ids:
        await fresh(test_db, t, comment_id, ago)
    return await run_sort(t, test_db, row, provider)


@pytest.mark.usefixtures("manager_v5")
async def test_a_person_s_chat_gets_one_holding_message_and_still_waits(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    (newest,) = await one_chat(t, test_db, s3_store, "ig-fh-hold-1", HUMAN)
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Holder(), timedelta(seconds=2)) == "answered"
    answered = (await answers(t))[HUMAN]
    assert (answered["status"], answered["handoff_code"]) == ("handed_off", "escalated")
    assert answered["reason"].endswith(first_hello.HELD)
    held = await reply_of(t, answered["reply_id"])
    assert held["text"].endswith(HOLD)
    assert "automated assistant" in held["text"]
    assert await send(t, test_db, s3_store, held["id"]) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as s:
        comment = await s.get(CommunityComment, newest.id)
        assert comment is not None
        # It still waits for the person, and this wait has had its one holding message.
        assert comment.status == "escalated"
        assert await messages.held_this_wait(s, comment)
    chat = (await t.call("viewer", "GET", f"/inbox/chats/{newest.id}")).json()
    (line,) = [x for x in chat["lines"] if x["side"] == "brand"]
    assert (line["sent_by"], line["holding"]) == ("first_hello", True)


@pytest.mark.usefixtures("manager_v5")
@pytest.mark.parametrize(
    ("n", "ago", "holding"),
    [
        (3, timedelta(seconds=2), HOLD),  # a level where First Hello does not send alone
        (4, timedelta(seconds=40), HOLD),  # too long after the message reached us
        (4, timedelta(seconds=2), "A teammate will reply in 10 minutes."),  # a figure
        (4, timedelta(seconds=2), "We will refund you today, a teammate will reply."),
    ],
)
async def test_no_holding_message_unless_every_check_passes(
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    n: int,
    ago: timedelta,
    holding: str,
) -> None:
    await level(t, test_db, n)
    await one_chat(t, test_db, s3_store, f"ig-fh-hold-{n}-{ago.seconds}", HUMAN)
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Holder(holding), ago) == "answered"
    answered = (await answers(t))[HUMAN]
    assert (answered["status"], answered["reply_id"]) == ("handed_off", None)


@pytest.mark.usefixtures("manager_v5")
async def test_a_holding_message_past_thirty_seconds_never_goes(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    (newest,) = await one_chat(t, test_db, s3_store, "ig-fh-hold-late", HUMAN)
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Holder(), timedelta(seconds=2)) == "answered"
    answered = (await answers(t))[HUMAN]
    await fresh(test_db, t, newest.id, timedelta(seconds=31))
    assert await send(t, test_db, s3_store, answered["reply_id"]) == "failed"
    held = await reply_of(t, answered["reply_id"])
    assert held["reason"] == first_hello.HOLD_LATE


@pytest.mark.usefixtures("manager_v5")
async def test_taking_a_chat_over_keeps_first_hello_out_until_handed_back(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    (newest,) = await one_chat(t, test_db, s3_store, "ig-fh-take-1", QUESTION)
    taken = await t.call(
        "owner", "PUT", f"/inbox/chats/{newest.id}/take-over", {"taken_over": True}
    )
    assert taken.status_code == 200, taken.text
    assert taken.json()["taken_over_by"] is not None
    # Viewers cannot take a chat over.
    assert (
        await t.call("viewer", "PUT", f"/inbox/chats/{newest.id}/take-over", {"taken_over": False})
    ).status_code == 403
    assert (await switch(t, "instagram", "messages", True)).status_code == 200
    assert await open_triage(t, test_db) is None
    back = await t.call(
        "owner", "PUT", f"/inbox/chats/{newest.id}/take-over", {"taken_over": False}
    )
    assert back.json()["taken_over_by"] is None
    await start(t, test_db)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await run_sort(t, test_db, row, Manager()) == "answered"
    answered = (await answers(t))[QUESTION]
    assert await send(t, test_db, s3_store, answered["reply_id"]) == "awaiting_approval"
    # Taking it over now stops the reply that waits for an approval.
    await t.call("owner", "PUT", f"/inbox/chats/{newest.id}/take-over", {"taken_over": True})
    reply = await reply_of(t, answered["reply_id"])
    assert (reply["status"], reply["reason"]) == ("failed", first_hello.TAKEN_OVER)


@pytest.mark.usefixtures("manager_v5")
async def test_a_person_replying_takes_the_chat_over(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    (newest,) = await one_chat(t, test_db, s3_store, "ig-fh-take-2", QUESTION)
    r = await t.call("owner", "POST", f"/comments/{newest.id}/replies", body("Yes, every month."))
    assert r.status_code == 201, r.text
    chat = (await t.call("viewer", "GET", f"/inbox/chats/{newest.id}")).json()
    assert chat["taken_over_by"] is not None
