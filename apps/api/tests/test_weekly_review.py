"""The weekly review workflow (backlog 2.3.7, acceptance: an end-to-end demo workflow on the
platform's own data): the data analyst and the CMO planner work in parallel on a brand's synced
demo data, and the Brand Guardian reviews the narrative as a different agent."""

import json
import os
import re
from collections.abc import AsyncIterator
from datetime import date, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from temporalio.client import Client
from temporalio.worker import Worker

from mos.agents.models import AgentExecution
from mos.audit.models import AuditEvent
from mos.core.config import Settings
from mos.core.db import OrgContext, tenant_session
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.knowledge.embeddings import LocalHashingEmbedder
from mos.measurement.models import MetricCalculation
from mos.model_gateway.service import Gateway
from mos.model_gateway.types import Completion, ModelRequest, Route
from mos.orchestration import agent_tasks, weekly_review
from mos.orchestration import client as temporal
from mos.orchestration.agent_tasks import AgentServices
from mos.orchestration.queues import task_queue
from mos.orchestration.types import ReviewReport, ReviewRequest
from mos.orchestration.worker import Dependencies, build_worker
from mos.orchestration.workflows import WeeklyReviewWorkflow
from mos.workflow import service as workflow
from mos.workflow.models import Task, WorkflowInstance
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_agent_runtime import NARRATIVE, REQUEST
from tests.test_api_governance import Org
from tests.test_api_objectives import OBJ
from tests.test_connector_sync import connect, make_org, sync
from tests.test_model_gateway import BACKUP_PRICES, ROUTES, done

WEEK = (date(2026, 7, 1), date(2026, 7, 7))


class ByContract:
    """A provider that answers by the requested output contract, reading its input the way
    a model would, so parallel agents get the right answers in any order."""

    name = "scripted"

    def __init__(self, word: str = "rose", verdict: str = "pass") -> None:
        self.word, self.verdict = word, verdict
        self.seen: list[str] = []

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        title = (request.output_schema or {}).get("title")
        self.seen.append(str(title))
        text = request.messages[0].text
        if title == "AnalysisNarrative":
            match = re.search(
                r'<input contract="data_analyst.request@1">\n(.*)\n</input>', text, re.S
            )
            assert match is not None
            calcs = json.loads(match[1])["calculations"]
            impressions = next(c for c in calcs if c["kpi_key"] == "impressions")
            value, ref = impressions["value"], impressions["calculation_id"]
            return done(
                json.dumps(
                    {
                        "summary": f"Impressions {self.word} to {value} this week.",
                        "findings": [
                            {"statement": f"Impressions were {value}.", "calculation_ids": [ref]}
                        ],
                        "caveats": ["Demo data."],
                        "confidence": "medium",
                    }
                )
            )
        if title == "TaskGraphProposal":
            task = {"key": "measure", "agent_id": "d10.data_analyst", "title": "Measure"}
            return done(json.dumps({"summary": "Measure first.", "tasks": [task]}))
        assert title == "BrandReview", title
        return done(json.dumps({"verdict": self.verdict, "issues": [], "confidence": "high"}))


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def org(client: AsyncClient) -> Org:
    return await make_org(client)


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


def system(org: Org) -> OrgContext:
    return OrgContext(org_id=org.org_id, actor_type="system", actor_id=None)


async def demo_week(client: AsyncClient, org: Org) -> None:
    account = await connect(client, org)
    r = await sync(client, org, account, WEEK[0].isoformat(), WEEK[1].isoformat())
    assert r.status_code in (200, 201), r.text


