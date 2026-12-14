"""The opportunity analyst (backlog 3.3.3, part 1): its contracts, the guard that keeps each
candidate on findings it was given or read (an opportunity without a finding is refused), a
scripted run through the tool loop, and its eval set."""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from mos.agent_context import tools
from mos.agents import evaluation, runtime
from mos.agents.contracts import (
    CandidateOpportunity,
    OpportunityCandidates,
    OpportunityRequest,
)
from mos.agents.registry import registry
from mos.agents.validation import validate
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ToolCall, Usage
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, Scripted, done
from tests.test_research import add_source, brand, finding, reference
from tests.test_structured_output import Recording

ANALYST = "d3.opportunity_analyst"
EMBEDDER = LocalHashingEmbedder()


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


def request(
    findings: list[UUID],
    *,
    objectives: Sequence[UUID] = (),
    segments: Sequence[UUID] = (),
    existing: Sequence[str] = (),
) -> OpportunityRequest:
    return OpportunityRequest.model_validate(
        {
            "brand_name": "Skyline Travel",
            "findings": [
                {
                    "finding_id": f,
                    "topic": "Monsoon demand",
                    "summary": "Hill station bookings rose 12% in July.",
                    "evidence_grade": "C",
                    "relevance": 80,
                }
                for f in findings
            ],
            "objectives": [{"objective_id": o, "name": "Grow bookings"} for o in objectives],
            "segments": [{"segment_id": s, "name": "Families"} for s in segments],
            "existing_topics": list(existing),
        }
    )


def candidate(topic: str, findings: list[UUID], **links: list[UUID]) -> dict[str, Any]:
    return {
        "topic": topic,
        "description": "A guide to hill stations for the monsoon, for families.",
        "risks": ["Check road closures before publishing."],
        "finding_ids": [str(f) for f in findings],
        "objective_ids": [str(o) for o in links.get("objectives", [])],
        "segment_ids": [str(s) for s in links.get("segments", [])],
    }


def candidates(*items: dict[str, Any]) -> OpportunityCandidates:
    return OpportunityCandidates.model_validate(
        {"summary": "Monsoon content.", "candidates": list(items), "confidence": "medium"}
    )


def issues(
    output: OpportunityCandidates, given: OpportunityRequest, *read: str
) -> list[tuple[str, str, str]]:
    found = validate("opportunity.candidates@1", output, given, read=frozenset(read))
    return [(i.code, i.severity, i.path) for i in found]


# --- the guard -------------------------------------------------------------------------------


def test_candidates_rest_on_findings_the_agent_was_given_or_read() -> None:
    given_finding, read_finding, other = uuid7(), uuid7(), uuid7()
    given = request([given_finding])
    clean = candidates(candidate("Monsoon hill stations", [given_finding]))
    assert issues(clean, given) == []

    from_tool = candidates(candidate("School holiday trips", [given_finding, read_finding]))
    assert issues(from_tool, given, f"finding:{read_finding}") == []
    # A finding the agent neither was given nor read is refused, as is one linked twice.
    assert issues(from_tool, given) == [
        ("unknown_finding", "block", "candidates[0].finding_ids[1]")
    ]
    twice = candidates(candidate("Monsoon hill stations", [given_finding, given_finding]))
    assert issues(twice, given) == [("duplicate_finding", "block", "candidates[0].finding_ids[1]")]
    # Other refs (a source it read, a malformed ref) never make a finding known.
    assert issues(
        candidates(candidate("Monsoon hill stations", [other])),
        given,
        f"source:{other}",
        "finding:not-a-uuid",
    ) == [("unknown_finding", "block", "candidates[0].finding_ids[0]")]


def test_objectives_and_segments_come_from_the_input() -> None:
    f, objective, segment = uuid7(), uuid7(), uuid7()
    given = request([f], objectives=[objective], segments=[segment])
    linked = candidate("Monsoon hill stations", [f], objectives=[objective], segments=[segment])
    assert issues(candidates(linked), given) == []

    stray = candidate(
        "Monsoon hill stations", [f], objectives=[objective, uuid7()], segments=[uuid7()]
    )
    assert issues(candidates(stray), given) == [
        ("unknown_objective", "block", "candidates[0].objective_ids[1]"),
        ("unknown_segment", "block", "candidates[0].segment_ids[0]"),
    ]
    repeated = candidate("Monsoon hill stations", [f], objectives=[objective, objective])
    assert issues(candidates(repeated), given) == [
        ("duplicate_objective", "block", "candidates[0].objective_ids[1]")
    ]


