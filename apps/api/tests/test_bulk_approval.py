"""Approve one post, several, or a whole month in one click (mos.creative.bulk_approval):
each post's brief, main version and post are approved in order with the rules of a single
approval, and a post that fails one is left out with its reason."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.creative import auto_posts
from mos.creative.models import AdaptationProduction, QaTeamRun
from tests.conftest import DbHandles
from tests.helpers import make_client, qa_team_reads, user_id_of
from tests.test_ahead_posts import production_of, written_ahead
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import adapt, stored_image
from tests.test_inspirations import shown, stop

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


def system(t: Team) -> OrgContext:
    return OrgContext(UUID(t.org), "system", None)


async def ready_post(t: Team, test_db: DbHandles) -> dict[str, Any]:
    """A post written ahead to its end: brief, main version and post all wait for a yes."""
    post, master = await written_ahead(t, test_db)
    pictures = [await stored_image(t, test_db, 1080, 1080) for _ in range(2)]
    await qa_team_reads(t.maker, UUID(t.org), UUID(master["id"]))  # type: ignore[arg-type]
    async with tenant_session(system(t), test_db.app_maker) as s:
        await auto_posts.after_written(s, UUID(t.brand), UUID(post["calendar_entry_id"]))
    asked = await production_of(
        test_db, t, AdaptationProduction, AdaptationProduction.master_content_id, master["id"]
    )
    # The social writer's workflow is not run here: a person writes the post instead.
    await stop(test_db, t, AdaptationProduction, str(asked.id))
    r = await adapt(
        t,
        master,
        format="carousel",
        copy={"text": "Five hill stations."},
        asset_version_ids=pictures,
    )
    assert r.status_code == 201, r.text
    a = r.json()
    assert (
        await t.call("marketer", "POST", f"/adaptations/{a['id']}/status", {"status": "in_qa"})
    ).status_code == 200
    await qa_team_reads(t.maker, UUID(t.org), UUID(a["id"]))  # type: ignore[arg-type]
    now = await shown(t, post)
    assert (now["stage"], now["brief_status"], now["master_status"]) == (
        "post_review",
        "in_review",
        "in_qa",
    )
    assert now["waiting"] == auto_posts.AHEAD_WAITING
    return now


async def approve(t: Team, who: str, body: dict[str, Any]) -> Any:
    return await t.call(who, "POST", "/auto-posts/approve", body)


async def test_one_click_approves_every_step_of_each_ready_post(
    t: Team, test_db: DbHandles
) -> None:
    ready = await ready_post(t, test_db)
    waiting = await t.made(
        "marketer", "POST", "/auto-posts", {"calendar_entry_id": (await t.plan()).json()["id"]}
    )
    body = {"post_ids": [ready["id"], waiting["id"]]}
    # Only people who may approve content.
    assert (await approve(t, "marketer", body)).status_code == 403
    assert (await approve(t, "viewer", body)).status_code == 403
    r = await approve(t, "approver", body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["approved"] == [ready["id"]]
    assert [(x["id"], x["code"]) for x in out["left_out"]] == [(waiting["id"], "not_ready")]
    assert out["left_out"][0]["reason"] == "Approve the brief: your AI team then writes the post."
    done = await shown(t, ready)
    assert (
        done["stage"],
        done["brief_status"],
        done["master_status"],
        done["adaptation_status"],
    ) == (
        "ready",
        "approved",
        "approved",
        "approved",
    )
    async with tenant_session(system(t), test_db.app_maker) as s:
        actions = list(
            await s.scalars(
                select(AuditEvent.action)
                .where(
                    AuditEvent.entity_id.in_(
                        [
                            UUID(done["brief_id"]),
                            UUID(done["master_content_id"]),
                            UUID(done["adaptation_id"]),
                        ]
                    ),
                    AuditEvent.action.like("%approved"),
                )
                .order_by(AuditEvent.seq)
            )
        )
        summary = await s.scalar(
            select(AuditEvent.data).where(AuditEvent.action == "creative.posts_approved")
        )
    # In order, each with its own audit entry.
    assert actions == [
        "content_brief.approved",
        "master_content.approved",
        "channel_adaptation.approved",
    ]
    assert summary is not None
    assert summary["approved"] == [ready["id"]]
    # Approved already: asking again leaves it out.
    again = (await approve(t, "approver", {"post_ids": [ready["id"]]})).json()
    assert [x["code"] for x in again["left_out"]] == ["not_ready"]


async def test_the_month_button_covers_every_ready_post_of_that_month(
    t: Team, test_db: DbHandles
) -> None:
    ready = await ready_post(t, test_db)
    month = ready["planned_local"][:7]
    r = await approve(t, "approver", {"month": month})
    assert r.status_code == 200, r.text
    assert r.json() == {"approved": [ready["id"]], "left_out": []}
    assert problem(await approve(t, "approver", {"month": month})) == (409, "nothing_ready")
    assert problem(await approve(t, "approver", {"month": "2027-13"})) == (422, "validation_failed")
    both = {"month": month, "post_ids": [ready["id"]]}
    assert problem(await approve(t, "approver", both)) == (422, "posts_or_month")


async def test_a_post_that_fails_a_rule_is_left_out_whole(t: Team, test_db: DbHandles) -> None:
    ready = await ready_post(t, test_db)
    approver_id = await user_id_of(t.client, t.subs["approver"])
    # The QA team starts reading the post again: its brief and main version could be
    # approved, the post itself not yet.
    async with tenant_session(system(t), test_db.app_maker) as s:
        s.add(
            QaTeamRun(
                organization_id=UUID(t.org),
                brand_id=UUID(t.brand),
                subject_type="channel_adaptation",
                version_id=UUID(ready["adaptation_id"]),
                reviewers=["d5.brand_guardian"],
                trigger="asked",
                requested_by=approver_id,
            )
        )
    out = (await approve(t, "approver", {"post_ids": [ready["id"]]})).json()
    assert out["approved"] == []
    assert [x["code"] for x in out["left_out"]] == ["qa_not_passed"]
    # Nothing of it was approved: the brief and main version still wait too.
    now = await shown(t, ready)
    assert (now["brief_status"], now["master_status"], now["adaptation_status"]) == (
        "in_review",
        "in_qa",
        "in_qa",
    )
