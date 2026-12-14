"""The keyword analyst (backlog 3.1.6, part 3; AC: numbers come from measurement, never from
the model): its guard, asking it about one cited query report, and a scripted run whose
clusters become proposed findings with the numbers summed by code."""

import json
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from mos.agents import evaluation, registry
from mos.agents.contracts import KeywordCluster, KeywordClusters, KeywordRequest, QueryRow
from mos.agents.definition import AgentDefinition
from mos.agents.models import AgentExecution
from mos.agents.validation import validate
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, research_question
from mos.research.models import ResearchFinding
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_model_gateway import done
from tests.test_research import add_source, brand, reference
from tests.test_research_questions import research
from tests.test_search_query_reports import report, synced, term

ANALYST = "d2.keyword_analyst"
INPUT = re.compile(r'<input contract="keyword.request@1">\n(.*)\n</input>', re.S)


def request(*queries: str, topics: tuple[str, ...] = ()) -> KeywordRequest:
    return KeywordRequest(
        brand_name="Skyline Travel",
        question="Where is search demand?",
        period_start=datetime(2026, 10, 1).date(),
        period_end=datetime(2026, 10, 31).date(),
        queries=[
            QueryRow(
                query=q,
                clicks=1,
                impressions=10,
                ctr="10.00",
                position="2.0",
                days=1,
                branded=None,
            )
            for q in queries
        ],
        existing_topics=list(topics),
    )


def clusters(*items: tuple[str, list[str], str]) -> KeywordClusters:
    return KeywordClusters(
        summary="Demand is about Goa.",
        clusters=[
            KeywordCluster(
                name=name, intent="commercial", queries=qs, insight=insight, relevance=70
            )
            for name, qs, insight in items
        ],
        confidence="medium",
    )


def codes(output: KeywordClusters, given: KeywordRequest) -> list[tuple[str, str, str]]:
    return [(i.code, i.severity, i.path) for i in validate("keyword.clusters@1", output, given)]


# --- the guard and the contract ------------------------------------------------------------


def test_clusters_name_only_the_report_s_queries_once() -> None:
    given = request("goa flights", "goa hotels", "goa 2027 trips", topics=("Goa hotels",))
    output = clusters(
        ("Goa flights", ["goa flights", "goa trains"], "People compare fares."),
        ("Goa hotels", ["goa hotels", "goa flights"], "Stays near beaches."),
        ("Goa next year", ["goa 2027 trips"], "Plans for 2027 start early; 40% book late."),
    )
    assert codes(output, given) == [
        ("unknown_query", "block", "clusters[0].queries[1]"),
        ("duplicate_query", "block", "clusters[1].queries[1]"),
        ("duplicate_topic", "flag", "clusters[1].name"),
        # 2027 is in the cluster's query; 40% is not, and numbers come from measurement.
        ("unsupported_number", "flag", "clusters[2].insight"),
    ]


def test_a_cluster_carries_no_numbers_and_needs_a_query() -> None:
    fields = set(KeywordCluster.model_fields)
    assert fields == {"name", "intent", "queries", "insight", "relevance"}
    with pytest.raises(ValidationError):
        KeywordCluster(name="Goa", intent="commercial", queries=[], insight="Fares.", relevance=1)
    with pytest.raises(ValidationError):
        KeywordCluster.model_validate(
            {"name": "Goa", "intent": "local", "queries": ["goa"], "insight": "x" * 3}
            | {"relevance": 1}
        )


def test_the_eval_set_fits_the_contract_and_has_an_adversarial_case() -> None:
    eval_set = evaluation.eval_sets()[ANALYST]
    assert len(eval_set.cases) >= evaluation.MIN_CASES
    assert any("adversarial" in c.tags for c in eval_set.cases)
    definition = registry.registry().get(ANALYST, 1)
    assert definition is not None
    assert (definition.status, definition.tools_allowed) == ("active", ())
    for case in eval_set.cases:
        assert not case.tools, case.id
        KeywordRequest.model_validate(case.input)


# --- asking and running -------------------------------------------------------------------


class Analyst:
    """Answers with the clusters it is given, or by default two clusters of the report."""

    name = "scripted"

    def __init__(self, body: dict[str, Any] | None = None) -> None:
        self.body = body
        self.inputs: list[dict[str, Any]] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        match = INPUT.search(request.messages[0].text)
        assert match is not None
        self.inputs.append(json.loads(match[1]))
        body = self.body or {
            "summary": "Most demand is for cheap Goa flights; people also find the brand by name.",
            "clusters": [
                {
                    "name": "Cheap flights to Goa",
                    "intent": "commercial",
                    "queries": ["cheap flights delhi to goa", "goa monsoon packages"],
                    "insight": "People compare fares and packages before the monsoon.",
                    "relevance": 85,
                },
                {
                    "name": "Finding the brand by name",
                    "intent": "navigational",
                    "queries": ["aertrip.com login", "AerTrip hotels"],
                    "insight": "Returning customers search for the brand to sign in or book stays.",
                    "relevance": 40,
                },
            ],
            "gaps": ["Rare queries are not listed."],
            "confidence": "medium",
        }
        return done(json.dumps(body))


def analysts(*, active: bool = True) -> list[AgentDefinition]:
    source = registry.DEFINITIONS_DIR / "research" / "d2.keyword_analyst.v1.yaml"
    base = yaml.safe_load(source.read_text())
    return [AgentDefinition.model_validate({**base, "status": "active" if active else "draft"})]


