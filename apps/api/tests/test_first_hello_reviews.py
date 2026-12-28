"""First Hello on reviews: with it on, the 4 and 5 star reviews waiting for a reply (no
complaint, nothing urgent) go to the community manager as soon as a sync keeps them; 1 to 3
stars, complaints and urgent ones never do. Code decides what becomes of each answer, as for
comments: a thank-you with nothing to check is asked of the Action Gateway as a
``community.review_reply`` in the agent's name (a suggestion at L1, an approval at L2/L3,
sent alone at L4), anything with a number goes to a person, and a person's own reply or
turning it off stops a reply that has not gone."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select, update

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.community import first_hello
from mos.community import replies as comment_replies
from mos.community.models import CommunityTriage
from mos.connectors.sdk import ReviewRead
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from mos.integrations.models import IntegrationAccount
from mos.orchestration import agent_tasks
from mos.reputation import first_hello as review_hello
from mos.reputation import replies
from mos.reputation import service as reputation
from mos.reputation.models import Review
from tests import helpers
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, team
from tests.test_first_hello import Manager, sort
from tests.test_reviews import send, synced
from tests.test_trend_flow import owner_ctx

HAPPY = "Booked our Kashmir trip with them. Every hotel was lovely!"
ASKS = "Great trip. Do you also run trips to Spiti?"
GRUMPY = "Nice guide but the bus was late"  # 2 stars: never given to the agent
URGENT = "Lovely stay, but I want a refund for the extra night"  # urgent: a person answers
THANKS = "Thank you for travelling with us, we are so glad you loved it!"


def answer_for(text: str) -> tuple[str, str, str | None]:
    """Thanks the happy review; answers the question with a figure nobody checked."""
    if HAPPY in text:
        return "praise", "high", THANKS
    if ASKS in text:
        return "question", "high", "Yes, we run 6 trips a year there."
    return "spam", "high", None


def managers() -> list[AgentDefinition]:
    """The three versions as the repository has them, only version 3 active."""
    folder = registry.DEFINITIONS_DIR / "community"
    found = []
    for n in (1, 2, 3):
        raw = yaml.safe_load((folder / f"d9.community_manager.v{n}.yaml").read_text())
        found.append(
            AgentDefinition.model_validate({**raw, "status": "active" if n == 3 else "retired"})
        )
    return found


@pytest.fixture
def reviews_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    real = [d for d in registry.registry().versions() if d.id != first_hello.AGENT]
    agents = registry.Registry(real + managers())
    monkeypatch.setattr(first_hello, "agent_registry", lambda: agents)
    monkeypatch.setattr(comment_replies, "agent_registry", lambda: agents)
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


async def turn(t: Team, on: bool) -> Any:
    return await t.call("owner", "PUT", "/first-hello/reviews", {"enabled": on})


async def reviewed(t: Team, test_db: DbHandles, *reviews: tuple[int, str]) -> str:
    """A connected Google listing whose own practice reviews are set aside, First Hello on for
    reviews, then a sync that keeps ``reviews`` (stars, words)."""
    account, out = await synced(t, "simulated_google_business", f"loc-{len(reviews)}")
    ctx = system(t)
    now = datetime.now(UTC)
    async with tenant_session(ctx, test_db.app_maker) as session:
        await session.execute(update(Review).values(status="dismissed"))
    assert (await turn(t, True)).status_code == 200
    async with tenant_session(ctx, test_db.app_maker) as session:
        row = await session.get(IntegrationAccount, UUID(account))
        assert row is not None
        reads = [
            ReviewRead(
                f"fh-{i}", stars, text, "Asha", now - timedelta(minutes=5 + i), None, None, "en"
            )
            for i, (stars, text) in enumerate(reviews)
        ]
        await reputation.ingest(session, ctx, row, UUID(out["sync_run_id"]), reads)
    return account


async def open_triage(t: Team, test_db: DbHandles) -> CommunityTriage | None:
    async with tenant_session(system(t), test_db.app_maker) as session:
        return await session.scalar(
            select(CommunityTriage).where(
                CommunityTriage.status == "requested", CommunityTriage.kind == "reviews"
            )
        )


async def answers(t: Team) -> dict[str, dict[str, Any]]:
    rows = (await t.call("viewer", "GET", "/first-hello-answers?kind=reviews")).json()
    return {r["text"].split(") ", 1)[1]: r for r in rows}


async def reply_of(t: Team, reply_id: str) -> dict[str, Any]:
    return dict((await t.call("viewer", "GET", f"/review-replies/{reply_id}")).json())


async def sorted_now(t: Team, test_db: DbHandles) -> None:
    row = await open_triage(t, test_db)
    assert row is not None
    assert await sort(t, test_db, row, Manager(answer_for)) == "answered"


@pytest.mark.integration
@pytest.mark.usefixtures("reviews_manager")
async def test_only_happy_reviews_go_to_the_agent_and_at_l1_replies_stay_suggestions(
    t: Team, test_db: DbHandles
) -> None:
    owner = await owner_ctx(t)
    await reviewed(t, test_db, (5, HAPPY), (4, ASKS), (2, GRUMPY), (5, URGENT))
    row = await open_triage(t, test_db)
    assert row is not None
    assert (row.auto, row.requested_by, len(row.comment_ids)) == (True, owner.user_id, 2)
    # Reviews do not hold up the comments' button.
    r = await t.call("marketer", "POST", "/comment-triages")
    assert r.json()["code"] == "nothing_to_sort"
    await sorted_now(t, test_db)
    found = await answers(t)
    assert {k: (v["status"], v["handoff_code"]) for k, v in found.items()} == {
        HAPPY: ("suggested", None),
        ASKS: ("handed_off", "needs_check"),
    }
    assert found[HAPPY]["answer"] == THANKS
    assert found[HAPPY]["text"] == f"(Review, 5 of 5 stars) {HAPPY}"
    assert (await t.call("viewer", "GET", "/review-replies")).json() == []
    state = (await t.call("viewer", "GET", "/first-hello/reviews")).json()
    assert state["today"]["suggested"] == 1
    assert state["today"]["handed_off"] == 1
    assert state["today"]["median_reply_seconds"]["status"] == "unavailable"
    assert [(c["channel"], c["level"]) for c in state["channels"]] == [("google_business", 1)]
    # The comments' First Hello counts only comments.
    comments = (await t.call("viewer", "GET", "/first-hello/comments")).json()
    assert comments["today"]["suggested"] == 0


@pytest.mark.integration
@pytest.mark.usefixtures("reviews_manager")
async def test_at_l4_a_thank_you_goes_out_alone_in_the_agents_name(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 4)
    await reviewed(t, test_db, (5, HAPPY))
    await sorted_now(t, test_db)
    thanks = (await answers(t))[HAPPY]
    assert thanks["status"] == "replied"
    reply = await reply_of(t, thanks["review_reply_id"])
    assert (reply["status"], reply["text"], reply["requested_by_agent"]) == (
        "queued",
        THANKS,
        "d9.community_manager@3",
    )
    assert await send(t, test_db, s3_store, reply["id"]) == "sent"
    async with tenant_session(system(t), test_db.app_maker) as session:
        (request,) = list(
            await session.scalars(
                select(ActionRequest).where(ActionRequest.action_type == "community.review_reply")
            )
        )
    assert (request.requester_type, request.requester_ref, request.decision) == (
        "agent",
        "d9.community_manager@3",
        "allow",
    )
    assert request.autonomy_level == 4
    review = (await t.call("viewer", "GET", f"/reviews/{reply['review_id']}")).json()
    assert (review["status"], review["reply_text"]) == ("replied", THANKS)
    after = (await answers(t))[HAPPY]
    assert isinstance(after["replied_in_seconds"], int)
    assert after["replied_in_seconds"] >= 300  # the review was 5 minutes old
    speed = (await t.call("viewer", "GET", "/first-hello/reviews")).json()["today"][
        "median_reply_seconds"
    ]
    assert (speed["status"], speed["value"]) == ("ok", str(after["replied_in_seconds"]))


@pytest.mark.integration
@pytest.mark.usefixtures("reviews_manager")
async def test_a_persons_reply_wins_and_turning_it_off_stops_waiting_replies(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await level(t, test_db, 3)
    await reviewed(t, test_db, (5, HAPPY), (5, "Superb, will book again"))
    row = await open_triage(t, test_db)
    assert row is not None

    def both(text: str) -> tuple[str, str, str | None]:
        return ("praise", "high", THANKS) if "Superb" in text else answer_for(text)

    assert await sort(t, test_db, row, Manager(both)) == "answered"
    found = await answers(t)
    first, second = found[HAPPY], found["Superb, will book again"]
    # At L3 it waits for a person's approval.
    assert await send(t, test_db, s3_store, first["review_reply_id"]) == "awaiting_approval"
    # A person who answers the review first wins.
    path = f"/reviews/{(await reply_of(t, first['review_reply_id']))['review_id']}/replies"
    mine = await t.call(
        "marketer", "POST", path, {"text": "Thanks, Asha!", "idempotency_key": "rr-mine-first"}
    )
    assert mine.status_code == 201, mine.text
    stopped = await reply_of(t, first["review_reply_id"])
    assert (stopped["status"], stopped["reason"]) == ("failed", replies.PERSON_FIRST)
    assert (await answers(t))[HAPPY]["status"] == "skipped"
    # Turning it off stops the other one.
    assert (await turn(t, False)).status_code == 200
    other = await reply_of(t, second["review_reply_id"])
    assert (other["status"], other["reason"]) == ("failed", review_hello.TURNED_OFF)
    assert (await answers(t))["Superb, will book again"]["status"] == "skipped"


@pytest.mark.integration
async def test_it_cannot_be_turned_on_before_version_3_passed_its_eval(
    t: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = registry.DEFINITIONS_DIR / "community"
    two = yaml.safe_load((folder / "d9.community_manager.v2.yaml").read_text())
    real = [d for d in registry.registry().versions() if d.id != first_hello.AGENT]
    agents = registry.Registry([*real, AgentDefinition.model_validate({**two, "status": "active"})])
    monkeypatch.setattr(first_hello, "agent_registry", lambda: agents)
    state = (await t.call("viewer", "GET", "/first-hello/reviews")).json()
    assert (state["ready"], state["enabled"]) == (False, False)
    r = await turn(t, True)
    assert (r.status_code, r.json()["code"]) == (409, "assistant_not_ready")
