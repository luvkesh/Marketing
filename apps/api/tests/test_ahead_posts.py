"""Posts written ahead (mos.creative.ahead): the AI team writes each next version while the
one before waits for its yes and picks the pictures itself, and people still approve every
version, in order, never the person who asked."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from mos.core.db import OrgContext, tenant_session
from mos.creative import ahead, auto_posts
from mos.creative.models import AdaptationProduction, AutoPost, ContentProduction, QaTeamRun
from mos.orchestration import qa_team as qa_team_steps
from mos.planning.models import CalendarEntry
from tests.conftest import DbHandles
from tests.helpers import make_client, qa_team_reads
from tests.test_calendar import Team, problem, team
from tests.test_channel_adaptations import stored_image
from tests.test_content_briefs import entry
from tests.test_content_briefs import move as move_brief
from tests.test_inspirations import shown, stop
from tests.test_master_content import move as move_master
from tests.test_master_content import write, written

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


async def production_of(test_db: DbHandles, t: Team, model: Any, column: Any, of: str) -> Any:
    async with tenant_session(system(t), test_db.app_maker) as s:
        return await s.scalar(select(model).where(column == UUID(of)))


async def written_ahead(t: Team, test_db: DbHandles) -> tuple[dict[str, Any], dict[str, Any]]:
    """A carousel post written ahead to its main version, which waits in QA."""
    e = await entry(t, brief="Five hill stations under three hours away.")
    post = await t.made(
        "marketer", "POST", "/auto-posts", {"calendar_entry_id": e["id"], "ahead": True}
    )
    assert post["ahead"] is True
    # The brief waits for its yes, yet the copywriter is already asked.
    assert (post["stage"], post["brief_status"]) == ("content_writing", "in_review")
    made = await production_of(
        test_db, t, ContentProduction, ContentProduction.brief_id, post["brief_id"]
    )
    assert made is not None
    assert str(made.requested_by) == post["started_by"]
    await stop(test_db, t, ContentProduction, str(made.id))
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    master = await written(t, b)
    assert (await move_master(t, "marketer", master, "in_qa")).status_code == 200
    return post, master


async def test_a_post_written_ahead_is_finished_before_anyone_approves(
    t: Team, test_db: DbHandles
) -> None:
    post, master = await written_ahead(t, test_db)
    # The QA team still reads the main version: nothing is written from it yet.
    now = await shown(t, post)
    assert (now["stage"], now["master_status"]) == ("content_review", "in_qa")
    pictures = [await stored_image(t, test_db, 1080, 1080) for _ in range(3)]
    await stored_image(t, test_db, 1080, 1080, licensed=False)
    await qa_team_reads(t.maker, UUID(t.org), UUID(master["id"]))  # type: ignore[arg-type]
    async with tenant_session(system(t), test_db.app_maker) as s:
        await auto_posts.after_written(s, UUID(t.brand), UUID(post["calendar_entry_id"]))
    now = await shown(t, post)
    assert (now["stage"], now["brief_status"], now["master_status"]) == (
        "post_writing",
        "in_review",
        "in_qa",
    )
    asked = await production_of(
        test_db, t, AdaptationProduction, AdaptationProduction.master_content_id, master["id"]
    )
    assert asked is not None
    [target] = asked.targets
    # The AI picked the two pictures a carousel needs at least, only licensed ones.
    assert (target["channel"], target["format"]) == ("instagram", "carousel")
    assert len(target["asset_version_ids"]) == 2
    assert set(target["asset_version_ids"]) <= set(pictures)
    # The next post picked while this one is still being written starts with the picture
    # nobody uses yet, so a month picked together does not repeat one picture.
    async with tenant_session(system(t), test_db.app_maker) as s:
        row = await s.get(CalendarEntry, UUID(post["calendar_entry_id"]))
        assert row is not None
        again = await ahead.pick_pictures(s, row, None, datetime.now(UTC).date())
    [unused] = set(pictures) - set(target["asset_version_ids"])
    assert str(again[0]) == unused

    # Approving keeps its order: the main version waits for the brief's yes.
    assert problem(await move_master(t, "approver", master, "approved")) == (
        409,
        "brief_not_approved",
    )
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    # Whoever asked counts as the brief's writer, so someone else decides.
    assert (await move_brief(t, "marketer", b, "approved")).status_code == 403
    assert (await move_brief(t, "approver", b, "approved")).status_code == 200
    assert (await move_master(t, "approver", master, "approved")).status_code == 200
    # Approving went on from where the team was: no second production was asked.
    async with tenant_session(system(t), test_db.app_maker) as s:
        asked_again = list(
            await s.scalars(
                select(AdaptationProduction.id).where(
                    AdaptationProduction.master_content_id == UUID(master["id"])
                )
            )
        )
    assert asked_again == [asked.id]


async def test_a_post_not_written_ahead_still_waits_for_each_yes(
    t: Team, test_db: DbHandles
) -> None:
    e = await entry(t)
    post = await t.made("marketer", "POST", "/auto-posts", {"calendar_entry_id": e["id"]})
    assert (post["stage"], post["ahead"]) == ("brief_review", False)
    b = await t.made("viewer", "GET", f"/briefs/{post['brief_id']}", None)
    # Nobody writes the main version from a brief that waits for its yes.
    assert problem(await write(t, b)) == (409, "brief_not_approved")
    async with tenant_session(system(t), test_db.app_maker) as s:
        assert await auto_posts.after_written(s, UUID(t.brand), UUID(e["id"])) is None


async def test_with_no_picture_that_fits_a_person_picks(t: Team, test_db: DbHandles) -> None:
    post, master = await written_ahead(t, test_db)
    # One licensed picture, and one that is not cleared to use: too few for a carousel.
    await stored_image(t, test_db, 1080, 1080)
    await stored_image(t, test_db, 1080, 1080, licensed=False)
    await qa_team_reads(t.maker, UUID(t.org), UUID(master["id"]))  # type: ignore[arg-type]
    async with tenant_session(system(t), test_db.app_maker) as s:
        await auto_posts.after_written(s, UUID(t.brand), UUID(post["calendar_entry_id"]))
    now = await shown(t, post)
    assert (now["stage"], now["waiting"]) == ("post_to_write", auto_posts.NO_PICTURE_FITS)


async def test_the_qa_team_finishing_carries_an_ahead_post_on(t: Team, test_db: DbHandles) -> None:
    post, master = await written_ahead(t, test_db)
    for _ in range(2):
        await stored_image(t, test_db, 1080, 1080)
    await qa_team_reads(t.maker, UUID(t.org), UUID(master["id"]))  # type: ignore[arg-type]
    async with tenant_session(system(t), test_db.app_maker) as s:
        run = await s.scalar(select(QaTeamRun).where(QaTeamRun.version_id == UUID(master["id"])))
        assert run is not None
        assert run.status == "done"
        # The workflow's last step, as Temporal runs it after the last reviewer.
        await qa_team_steps._end(s, system(t), run)
        flag = await s.scalar(select(AutoPost.ahead).where(AutoPost.id == UUID(post["id"])))
        assert flag is True
    assert (await shown(t, post))["stage"] == "post_writing"
