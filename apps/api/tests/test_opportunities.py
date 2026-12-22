"""Content opportunities (backlog 3.3.1, PRD RES-02, P3 exit criterion 2): every score is
stored and returned with its breakdown, methodology and weight versions; a missing factor is
unavailable, never 0, and the coverage is shown; scores are labelled prioritization, not
prediction; changing the weights rescores and records the version; opportunities stay inside
their organization and brand."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration

OBJ = {"priority": 2, "timeframe_start": "2027-01-01", "timeframe_end": "2027-12-31"}
DEFAULT_RAW = {
    "objective_alignment": 30,
    "audience_fit": 15,
    "evidence_strength": 20,
    "demand_signal": 15,
    "effort": 10,
    "risk": 10,
}


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


class Brand:
    def __init__(self, client: AsyncClient, owner: str, org: str, brand: str) -> None:
        self.client, self.owner, self.org, self.brand = client, owner, org, brand
        self.base = f"/api/v1/orgs/{org}/brands/{brand}"
        self.h = auth(owner)

    async def post(self, path: str, body: dict[str, Any], status: int = 201) -> dict[str, Any]:
        r = await self.client.post(f"{self.base}{path}", json=body, headers=self.h)
        assert r.status_code == status, r.text
        out: dict[str, Any] = r.json()
        return out

    async def objective(self, name: str, category: str = "sales") -> str:
        made = await self.post("/objectives", {**OBJ, "name": name, "category": category})
        return str(made["id"])

    async def objective_weights(self, raw: dict[str, int]) -> None:
        r = await self.client.put(
            f"{self.base}/objective-weights", json={"raw_weights": raw}, headers=self.h
        )
        assert r.status_code == 200, r.text

    async def segment(self, name: str = "Weekend travellers") -> str:
        made = await self.post(
            "/audiences", {"name": name, "definition": {"interests": ["short trips"]}}
        )
        return str(made["id"])

    async def finding(self, grade: str = "B", topic: str = "Hill stations") -> str:
        source = await self.post(
            "/research/sources",
            {
                "kind": "reference",
                "title": "Monsoon travel outlook",
                "publisher": "Example Research",
                "retrieved_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
            },
        )
        if grade in ("A", "B"):
            # A reference supports C at best; a measured KPI is needed for A or B. Raise the
            # cap directly: these tests are about opportunities, not research grading.
            await set_max_grade(self, source["id"], grade)
        made = await self.post(
            "/research/findings",
            {
                "topic": topic,
                "summary": f"Bookings for {topic.lower()} rose.",
                "relevance": "0.8",
                "evidence_grade": grade,
                "sources": [{"source_id": source["id"]}],
            },
        )
        return str(made["id"])


DB: DbHandles


async def set_max_grade(b: Brand, source_id: str, grade: str) -> None:
    async with DB.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE research_source SET max_grade = :g WHERE id = :s"),
            {"g": grade, "s": UUID(source_id)},
        )


@pytest.fixture(autouse=True)
def _db(test_db: DbHandles) -> None:
    global DB
    DB = test_db


async def brand(client: AsyncClient) -> Brand:
    owner = new_sub()
    org = await new_org(client, owner)
    return Brand(client, owner, org["id"], await first_brand(client, owner, org["id"]))


def factors(opportunity: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["factor"]: f for f in opportunity["score"]["factors"]}


async def test_a_score_is_stored_and_returned_with_its_breakdown(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    sales, reach = await b.objective("Revenue"), await b.objective("Reach", "brand_awareness")
    await b.objective_weights({sales: 60, reach: 40})
    segment, finding = await b.segment(), await b.finding("B")

    made = await b.post(
        "/opportunities",
        {
            "topic": "Monsoon hill-station guides",
            "description": "Guides for weekend trips to hill stations in the monsoon.",
            "risks": ["Landslide closures can make guides outdated."],
            "objective_ids": [sales],
            "audience_segment_ids": [segment],
            "finding_ids": [finding],
            "audience_fit": 4,
            "effort": 2,
            "risk_level": 1,
        },
    )
    score = made["score"]
    assert (made["status"], made["data_realm"], made["created_by_type"]) == ("new", "live", "user")
    assert score["label"] == "Prioritization, not prediction"
    assert (score["methodology"], score["classification"]) == ("opportunity-score@2", "calculated")
    # Every factor this version measures is known (the demand signal is not held against it).
    assert (score["status"], score["value"], score["coverage"]) == ("ok", "72.6", "1.0000")
    assert (score["weights_version"], score["objective_weights_version"]) == (0, 1)
    assert score["stale"] is False
    assert score["scored_at"]
    f = factors(made)
    assert f["objective_alignment"]["value"] == "0.60000000"
    assert f["evidence_strength"]["basis"] == {"best_grade": "B", "active_findings": 1}
    assert (f["demand_signal"]["status"], f["demand_signal"]["reason"]) == (
        "unavailable",
        "no_search_demand_data",
    )
    assert f["objective_alignment"]["label"] == "Fits your goals"
    assert made["active_finding_grades"] == ["B"]

    read = await client.get(f"{b.base}/opportunities/{made['id']}", headers=b.h)
    assert read.json() == made
    async with tenant_session(
        OrgContext(org_id=UUID(b.org), actor_type="system", actor_id=None), test_db.app_maker
    ) as session:
        event = await session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "opportunity.created",
                AuditEvent.entity_id == UUID(made["id"]),
            )
        )
    assert event is not None
    assert (event.data["score"], event.data["methodology"]) == ("72.6", "opportunity-score@2")


async def test_missing_factors_are_unavailable_and_the_coverage_shows(client: AsyncClient) -> None:
    b = await brand(client)
    bare = await b.post("/opportunities", {"topic": "Visa explainers"})
    score = bare["score"]
    assert (score["status"], score["value"], score["reason"], score["coverage"]) == (
        "unavailable",
        None,
        "low_coverage",
        "0.0000",
    )
    assert {k: (v["status"], v["value"], v["reason"]) for k, v in factors(bare).items()} == {
        "objective_alignment": ("unavailable", None, "no_objective_linked"),
        "audience_fit": ("unavailable", None, "not_rated"),
        "evidence_strength": ("unavailable", None, "no_active_finding"),
        "demand_signal": ("unavailable", None, "no_search_demand_data"),
        "effort": ("unavailable", None, "not_estimated"),
        "risk": ("unavailable", None, "not_assessed"),
    }
    # Linked to an objective while the brand has no objective weights: still not 0.
    goal = await b.objective("Revenue")
    patched = await b.client.patch(
        f"{b.base}/opportunities/{bare['id']}",
        json={"objective_ids": [goal], "effort": 3},
        headers=b.h,
    )
    assert patched.status_code == 200, patched.text
    f = factors(patched.json())
    assert f["objective_alignment"]["reason"] == "objective_weights_not_set"
    assert (f["effort"]["value"], patched.json()["score"]["coverage"]) == ("0.5", "0.1176")
    # null clears a rating again.
    cleared = await b.client.patch(
        f"{b.base}/opportunities/{bare['id']}", json={"effort": None}, headers=b.h
    )
    assert factors(cleared.json())["effort"]["reason"] == "not_estimated"


async def test_changing_the_weights_rescores_and_records_the_version(client: AsyncClient) -> None:
    b = await brand(client)
    goal = await b.objective("Revenue")
    await b.objective_weights({goal: 100})
    finding, segment = await b.finding("C"), await b.segment()
    aligned = await b.post(
        "/opportunities",
        {"topic": "Aligned", "objective_ids": [goal], "effort": 5, "risk_level": 5},
    )
    easy = await b.post(
        "/opportunities",
        {
            "topic": "Easy",
            "finding_ids": [finding],
            "audience_segment_ids": [segment],
            "audience_fit": 3,
            "effort": 1,
            "risk_level": 1,
        },
    )
    # Defaults: aligned 0.3x1 / 0.5 = 60.0; easy (0.15x0.5 + 0.2x0.5 + 0.1 + 0.1) / 0.55.
    assert (aligned["score"]["value"], easy["score"]["value"]) == ("60.0", "68.2")
    listed = await client.get(f"{b.base}/opportunities", headers=b.h)
    assert [o["topic"] for o in listed.json()] == ["Easy", "Aligned"]

    weights = await client.get(f"{b.base}/opportunity-weights", headers=b.h)
    assert weights.json()["version"] == 0
    assert {f["factor"]: f["display_percent"] for f in weights.json()["factors"]} == {
        k: f"{v}.0" for k, v in DEFAULT_RAW.items()
    }

    favour_alignment = {**DEFAULT_RAW, "objective_alignment": 100}
    preview = await client.post(
        f"{b.base}/opportunity-weights/preview", json={"raw": favour_alignment}, headers=b.h
    )
    assert preview.status_code == 200, preview.text
    assert [(o["topic"], o["current"]) for o in preview.json()["opportunities"]] == [
        ("Aligned", "60.0"),
        ("Easy", "68.2"),
    ]
    first, second = (o["preview"] for o in preview.json()["opportunities"])
    # Alignment now weighs 100 of 170: Easy, which has none, covers too little to rank.
    assert (first["value"], second["status"], second["reason"]) == (
        "83.3",
        "unavailable",
        "low_coverage",
    )
    assert first["weights_version"] is None
    # A preview saves nothing.
    assert (await client.get(f"{b.base}/opportunity-weights", headers=b.h)).json()["version"] == 0

    saved = await client.put(
        f"{b.base}/opportunity-weights", json={"raw": favour_alignment}, headers=b.h
    )
    assert saved.status_code == 200, saved.text
    assert (saved.json()["version"], saved.json()["rescored"]) == (1, 2)
    listed = await client.get(f"{b.base}/opportunities", headers=b.h)
    assert [(o["topic"], o["score"]["weights_version"]) for o in listed.json()] == [
        ("Aligned", 1),
        ("Easy", 1),
    ]
    again = await client.put(
        f"{b.base}/opportunity-weights", json={"raw": DEFAULT_RAW}, headers=b.h
    )
    assert again.json()["version"] == 2


async def test_weights_must_name_every_factor(client: AsyncClient) -> None:
    b = await brand(client)
    url = f"{b.base}/opportunity-weights"
    missing = await client.put(url, json={"raw": {"effort": 10}}, headers=b.h)
    assert (missing.status_code, missing.json()["code"]) == (422, "weights_must_cover_factors")
    zero = await client.put(url, json={"raw": dict.fromkeys(DEFAULT_RAW, 0)}, headers=b.h)
    assert zero.json()["code"] == "invalid_weights"
    over = await client.put(url, json={"raw": {**DEFAULT_RAW, "risk": 101}}, headers=b.h)
    assert over.status_code == 422
    unknown = await client.put(url, json={"raw": {**DEFAULT_RAW, "virality": 5}}, headers=b.h)
    assert unknown.status_code == 422


async def test_a_score_says_when_it_is_out_of_date(client: AsyncClient) -> None:
    b = await brand(client)
    goal, other = await b.objective("Revenue"), await b.objective("Reach", "brand_awareness")
    await b.objective_weights({goal: 50, other: 50})
    finding = await b.finding("C")
    made = await b.post(
        "/opportunities",
        {"topic": "Guides", "objective_ids": [goal], "finding_ids": [finding], "effort": 3},
    )
    assert made["score"]["value"] == "50.0"

    # The objective weights and the finding change after the scoring.
    await b.objective_weights({goal: 100, other: 0})
    archived = await client.post(
        f"{b.base}/research/findings/{finding}/archive",
        json={"reason": "Superseded by newer data."},
        headers=b.h,
    )
    assert archived.status_code == 200
    read = (await client.get(f"{b.base}/opportunities/{made['id']}", headers=b.h)).json()
    assert (read["score"]["value"], read["score"]["stale"]) == ("50.0", True)
    assert read["active_finding_grades"] == []

    rescored = await client.post(f"{b.base}/opportunities/rescore", headers=b.h)
    assert rescored.json() == {"rescored": 1}
    read = (await client.get(f"{b.base}/opportunities/{made['id']}", headers=b.h)).json()
    assert read["score"]["stale"] is False
    assert read["score"]["objective_weights_version"] == 2
    assert factors(read)["evidence_strength"]["reason"] == "no_active_finding"
    # The archived finding stays linked; it just no longer counts.
    assert read["finding_ids"] == [finding]
    assert (await client.post(f"{b.base}/opportunities/rescore", headers=b.h)).json() == {
        "rescored": 0
    }


async def test_status_moves_only_along_the_allowed_paths(client: AsyncClient) -> None:
    b = await brand(client)
    made = await b.post("/opportunities", {"topic": "Guides", "effort": 2})
    url = f"{b.base}/opportunities/{made['id']}"

    async def move(status: str, reason: str | None = None) -> Any:
        return await client.post(
            f"{url}/status", json={"status": status, "reason": reason}, headers=b.h
        )

    assert (await move("planned")).json()["code"] == "invalid_transition"
    assert (await move("rejected")).json()["code"] == "reason_required"
    assert (await move("accepted")).json()["status"] == "accepted"
    planned = await move("planned")
    assert planned.json()["status"] == "planned"
    closed = await client.patch(url, json={"effort": 1}, headers=b.h)
    assert (closed.status_code, closed.json()["code"]) == (409, "opportunity_closed")
    assert (await move("accepted")).status_code == 200
    rejected = await move("rejected", "Too close to a competitor's series.")
    assert (rejected.json()["status"], rejected.json()["status_reason"]) == (
        "rejected",
        "Too close to a competitor's series.",
    )
    listed = await client.get(f"{b.base}/opportunities", headers=b.h)
    assert listed.json() == []
    rejected_list = await client.get(f"{b.base}/opportunities?status=rejected", headers=b.h)
    assert [o["id"] for o in rejected_list.json()] == [made["id"]]
    reopened = await move("new")
    assert (reopened.json()["status"], reopened.json()["status_reason"]) == ("new", None)


async def test_links_must_belong_to_the_brand(client: AsyncClient) -> None:
    b, other = await brand(client), await brand(client)
    foreign_goal, foreign_finding = await other.objective("Theirs"), await other.finding("C")
    segment = await b.segment()

    async def refused(body: dict[str, Any]) -> str:
        r = await client.post(f"{b.base}/opportunities", json={"topic": "x", **body}, headers=b.h)
        assert r.status_code == 422, r.text
        return str(r.json()["code"])

    assert await refused({"objective_ids": [foreign_goal]}) == "objective_not_found"
    assert await refused({"finding_ids": [foreign_finding]}) == "finding_not_found"
    assert await refused({"audience_segment_ids": [await other.segment()]}) == "segment_not_found"
    assert await refused({"audience_fit": 4}) == "audience_fit_needs_segment"
    assert await refused({"audience_segment_ids": [segment, segment]}) == "duplicate_link"
    assert await refused({"effort": 0}) == "validation_failed"
    old = await b.finding("C")
    await client.post(
        f"{b.base}/research/findings/{old}/archive", json={"reason": "Out of date."}, headers=b.h
    )
    assert await refused({"finding_ids": [old]}) == "finding_archived"


async def test_a_demo_finding_makes_the_opportunity_demo(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b = await brand(client)
    live = await b.post("/opportunities", {"topic": "Live idea"})
    assert live["data_realm"] == "live"
    async with test_db.owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organization SET data_realm = 'demo' WHERE id = :o"), {"o": UUID(b.org)}
        )
    finding = await b.finding("C")
    demo = await b.post("/opportunities", {"topic": "Demo idea", "finding_ids": [finding]})
    assert demo["data_realm"] == "demo"
    only_demo = await client.get(f"{b.base}/opportunities?realm=demo", headers=b.h)
    only_live = await client.get(f"{b.base}/opportunities?realm=live", headers=b.h)
    assert [o["topic"] for o in only_demo.json()] == ["Demo idea"]
    assert [o["topic"] for o in only_live.json()] == ["Live idea"]


async def test_opportunities_stay_inside_their_organization_and_brand(
    client: AsyncClient, test_db: DbHandles
) -> None:
    b, other = await brand(client), await brand(client)
    made = await b.post("/opportunities", {"topic": "Guides"})
    theirs = f"/api/v1/orgs/{b.org}/brands/{b.brand}/opportunities"
    for path in (theirs, f"{theirs}/{made['id']}"):
        assert (await client.get(path, headers=other.h)).status_code in (403, 404)
    # The other organization's URL with this opportunity's id finds nothing.
    assert (
        await client.get(f"{other.base}/opportunities/{made['id']}", headers=other.h)
    ).status_code == 404
    assert (
        await client.patch(
            f"{other.base}/opportunities/{made['id']}", json={"effort": 1}, headers=other.h
        )
    ).status_code == 404

    owner_id = await user_id_of(client, b.owner)
    viewer, _ = await add_member(test_db, UUID(b.org), owner_id, "viewer")
    marketer, _ = await add_member(test_db, UUID(b.org), owner_id, "marketer")
    assert (await client.get(theirs, headers=auth(viewer))).status_code == 200
    denied = await client.post(theirs, json={"topic": "x"}, headers=auth(viewer))
    assert denied.status_code == 403
    denied = await client.put(
        f"{b.base}/opportunity-weights", json={"raw": DEFAULT_RAW}, headers=auth(viewer)
    )
    assert denied.status_code == 403
    allowed = await client.post(theirs, json={"topic": "Marketer idea"}, headers=auth(marketer))
    assert allowed.status_code == 201
    # Another brand of the same organization does not see them.
    second = await client.post(f"/api/v1/orgs/{b.org}/brands", json={"name": "Second"}, headers=b.h)
    assert second.status_code == 201, second.text
    other_brand = f"/api/v1/orgs/{b.org}/brands/{second.json()['id']}/opportunities"
    assert (await client.get(other_brand, headers=b.h)).json() == []
    assert (await client.get(f"{other_brand}/{made['id']}", headers=b.h)).status_code == 404