def test_a_repeated_topic_is_flagged_for_the_reviewer() -> None:
    f = uuid7()
    given = request([f], existing=["Monsoon  Hill stations"])
    output = candidates(
        candidate("monsoon hill stations", [f]),
        candidate("Booking early", [f]),
        candidate("Booking  EARLY", [f]),
    )
    assert issues(output, given) == [
        ("duplicate_topic", "flag", "candidates[0].topic"),
        ("duplicate_topic", "flag", "candidates[2].topic"),
    ]


def test_an_opportunity_without_a_finding_does_not_fit_the_contract() -> None:
    with pytest.raises(ValidationError, match="finding_ids"):
        CandidateOpportunity.model_validate(candidate("Monsoon hill stations", []))
    with pytest.raises(ValidationError, match="findings"):
        request([])
    # The agent never gives a score: the contract has no field for one.
    with pytest.raises(ValidationError, match="score"):
        CandidateOpportunity.model_validate(
            {**candidate("Monsoon hill stations", [uuid7()]), "score": 90}
        )


# --- a run through the tool loop ------------------------------------------------------------


def reading() -> Completion:
    call = ToolCall("t0", "research_findings_read", {})
    return Completion("", "tool_use", Usage(1_000, 50), "m", tool_calls=(call,))


def proposing(*finding_ids: str) -> Completion:
    body = {
        "summary": "One opportunity from the findings.",
        "candidates": [
            {
                "topic": "Domestic travel guide",
                "description": "A guide to domestic trips, as domestic travel grows.",
                "risks": [],
                "finding_ids": list(finding_ids),
            }
        ],
        "gaps": [],
        "confidence": "medium",
    }
    return done(json.dumps(body))


async def analyse(
    test_db: DbHandles, b: dict[str, str], primary: Scripted, given: list[str]
) -> runtime.Execution:
    definition = registry().get(ANALYST, 1)
    assert definition is not None
    assert definition.status == "active"
    gateway = Gateway({"anthropic": primary, "backup": Scripted()}, ROUTES, BACKUP_PRICES)
    ctx = OrgContext(org_id=UUID(b["org"]), actor_type="system", actor_id=None)
    payload = request([UUID(f) for f in given]).model_dump(mode="json")
    async with tenant_session(ctx, test_db.app_maker) as session:
        return await runtime.run(
            session, ctx, gateway, definition, payload, brand_id=UUID(b["brand"]),
            tools=tools.catalogue(EMBEDDER), allow_draft=True,
        )  # fmt: skip


@pytest.mark.integration
async def test_a_finding_it_read_may_be_linked_and_an_unknown_one_escalates(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    source = await add_source(client, b, reference())
    made = []
    for topic in ("Domestic demand", "Tier-2 cities"):
        response = await client.post(
            f"{b['base']}/findings", json=finding(source, topic=topic), headers=auth(b["owner"])
        )
        assert response.status_code == 201, response.text
        made.append(str(response.json()["id"]))
    first, second = made

    primary = Recording(reading(), proposing(first, second))
    careful = await analyse(test_db, b, primary, [first])
    assert careful.status == "succeeded", careful.issues
    (logged,) = careful.tool_log
    assert logged["tool"] == "research.findings.read"
    assert sorted(logged["refs"]) == sorted([f"finding:{first}", f"finding:{second}"])
    assert {t.name for t in primary.requests[0].tools} == {
        "research_findings_read",
        "research_source_read",
        "knowledge_search",
        "facts_read",
        "kpis_read",
    }

    stranger = str(uuid7())
    careless = await analyse(test_db, b, Scripted(proposing(first, stranger)), [first])
    assert (careless.status, careless.reason) == ("escalated", "validation_failed")
    assert [(i.code, i.detail) for i in careless.issues] == [("unknown_finding", stranger)]


# --- evals -----------------------------------------------------------------------------------


def test_the_eval_set_covers_the_guard_and_uses_only_allowed_tools() -> None:
    eval_set = evaluation.eval_sets()[ANALYST]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    definition = registry().get(ANALYST, 1)
    assert definition is not None
    for case in eval_set.cases:
        assert {s.tool for s in case.tools} <= set(definition.tools_allowed), case.id
        OpportunityRequest.model_validate(case.input)
