"""First Hello's four switches (part 4, step 5b): Instagram and Facebook, comments and
private messages. The brand's switch for all comments is kept; a platform's own comment
switch wins over it; private messages are off until a person turns them on, and cannot be
before the community manager passed its evaluation for them. Turning one off stops its
replies that have not gone, and only those. The brand names its assistant."""

from collections.abc import AsyncIterator

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.community import first_hello
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import commented, send
from tests.test_first_hello import (
    PRAISE,
    QUESTION,
    Manager,
    active_manager,  # noqa: F401 - a fixture
    answers,
    level,
    open_triage,
    reply_of,
    sort,
    system,
    turn,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("active_manager")]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def switches(state: dict[str, object]) -> dict[tuple[str, str], tuple[bool, bool]]:
    found = state["switches"]
    assert isinstance(found, list)
    return {(w["platform"], w["kind"]): (w["enabled"], w["own"]) for w in found}


async def switch(t: Team, platform: str, kind: str, on: bool, who: str = "owner") -> httpx.Response:
    return await t.call(who, "PUT", f"/first-hello/switches/{platform}/{kind}", {"enabled": on})


async def test_the_comment_setting_is_kept_and_messages_start_off(t: Team) -> None:
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    assert switches(state) == {
        ("instagram", "comments"): (False, False),
        ("instagram", "messages"): (False, False),
        ("facebook", "comments"): (False, False),
        ("facebook", "messages"): (False, False),
    }
    assert (await turn(t, True)).status_code == 200
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    # Both platforms' comments follow the switch for all comments; messages stay off.
    assert switches(state) == {
        ("instagram", "comments"): (True, False),
        ("instagram", "messages"): (False, False),
        ("facebook", "comments"): (True, False),
        ("facebook", "messages"): (False, False),
    }
    assert state["assistant_name"] is None


async def test_turning_instagram_comments_off_stops_only_their_waiting_replies(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    assert (await turn(t, True)).status_code == 200
    await commented(t, test_db, s3_store, "ig-switch-1", PRAISE)
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager()) == "answered"
    thanks = (await answers(t))[PRAISE]
    assert await send(t, test_db, s3_store, thanks["reply_id"]) == "awaiting_approval"

    r = await switch(t, "instagram", "comments", False)
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["enabled"] is True
    assert switches(state)[("instagram", "comments")] == (False, True)
    assert switches(state)[("facebook", "comments")] == (True, False)
    reply = await reply_of(t, thanks["reply_id"])
    assert (reply["status"], reply["reason"]) == ("failed", first_hello.TURNED_OFF)
    # New Instagram comments now wait for a person.
    await commented(t, test_db, s3_store, "ig-switch-2", QUESTION)
    assert await open_triage(t, test_db) is None
    async with tenant_session(system(t), test_db.app_maker) as session:
        audited = list(
            await session.scalars(
                select(AuditEvent).where(AuditEvent.action == "first_hello.turned_off")
            )
        )
    assert [e.data["platform"] for e in audited] == ["instagram"]


async def test_one_platforms_comments_can_be_on_alone(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    assert (await switch(t, "instagram", "comments", True)).status_code == 200
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    assert state["enabled"] is False
    assert switches(state)[("instagram", "comments")] == (True, True)
    assert switches(state)[("facebook", "comments")] == (False, False)
    await commented(t, test_db, s3_store, "ig-switch-3", PRAISE)
    assert await open_triage(t, test_db) is not None


async def test_messages_wait_for_the_managers_evaluation_and_people_with_the_right(
    t: Team,
) -> None:
    r = await switch(t, "instagram", "messages", True)
    assert (r.status_code, r.json()["code"]) == (409, "assistant_not_ready")
    for who in ("viewer", "approver"):
        assert (await switch(t, "facebook", "comments", True, who)).status_code == 403
    assert (await switch(t, "tiktok", "comments", True)).status_code == 422
    assert (await switch(t, "instagram", "reviews", True)).status_code == 422


async def test_the_brand_names_its_assistant(t: Team, test_db: DbHandles) -> None:
    path = "/first-hello-assistant-name"
    named = await t.call("owner", "PUT", path, {"name": "  Tara  "})
    assert named.json() == {"assistant_name": "Tara"}
    state = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    assert state["assistant_name"] == "Tara"
    assert (await t.call("owner", "PUT", path, {"name": "x" * 41})).status_code == 422
    assert (await t.call("owner", "PUT", path, {"name": "Bot 2"})).status_code == 422
    assert (await t.call("viewer", "PUT", path, {"name": "Asha"})).status_code == 403
    assert (await t.call("owner", "PUT", path, {"name": ""})).json() == {"assistant_name": None}
    async with tenant_session(system(t), test_db.app_maker) as session:
        named_events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "first_hello.assistant_named")
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.data["assistant_name"] for e in named_events] == ["Tara", None]