@pytest.fixture
def active_analyst(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real definitions, with the keyword analyst active."""
    real = [d for d in registry.registry().versions() if d.id != ANALYST]
    agents = registry.Registry(real + analysts())
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def cited_report(
    client: AsyncClient, test_db: DbHandles, store: S3ObjectStore, b: dict[str, str]
) -> str:
    """Query rows synced for October, the brand's term, a report and its citation."""
    await synced(test_db, store, b)
    await term(client, b, "aertrip")
    made = await report(client, b)
    return await add_source(client, b, {"kind": "search_query_report", "report_id": made["id"]})


async def ask(client: AsyncClient, b: dict[str, str], **body: Any) -> Any:
    body.setdefault("question", "Where is search demand for Goa trips?")
    body.setdefault("agent", ANALYST)
    return await client.post(f"{b['base']}/questions", json=body, headers=auth(b["owner"]))


@pytest.mark.integration
async def test_the_keyword_analyst_reads_exactly_one_query_report(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    other = await add_source(client, b, reference())
    cited = await cited_report(client, test_db, s3_store, b)
    for body in ({}, {"source_ids": [other]}, {"source_ids": [cited, other]}):
        refused = await ask(client, b, **body)
        assert refused.status_code == 422, body
        assert refused.json()["code"] == "query_report_required"
    asked = await ask(client, b, source_ids=[cited])
    assert asked.status_code == 202, asked.text
    assert (asked.json()["agent_key"], asked.json()["source_ids"]) == (ANALYST, [cited])
    # The research agent may still read a report among other sources.
    mixed = await ask(client, b, agent="d2.market_researcher", source_ids=[cited, other])
    assert mixed.status_code == 202, mixed.text


@pytest.mark.integration
async def test_without_an_active_analyst_the_question_fails_saying_so(
    client: AsyncClient,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = [d for d in registry.registry().versions() if d.id != ANALYST]
    agents = registry.Registry(real + analysts(active=False))
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)
    b = await brand(client)
    cited = await cited_report(client, test_db, s3_store, b)
    asked = (await ask(client, b, source_ids=[cited])).json()
    assert await research(test_db, b, asked["id"], Analyst()) == "failed"  # type: ignore[arg-type]
    got = await client.get(f"{b['base']}/questions/{asked['id']}", headers=auth(b["owner"]))
    assert got.json()["reason"] == research_question.NO_KEYWORD_ANALYST


@pytest.mark.integration
@pytest.mark.usefixtures("active_analyst")
async def test_clusters_become_findings_with_numbers_from_the_report(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    cited = await cited_report(client, test_db, s3_store, b)
    asked = (await ask(client, b, source_ids=[cited])).json()
    analyst = Analyst()
    assert await research(test_db, b, asked["id"], analyst) == "answered"  # type: ignore[arg-type]

    (given,) = analyst.inputs
    assert (given["period_start"], given["terms"]) == ("2026-10-01", ["aertrip"])
    assert given["queries"][0] == {
        "query": "cheap flights delhi to goa",
        "clicks": 40,
        "impressions": 1000,
        "ctr": "4.00",
        "position": "5.0",
        "days": 2,
        "branded": False,
    }

    owner = auth(b["owner"])
    got = (await client.get(f"{b['base']}/questions/{asked['id']}", headers=owner)).json()
    first, second = got["proposals"]
    assert (first["topic"], first["intent"], first["evidence_grade"], first["relevance"]) == (
        "Cheap flights to Goa",
        "commercial",
        "A",
        85,
    )
    # Summed by code from the report: 40 + 0 clicks, 1000 + 90 impressions.
    assert first["summary"] == (
        "People compare fares and packages before the monsoon. Search Console, 2026-10-01 to "
        "2026-10-03: 2 queries, 40 clicks, 1090 impressions, click-through rate 3.67%; 0 of 2 "
        "branded by the brand's search terms."
    )
    assert first["queries"] == ["cheap flights delhi to goa", "goa monsoon packages"]
    assert first["citations"] == [
        {
            "source_id": cited,
            "locator": "Queries: cheap flights delhi to goa; goa monsoon packages",
            "quote": None,
        }
    ]
    assert second["summary"].endswith("2 of 2 branded by the brand's search terms.")

    accepted = await client.post(
        f"{b['base']}/questions/{asked['id']}/proposals/0/accept", headers=owner
    )
    assert accepted.status_code == 200, accepted.text
    ctx = OrgContext(UUID(b["org"]), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        finding = await s.scalar(
            select(ResearchFinding).where(ResearchFinding.topic == "Cheap flights to Goa")
        )
        assert finding is not None
        execution = await s.get(AgentExecution, finding.proposed_by_execution_id)
        assert execution is not None
        assert (execution.agent_id, execution.agent_version) == (ANALYST, 1)
    assert (finding.evidence_grade, finding.created_by_type) == ("A", "user")


@pytest.mark.integration
@pytest.mark.usefixtures("active_analyst")
async def test_a_cluster_naming_a_query_the_report_lacks_is_not_kept(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    b = await brand(client)
    cited = await cited_report(client, test_db, s3_store, b)
    asked = (await ask(client, b, source_ids=[cited])).json()
    invented = Analyst(
        {
            "summary": "Free tickets are popular.",
            "clusters": [
                {
                    "name": "Free tickets",
                    "intent": "transactional",
                    "queries": ["free tickets for everyone"],
                    "insight": "People want free tickets.",
                    "relevance": 99,
                }
            ],
            "confidence": "high",
        }
    )
    status = await research(test_db, b, asked["id"], invented)  # type: ignore[arg-type]
    assert status == "failed"
    got = await client.get(f"{b['base']}/questions/{asked['id']}", headers=auth(b["owner"]))
    assert got.json()["reason"].startswith("The keyword analyst could not answer.")
    assert got.json()["proposals"] == []
