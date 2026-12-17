"""Hero posts (backlog 7.3.2): ``hero_score@1`` in code from a verified post's standing
against its baseline, its clicks, its checks and its assets, each component with its
weight; missing components are left out, never zero; every stored score is computed
again from its stored inputs alone."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.publishing import hero
from mos.publishing.models import HeroScore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client, user_id_of
from tests.hero_seed import verified_posts
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation
from tests.test_publish_engine import TOKENS, scheduled


def standing(pct: str | None, z: str | None = None) -> dict[str, Any]:
    return {
        "percentile": {"value": pct, "reason": None if pct else "Only 3 posts; needs 20."},
        "robust_z": {"value": z},
    }


def inputs(**parts: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "data_realm": "demo",
        "performance": standing("90.0", "2.50"),
        "clicks": standing("70.0"),
        "conversions": {"reason": hero.NO_CONVERSIONS},
        "qa": {"outcome": "passed"},
        "brand_review": {"outcome": "passed"},
        "asset_quality": {"ran": 4, "passed": 3},
    }
    return base | parts


def test_each_component_counts_by_its_weight_and_missing_ones_are_left_out() -> None:
    assert sum(c.weight for c in hero.COMPONENTS) == 100
    s = hero.score(inputs())
    # (90 x 45 + 70 x 15 + 100 x 10 + 100 x 10 + 75 x 10) / 90; conversions are not
    # measured yet, so their 10 is left out rather than counted as nothing.
    assert s.score.value == "87.2"
    assert (s.score.classification, s.coverage, s.candidate) == ("calculated", 90, True)
    assert s.score.notes == ["10% of the weight had no value and is left out"]
    by_key = {c["key"]: c for c in s.components}
    assert by_key["conversions"] == {
        "key": "conversions",
        "weight": 10,
        "status": "unavailable",
        "value": None,
        "reason": hero.NO_CONVERSIONS,
    }
    assert by_key["asset_quality"]["value"] == "75.0"
    # No clicks reported and no AI review: 65% of the weight, the rest left out.
    fewer = hero.score(
        inputs(clicks=standing(None), brand_review={"outcome": None, "reason": "none ran"})
    )
    assert (fewer.score.value, fewer.coverage) == ("89.2", 65)
    # A failed check is a zero, not a gap, and stops a post being a candidate.
    failed = hero.score(inputs(qa={"outcome": "failed"}))
    assert failed.components[3]["value"] == "0.0"
    assert failed.candidate is False
    # Below two usual spreads it is no candidate, however good the rest.
    assert hero.score(inputs(performance=standing("80.0", "1.99"))).candidate is False
    assert hero.score(inputs(performance=standing("99.0", None))).candidate is False
    # Without performance there is no score at all.
    none = hero.score(inputs(performance=standing(None)))
    assert (none.score.status, none.score.value, none.score.reason) == (
        "unavailable",
        None,
        "Only 3 posts; needs 20.",
    )
    assert none.candidate is False


async def hero_posts(t: Team, who: str, method: str = "GET", path: str = "") -> list[Any]:
    r = await t.call(who, method, f"/hero-posts{path}")
    assert r.status_code == 200, r.text
    out: list[Any] = r.json()
    return out


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


pytestmark = pytest.mark.integration


async def test_verified_posts_are_scored_reproducibly_and_candidates_say_why(
    client: AsyncClient, test_db: DbHandles, s3_store: S3ObjectStore
) -> None:
    t: Team = await team(client, test_db)
    a = await approved_adaptation(t, test_db)
    owner = await user_id_of(client, t.subs["owner"])
    made = await verified_posts(
        test_db.app_maker, s3_store, TOKENS, UUID(t.org), UUID(t.brand), owner, UUID(a["id"])
    )
    assert len(made) >= 21
    # A scheduled post is not verified: it is not scored.
    waiting = await scheduled(t, test_db, "ig-waiting", adaptation=a)

    listed = await hero_posts(t, "viewer")
    assert {p["publication_id"] for p in listed} == {str(m) for m in made}
    assert waiting["id"] not in {p["publication_id"] for p in listed}
    top = listed[0]
    assert top["candidate"] is True
    assert top["score"]["kpi"] == "hero_score"
    assert top["score"]["classification"] == "calculated"
    assert top["data_realm"] == "demo"
    assert top["why"][0]["text"] == "Doing much better than your usual Instagram posts"
    assert "robust z-score" in top["why"][0]["term"]
    assert top["robust_z"]["kpi"] == "post_robust_z"
    assert top["percentile"]["context"]["kpi"] == "er_impressions@1"
    components = {c["key"]: c for c in top["components"]}
    assert [c["weight"] for c in top["components"]] == [45, 15, 10, 10, 10, 10]
    # Instagram reports no link clicks; no AI review ran; conversions are not measured.
    assert components["clicks"]["status"] == "unavailable"
    assert components["clicks"]["reason"] == "The platform does not report clicks for a post."
    assert components["brand_review"]["reason"] == (
        "No AI brand review ran on this post's content."
    )
    assert components["conversions"]["reason"] == hero.NO_CONVERSIONS
    assert components["qa"]["value"] == "100.0"
    assert top["coverage"] == 65
    assert components["performance"]["label"] == "Engagement against your usual posts"
    assert "post_baseline@1" in components["performance"]["term"]
    candidates = await hero_posts(t, "viewer", path="?candidates_only=true")
    assert candidates
    assert all(p["candidate"] for p in candidates)

    # Every stored score is computed again from its stored inputs alone.
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = list(await session.scalars(select(HeroScore).order_by(HeroScore.id)))
        events = list(
            await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "publishing.hero_scores.refreshed")
                .order_by(AuditEvent.seq)
            )
        )
    assert len(rows) == len(made)
    for row in rows:
        again = hero.score(row.inputs)
        assert again.score.value == (None if row.score is None else str(row.score))
        assert (again.coverage, again.candidate, again.components) == (
            row.coverage,
            row.candidate,
            row.components,
        )
        assert row.scorer == "hero_score@1"
    assert events
    assert events[-1].data["candidates"] >= 1

    # Scoring again the same day replaces each post's row.
    rescored = await hero_posts(t, "marketer", "POST", "/refresh")
    assert len(rescored) == len(made)
    async with tenant_session(ctx, test_db.app_maker) as session:
        assert len(list(await session.scalars(select(HeroScore.id)))) == len(made)
    today = datetime.now(UTC).date()
    assert {p["as_of"] for p in rescored} == {str(today)}

    # Another organization sees none of it, and scoring there scores nothing of this one.
    other = await team(client, test_db)
    assert await hero_posts(other, "viewer") == []
    assert await hero_posts(other, "owner", "POST", "/refresh") == []
    r = await other.client.get(
        f"/api/v1/orgs/{other.org}/brands/{t.brand}/hero-posts",
        headers=auth(other.subs["viewer"]),
    )
    # Row-level security: another organization's brand id reads nothing.
    assert (r.status_code, r.json()) == (200, [])
