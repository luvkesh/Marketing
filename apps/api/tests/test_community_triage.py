"""The community manager's suggestions (backlog 5.6.1 part 2, 5.6.2 part 2): a person asks,
the agent sorts the new comments nobody has touched and suggests replies, and code applies
that only to comments still untouched. Escalated comments never reach the agent, a reply
naming an always-human topic is dropped, and nothing is sent: people send replies."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from mos.agents import registry
from mos.agents.contracts import CommunityTriage, TriageRequest
from mos.agents.definition import AgentDefinition
from mos.agents.validation import validate
from mos.audit.models import AuditEvent
from mos.community import triage
from mos.core.config import Settings, get_settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, community_triage
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.relay import Relay
from mos.orchestration.types import CommunityTriageReport, CommunityTriageRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import CommunityTriageWorkflow
from mos.outbox.relay import relay_batch
from mos.outbox.stream import stream_key
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_community_replies import body, commented
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done
from tests.test_outbox_relay import drain
from tests.test_reply_workflow import settings, temporal_client  # noqa: F401 (fixtures)

INPUT = re.compile(r'<input contract="community.triage_request@1">\n(.*)\n</input>', re.S)
QUESTION = "When is the next Goa trip leaving?"
PRAISE = "Loved the Manali trip, thank you!"
SPAM = "Buy 10k followers now at cheap-followers.example"
CRASH = "Your booking page keeps crashing when I pay"
DIRTY = "The hotel room was dirty and nobody helped"
LEGAL = "I will send a legal notice if this is not fixed"


class Manager:
    """Answers each comment by its words: a question, praise, spam, an escalation and a
    complaint whose suggested reply promises a refund."""

    name = "scripted"

    def __init__(self) -> None:
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        given = json.loads(match[1])
        self.inputs.append(given)
        answers = []
        for c in given["comments"]:
            text = c["text"]
            item: tuple[str, str | None]
            if "When" in text:
                item = ("question", "Hi! A teammate will message you the dates.")
            elif "Loved" in text:
                item = ("praise", "Thank you for travelling with us!")
            elif "followers" in text:
                item = ("spam", None)
            elif "crashing" in text:
                item = ("escalate", None)
            else:
                item = ("complaint", "So sorry! We will refund you in full.")
            answers.append(
                {
                    "ref": c["ref"],
                    "category": item[0],
                    "confidence": "medium",
                    "reply": item[1],
                    "rationale": f"The comment reads as {item[0]}.",
                }
            )
        return done(json.dumps({"comments": answers}))


def managers(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "community" / "d9.community_manager.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the community manager active."""
    real = [d for d in registry.registry().versions() if d.id != triage.AGENT]
    agents = registry.Registry(real + managers())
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


def services(provider: Manager) -> AgentServices:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    return AgentServices(gateway, LocalHashingEmbedder())


async def prepare(t: Team, test_db: DbHandles, triage_id: str) -> tuple[Any, Any]:
    request = CommunityTriageRequest(org_id=UUID(t.org), triage_id=UUID(triage_id))
    async with tenant_session(system(t), test_db.app_maker) as session:
        step = await community_triage.prepare(session, system(t), request, f"test/{uuid7()}")
    return request, step


async def run_agent(t: Team, test_db: DbHandles, task_id: UUID, provider: Manager) -> None:
    ctx = system(t)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert await agent_tasks.claim(session, ctx, task_id) == "in_progress"
    async with tenant_session(ctx, test_db.app_maker) as session:
        ran = await agent_tasks.run(session, ctx, services(provider), task_id, final_attempt=True)
        assert ran.execution is not None


async def record(t: Team, test_db: DbHandles, request: Any, task_id: UUID) -> str:
    async with tenant_session(system(t), test_db.app_maker) as session:
        step = await community_triage.record(session, system(t), request, task_id)
    return step.status


