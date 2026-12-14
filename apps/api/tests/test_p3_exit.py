"""P3 exit demo (backlog 3.6.1, DEVELOPMENT_ROADMAP.md P3 exit criteria): on a demo brand,
research → opportunities → approved strategy → monthly plan → calendar with a revision.

1. A research finding has at least one source with a retrieval date; an unsourced one is
   refused.
2. An opportunity's score shows its breakdown and methodology version.
3. A monthly plan is generated for the brand, and every calendar entry it makes links an
   objective and a KPI from the registry.
4. Calendar revisions are versioned and say who made them: the planner's agent run, then a
   person.

The planner is a draft until a live evaluation, so it is made active here and answers from a
script (tests/test_monthly_plan_workflow.py); everything else is the product's own code."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from temporalio.client import Client

from mos.core.config import Settings
from mos.core.ids import uuid7
from mos.core.storage import S3ObjectStore
from mos.orchestration import client as temporal
from mos.planning import monthly as svc
from tests.conftest import DbHandles
from tests.helpers import make_client, user_id_of
from tests.test_calendar import approved_strategy, problem
from tests.test_monthly_plan_workflow import Scripted, activate_planner, item, plan
from tests.test_monthly_plans import MONTH, desk

FACTORS = {
    "objective_alignment",
    "audience_fit",
    "evidence_strength",
    "demand_signal",
    "effort",
    "risk",
}


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def temporal_client() -> Client:
    address = os.environ.get("MOS_TEST_TEMPORAL_ADDRESS", "localhost:7233")
    return await temporal.connect(Settings(environment="ci", temporal_address=address))


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="ci", temporal_task_queue_prefix=f"t{uuid7().hex[-12:]}")


@pytest.mark.temporal
async def test_research_to_a_revised_calendar_on_a_demo_brand(
    temporal_client: Client,
    settings: Settings,
    test_db: DbHandles,
    s3_store: S3ObjectStore,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    activate_planner(monkeypatch)
    d = await desk(client, test_db)
    t = d.t
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": d.org}
        )
    await t.made("owner", "PUT", "/objective-weights", {"raw_weights": {t.objective: 100}})

    # 1. Research: no finding without a source; each source says when it was read.
    about = {"topic": "Monsoon getaways", "relevance": "0.8", "evidence_grade": "C"}
    unsourced = {**about, "summary": "Short trips rise in the rains.", "sources": []}
    refused = await t.call("marketer", "POST", "/research/findings", unsourced)
    assert problem(refused) == (422, "finding_needs_source")
    read_on = (datetime.now(UTC) - timedelta(days=2)).replace(microsecond=0)
    source = await t.made(
        "marketer",
        "POST",
        "/research/sources",
        {
            "kind": "reference",
            "title": "Monsoon travel outlook",
            "publisher": "Example Research",
            "retrieved_at": read_on.isoformat(),
        },
    )
    finding = await t.made(
        "marketer",
        "POST",
        "/research/findings",
        {**unsourced, "sources": [{"source_id": source["id"]}]},
    )
    assert finding["data_realm"] == "demo"
    (cited,) = finding["sources"]
    assert datetime.fromisoformat(cited["source"]["retrieved_at"]) == read_on

    # 2. Opportunity: the score shows each factor and the methodology that made it.
    segment = await t.made(
        "marketer",
        "POST",
        "/audiences",
        {"name": "Weekend travellers", "definition": {"interests": ["short trips"]}},
    )
    opportunity = await t.made(
        "marketer",
        "POST",
        "/opportunities",
        {
            "topic": "Monsoon getaway guides",
            "objective_ids": [t.objective],
            "finding_ids": [finding["id"]],
            "audience_segment_ids": [segment["id"]],
            "audience_fit": 4,
            "effort": 2,
            "risk_level": 1,
        },
    )
    score = opportunity["score"]
    assert (score["methodology"], score["classification"]) == ("opportunity-score@1", "calculated")
    assert {f["factor"] for f in score["factors"]} == FACTORS
    assert all(f["status"] in ("ok", "unavailable") for f in score["factors"])
    assert opportunity["data_realm"] == "demo"
    path = f"/opportunities/{opportunity['id']}/status"
    accepted = await t.made("marketer", "POST", path, {"status": "accepted"})
    assert accepted["status"] == "accepted"

    # An approved strategy covering the month gives the planner its pillars.
    strategy = await approved_strategy(t, MONTH.isoformat(), svc.last_of(MONTH).isoformat())
    assert strategy["status"] == "approved"

    # 3. Monthly plan: at L5 a clean, reviewed plan goes on the calendar as the planner.
    await d.level(5)
    asked = await d.ask(entries_wanted=2)
    provider = Scripted(
        [
            item(d, "guide", 5, pillar_key="destinations", opportunity_id=opportunity["id"]),
            item(d, "tips", 12, format="reel", pillar_key="travel_tips"),
        ]
    )
    report = await plan(temporal_client, settings, test_db, s3_store, d, asked["id"], provider)
    assert (report.status, report.attempts) == ("applied", 1)
    (sent,) = provider.inputs
    assert [o["id"] for o in sent["opportunities"]] == [opportunity["id"]]
    assert [f["topic"] for f in sent["findings"]] == ["Monsoon getaways"]
    assert {p["key"] for p in sent["pillars"]} == {"destinations", "travel_tips"}

    shown = await d.shown(asked["id"])
    assert shown["data_realm"] == "demo"
    registry_kpis = {k["key"] for k in await d.rows("/kpis")}
    entries = await d.entries()
    assert len(entries) == 2
    for entry in entries:
        assert entry["objective_id"] == t.objective
        assert entry["kpi_key"] in registry_kpis
        assert (entry["data_realm"], entry["created_by_type"]) == ("demo", "agent")
    guide = next(e for e in entries if e["topic"] == "Topic guide")
    assert guide["opportunity_id"] == opportunity["id"]

    # 4. A person revises an entry: each version says who made it and why.
    entry_path = f"/calendar-entries/{guide['id']}"
    changed = await t.made(
        "marketer",
        "PATCH",
        entry_path,
        {"version": 1, "topic": "Monsoon weekend guide", "reason": "Name the weekend"},
    )
    assert changed["version"] == 2
    history = await d.rows(f"{entry_path}/revisions")
    marketer = await user_id_of(client, t.subs["marketer"])
    assert [
        (r["version"], r["actor_type"], r["agent_execution_id"], r["user_id"], r["reason"])
        for r in history
    ] == [
        (
            1,
            "agent",
            shown["planner_execution_id"],
            None,
            f"Planned by the AI planner for {svc.month_label(MONTH)}",
        ),
        (2, "user", None, str(marketer), "Name the weekend"),
    ]