async def weights(client: AsyncClient, org: Org) -> None:
    base, h = f"{org.base}/brands/{org.brand_id}", auth(org.owner)
    ids = []
    for name, category in (("Brand awareness", "brand_awareness"), ("Revenue", "sales")):
        r = await client.post(
            f"{base}/objectives", json={**OBJ, "name": name, "category": category}, headers=h
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = await client.put(
        f"{base}/objective-weights",
        json={"raw_weights": dict(zip(ids, [40, 60], strict=True))},
        headers=h,
    )
    assert r.status_code == 200, r.text


async def guideline(client: AsyncClient, org: Org, section: str, text: str) -> None:
    r = await client.put(
        f"{org.base}/brands/{org.brand_id}/guidelines/{section}",
        json={"content": {"text": text}},
        headers=auth(org.owner),
    )
    assert r.status_code == 200, r.text


async def review(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    org: Org,
    provider: ByContract,
) -> ReviewReport:
    gateway = Gateway({"anthropic": provider, "backup": provider}, ROUTES, BACKUP_PRICES)
    deps = Dependencies(
        maker=test_db.app_maker,
        store=s3_store,
        limiter=None,
        agents=AgentServices(gateway, LocalHashingEmbedder()),
        agent_backoff=lambda _: timedelta(milliseconds=100),
    )
    workers: list[Worker] = [
        build_worker(temporal_client, settings, "orchestration", deps),
        build_worker(temporal_client, settings, "agents", deps),
    ]
    request = ReviewRequest(
        org_id=org.org_id,
        brand_id=org.brand_id,
        period_start=WEEK[0],
        period_end=WEEK[1],
        realm="demo",
    )
    async with workers[0], workers[1]:
        report = await temporal_client.execute_workflow(
            WeeklyReviewWorkflow.run,
            request,
            id=f"{request.workflow_id}:{uuid7()}",
            task_queue=task_queue(settings, "orchestration"),
        )
    assert isinstance(report, ReviewReport)
    return report


async def tasks(test_db: DbHandles, org: Org, instance_id: UUID) -> dict[str, Task]:
    async with tenant_session(system(org), test_db.app_maker) as session:
        rows = await session.scalars(select(Task).where(Task.workflow_instance_id == instance_id))
        return {t.key: t for t in rows}


@pytest.mark.temporal
@pytest.mark.integration
async def test_the_weekly_review_runs_three_agents_end_to_end(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    org: Org,
) -> None:
    await demo_week(client, org)
    await weights(client, org)
    await guideline(client, org, "tone_of_voice", "Plain and warm.")
    await guideline(client, org, "prohibited_terminology", "skyrocketed, guaranteed")
    provider = ByContract(word="skyrocketed", verdict="pass")

    report = await review(temporal_client, settings, test_db, s3_store, org, provider)

    assert sorted(provider.seen) == ["AnalysisNarrative", "BrandReview", "TaskGraphProposal"]
    assert report.workflow_state == "qa_review"
    assert report.skipped == []
    assert report.planner is not None
    assert (report.analyst.task_state, report.planner.task_state) == ("qa_review", "qa_review")
    assert report.review is not None
    assert report.review.task_state == "qa_review"
    # The guardian's checks found the banned word, so its pass became revise.
    assert report.verdict == "revise"

    found = await tasks(test_db, org, report.instance_id)
    assert set(found) == {"analyse-performance", "plan-next-week", "brand-review"}
    analysed = found["analyse-performance"]
    assert analysed.state == "revision_required"
    assert analysed.revisions == 1
    assert analysed.state_reason == "Brand review: blocking: Banned term: skyrocketed"
    assert found["brand-review"].agent_key == "d5.brand_guardian@1"
    assert found["brand-review"].input is not None
    assert "skyrocketed" in found["brand-review"].input["content"]
    assert found["brand-review"].input["banned_terms"] == ["skyrocketed", "guaranteed"]
    assert any(g.startswith("tone_of_voice: ") for g in found["brand-review"].input["guidelines"])

    async with tenant_session(system(org), test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, report.instance_id)
        assert instance is not None
        assert instance.definition_key == "weekly_review"
        assert instance.trigger_ref == "demo:2026-07-01..2026-07-07"
        calcs = list(
            await session.scalars(
                select(MetricCalculation).where(MetricCalculation.brand_id == org.brand_id)
            )
        )
        assert {c.kpi_key for c in calcs} == set(weekly_review.DEFAULT_KPIS)
        assert {c.data_realm for c in calcs} == {"demo"}
        decided = await session.scalar(
            select(AuditEvent)
            .where(AuditEvent.entity_id == analysed.id, AuditEvent.action == "task.transition")
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        )
        guardian = await session.scalar(
            select(AgentExecution).where(AgentExecution.task_id == found["brand-review"].id)
        )
    assert decided is not None
    assert guardian is not None
    assert (decided.actor_type, decided.actor_id) == ("agent", guardian.id)
    assert decided.data["to"] == "revision_required"


@pytest.mark.temporal
@pytest.mark.integration
async def test_a_clean_narrative_is_approved_and_planning_waits_for_weights(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    org: Org,
) -> None:
    await demo_week(client, org)
    provider = ByContract(word="rose", verdict="pass")
    report = await review(temporal_client, settings, test_db, s3_store, org, provider)
    assert report.planner is None
    assert report.skipped == [weekly_review.NO_WEIGHTS]
    assert report.verdict == "pass"
    found = await tasks(test_db, org, report.instance_id)
    assert found["analyse-performance"].state == "approved"
    assert "TaskGraphProposal" not in provider.seen

    # Every step can run again after it committed (activity retries) without doing it twice.
    ctx = system(org)
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await session.get(WorkflowInstance, report.instance_id)
        assert instance is not None
        assert instance.temporal_workflow_id is not None
        request = ReviewRequest(
            org_id=org.org_id, brand_id=org.brand_id, period_start=WEEK[0], period_end=WEEK[1]
        )
        again = await weekly_review.prepare(session, ctx, request, instance.temporal_workflow_id)
        assert again.instance_id == report.instance_id
        assert again.skipped == [weekly_review.NO_WEIGHTS]
        review_id = await weekly_review.add_review(session, ctx, instance.id, WEEK[1])
        assert review_id == found["brand-review"].id
        assert await weekly_review.apply_review(session, instance.id) == "pass"
        assert await weekly_review.finish(session, ctx, instance.id) == "qa_review"
        count = await session.scalar(
            select(func.count()).select_from(Task).where(Task.workflow_instance_id == instance.id)
        )
    assert count == 2


@pytest.mark.integration
async def test_an_agent_cannot_review_its_own_work(test_db: DbHandles, org: Org) -> None:
    ctx = system(org)
    fixed = _Fixed(NARRATIVE)
    svc = AgentServices(
        Gateway({"anthropic": fixed, "backup": fixed}, ROUTES, BACKUP_PRICES),
        LocalHashingEmbedder(),
    )
    async with tenant_session(ctx, test_db.app_maker) as session:
        instance = await workflow.create_instance(
            session,
            ctx,
            brand_id=org.brand_id,
            definition_key="weekly_review",
            definition_version=1,
            trigger_type="manual",
        )
        ids = []
        for key in (weekly_review.ANALYSE, weekly_review.REVIEW):
            task = await agent_tasks.add_agent_task(
                session, ctx, instance, key=key, agent_key="d10.data_analyst", payload=REQUEST
            )
            for state in ("planned", "assigned"):
                await workflow.transition(session, ctx, task, state)
            ids.append(task.id)
    for task_id in ids:
        async with tenant_session(ctx, test_db.app_maker) as session:
            await agent_tasks.claim(session, ctx, task_id)
        async with tenant_session(ctx, test_db.app_maker) as session:
            outcome = await agent_tasks.run(session, ctx, svc, task_id, final_attempt=True)
        assert outcome.task_state == "qa_review"
    with pytest.raises(ValueError, match="cannot review its own work"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await weekly_review.apply_review(session, instance.id)


class _Fixed:
    name = "scripted"

    def __init__(self, text: str) -> None:
        self.text = text

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        return done(self.text)


def test_prohibited_terms_are_read_from_the_section_text() -> None:
    text = (
        "- skyrocketed\n* \u201cguaranteed\u201d; free cancellation,\n\n"
        "Never compare our fares with a named competitor in paid ads"
    )
    assert weekly_review.prohibited_terms(text) == [
        "skyrocketed",
        "guaranteed",
        "free cancellation",
    ]