def by_text(comments: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {c["text"]: c for c in comments}


# --- the agent's output checks ---------------------------------------------------------------


def test_every_comment_is_answered_once_and_spam_or_escalations_get_no_reply() -> None:
    given = TriageRequest.model_validate(
        {
            "brand_name": "Skyline",
            "language": "en-IN",
            "comments": [
                {"ref": "a", "channel": "x", "text": "Hi", "reply_limit": 20},
                {"ref": "b", "channel": "x", "text": "Spam", "reply_limit": 20},
                {"ref": "c", "channel": "x", "text": "Hmm", "reply_limit": 20},
            ],
        }
    )

    def item(ref: str, category: str, reply: str | None) -> dict[str, Any]:
        return {
            "ref": ref,
            "category": category,
            "confidence": "low",
            "reply": reply,
            "rationale": "why not",
        }

    output = CommunityTriage.model_validate(
        {
            "comments": [
                item("a", "question", "This reply is far longer than twenty."),
                item("a", "praise", "Thanks"),
                item("b", "spam", "Go away"),
                item("z", "praise", "Thanks"),
                item("c", "complaint", "Sorry, 20% off"),
            ]
        }
    )
    found = [(i.code, i.severity, i.path) for i in validate("community.triage@1", output, given)]
    assert found == [
        ("duplicate_comment", "block", "comments[1]"),
        ("unknown_comment", "block", "comments[3]"),
        ("too_long", "block", "comments[0].reply"),
        ("reply_not_allowed", "block", "comments[2].reply"),
        ("reply_figure", "flag", "comments[4].reply"),
    ]
    # t3-07: a suggested reply is sent with one press, so it carries no link or address.
    linked = CommunityTriage.model_validate(
        {
            "comments": [
                item("a", "praise", "pay[.]xyz"),
                item("b", "spam", None),
                item("c", "praise", "Mail a@b.co"),
            ]
        }
    )
    assert [(i.code, i.path, i.detail) for i in validate("community.triage@1", linked, given)] == [
        ("link_not_allowed", "comments[0].reply", "pay.xyz"),
        ("link_not_allowed", "comments[2].reply", "a@b.co"),
    ]
    quiet = CommunityTriage.model_validate({"comments": [item("a", "praise", None)]})
    missing = [(i.code, i.detail) for i in validate("community.triage@1", quiet, given)]
    assert missing == [("missing_comment", "b"), ("missing_comment", "c")]


def test_only_the_comments_own_booking_link_passes_the_link_check() -> None:
    link = "https://app.example.com/book/skyline/7Kq2xZ"
    given = TriageRequest.model_validate(
        {
            "brand_name": "Skyline",
            "language": "en-IN",
            "comments": [
                {
                    "ref": "a",
                    "channel": "x",
                    "text": "Can we talk?",
                    "reply_limit": 200,
                    "booking_link": link,
                },
                {"ref": "b", "channel": "x", "text": "Can we talk?", "reply_limit": 200},
                {
                    "ref": "c",
                    "channel": "x",
                    "text": "Can we talk?",
                    "reply_limit": 200,
                    "booking_link": link,
                },
            ],
        }
    )
    output = CommunityTriage.model_validate(
        {
            "comments": [
                {
                    "ref": ref,
                    "category": "question",
                    "confidence": "high",
                    "reply": reply,
                    "rationale": "asks for a call",
                }
                for ref, reply in (
                    ("a", f"Sure! Book a call: {link}."),
                    ("b", f"Sure! Book a call: {link}"),
                    ("c", f"Sure! Book a call: {link}?x=1"),
                )
            ]
        }
    )
    found = [(i.code, i.path) for i in validate("community.triage@1", output, given)]
    assert found == [
        ("link_not_allowed", "comments[1].reply"),
        ("link_not_allowed", "comments[2].reply"),
        ("reply_figure", "comments[2].reply"),
    ]


# --- asking and applying ---------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.usefixtures("active_manager")
async def test_the_agent_sorts_untouched_comments_and_people_send_its_replies(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    nothing = await t.call("owner", "POST", "/comment-triages")
    assert (nothing.status_code, nothing.json()["code"]) == (422, "nothing_to_sort")
    _, _, made = await commented(
        t, test_db, s3_store, f"ig-{uuid7().hex[-8:]}", QUESTION, PRAISE, SPAM, CRASH, DIRTY, LEGAL
    )
    comments = by_text(made)
    assert comments[LEGAL]["status"] == "escalated"

    viewer = await t.call("viewer", "POST", "/comment-triages")
    assert viewer.status_code == 403
    asked = await t.call("marketer", "POST", "/comment-triages")
    assert asked.status_code == 202, asked.text
    triage_row = asked.json()
    # The rule's escalation never reaches the agent.
    assert set(triage_row["comment_ids"]) == {
        comments[text]["id"] for text in (QUESTION, PRAISE, SPAM, CRASH, DIRTY)
    }
    again = await t.call("owner", "POST", "/comment-triages")
    assert (again.status_code, again.json()["code"]) == (409, "too_many_requests")

    request, step = await prepare(t, test_db, triage_row["id"])
    assert step.next == "sort"
    manager = Manager()
    await run_agent(t, test_db, step.task_id, manager)
    (given,) = manager.inputs
    assert given["language"] == "en-IN"
    assert {c["reply_limit"] for c in given["comments"]} == {2200}
    assert all(c["post_text"] for c in given["comments"])
    # A person sorts one comment while the agent works: the agent's answer leaves it alone.
    decided = await t.call(
        "marketer",
        "POST",
        f"/comments/{comments[PRAISE]['id']}/decision",
        {"status": "handled", "category": "praise"},
    )
    assert decided.status_code == 200
    assert await record(t, test_db, request, step.task_id) == "answered"

    after = by_text((await t.call("viewer", "GET", "/comments")).json())
    question = after[QUESTION]
    assert (question["status"], question["category"], question["categorized_by"]) == (
        "new",
        "question",
        "agent",
    )
    assert question["suggested_reply"] == "Hi! A teammate will message you the dates."
    assert (question["suggestion_confidence"], question["triage_id"]) == (
        "medium",
        triage_row["id"],
    )
    assert (after[SPAM]["category"], after[SPAM]["suggested_reply"]) == ("spam", None)
    crash = after[CRASH]
    assert (crash["status"], crash["category"]) == ("escalated", "escalate")
    assert crash["escalated_because"].startswith("d9.community_manager@1: ")
    # A suggested reply that names an always-human topic is dropped.
    assert (after[DIRTY]["category"], after[DIRTY]["suggested_reply"]) == ("complaint", None)
    assert (after[PRAISE]["categorized_by"], after[PRAISE]["triage_id"]) == ("person", None)
    assert after[LEGAL]["triage_id"] is None

    shown = (await t.call("viewer", "GET", f"/comment-triages/{triage_row['id']}")).json()
    results = {r["comment_id"]: r for r in shown["results"]}
    assert results[comments[PRAISE]["id"]]["applied"] is False
    assert results[comments[PRAISE]["id"]]["note"] == "Someone sorted this comment first."
    assert "escalation_terms@1" in results[comments[DIRTY]["id"]]["note"]
    assert results[comments[QUESTION]["id"]]["reply"] is True
    assert shown["status"] == "answered"
    assert shown["agent_execution_id"]

    # People send replies: the suggestion as it was, then an edited one.
    sent = await t.call(
        "marketer",
        "POST",
        f"/comments/{question['id']}/replies",
        body(question["suggested_reply"]),
    )
    assert sent.status_code == 201, sent.text
    async with tenant_session(system(t), test_db.app_maker) as session:
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.action.in_(
                        ["community_triage.answered", "community.reply.requested"]
                    )
                )
                .order_by(AuditEvent.seq)
            )
        )
    assert [e.action for e in events] == [
        "community_triage.answered",
        "community.reply.requested",
    ]
    assert events[0].data["escalated"] == 1
    assert events[0].data["replies"] == 1
    assert events[1].data["suggestion"] == "unchanged"


@pytest.mark.integration
async def test_without_an_active_manager_the_request_fails_saying_so(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = [d for d in registry.registry().versions() if d.id != triage.AGENT]
    agents = registry.Registry(real + managers(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    await commented(t, test_db, s3_store, f"ig-{uuid7().hex[-8:]}", QUESTION)
    asked = (await t.call("owner", "POST", "/comment-triages")).json()
    _, step = await prepare(t, test_db, asked["id"])
    assert (step.next, step.status, step.reason) == ("done", "failed", community_triage.NO_ANALYST)
    after = (await t.call("viewer", "GET", "/comments")).json()
    assert [(c["category"], c["triage_id"]) for c in after] == [(None, None)]
    # A failed request frees the brand to ask again.
    assert (await t.call("owner", "POST", "/comment-triages")).status_code == 202


@pytest.mark.integration
async def test_replies_longer_than_the_platform_takes_are_refused(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    _, _, (question,) = await commented(t, test_db, s3_store, f"ig-{uuid7().hex[-8:]}", QUESTION)
    long = await t.call("marketer", "POST", f"/comments/{question['id']}/replies", body("a" * 2201))
    assert (long.status_code, long.json()["code"]) == (422, "reply_too_long")


@pytest.mark.integration
async def test_other_organizations_see_no_triage(
    t: Team, client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    await commented(t, test_db, s3_store, f"ig-{uuid7().hex[-8:]}", QUESTION)
    asked = (await t.call("owner", "POST", "/comment-triages")).json()
    other = await team(client, test_db)
    stranger = await client.get(
        f"{t.base}/comment-triages/{asked['id']}", headers=auth(other.subs["owner"])
    )
    assert stranger.status_code in (403, 404)
    mine = await other.call("owner", "GET", f"/comment-triages/{asked['id']}")
    assert mine.status_code == 404
    assert (await other.call("owner", "GET", "/comment-triages")).json() == []


# --- the workflow ----------------------------------------------------------------------------


@pytest.mark.temporal
@pytest.mark.usefixtures("active_manager")
async def test_the_relay_starts_the_triage_and_the_suggestions_wait_for_people(
    temporal_client: Client,  # noqa: F811
    settings: Settings,  # noqa: F811
    t: Team,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    relay_maker: async_sessionmaker[AsyncSession],
) -> None:
    await drain(relay_maker)
    _, _, (question,) = await commented(t, test_db, s3_store, f"ig-{uuid7().hex[-8:]}", QUESTION)
    await drain(relay_maker)
    asked = (await t.call("owner", "POST", "/comment-triages")).json()
    request = CommunityTriageRequest(org_id=UUID(t.org), triage_id=UUID(asked["id"]))
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=services(Manager()),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    redis = Redis.from_url(str(get_settings().redis_url))
    relay = Relay(redis, temporal_client, task_queue(settings, "orchestration"), maxlen=100)
    orchestration = build_worker(temporal_client, settings, "orchestration", deps)
    agents = build_worker(temporal_client, settings, "agents", deps)
    try:
        async with orchestration, agents:
            assert await relay_batch(relay_maker, relay.deliver) >= 1
            handle = temporal_client.get_workflow_handle_for(
                CommunityTriageWorkflow.run, request.workflow_id
            )
            report: CommunityTriageReport = await asyncio.wait_for(handle.result(), timeout=120)
    finally:
        await redis.delete(stream_key(UUID(t.org)))
        await redis.aclose()
    assert (report.status, report.reason) == ("answered", None)
    shown = (await t.call("viewer", "GET", f"/comments/{question['id']}")).json()
    assert (shown["category"], shown["status"]) == ("question", "new")
    assert shown["suggested_reply"] == "Hi! A teammate will message you the dates."
    # Nothing was sent: a person sends replies.
    assert (await t.call("viewer", "GET", "/replies")).json() == []
