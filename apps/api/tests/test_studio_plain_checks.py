"""The Studio's checks in plain words (tester findings 2026-12-22): a check with nothing to
look at is recorded as not applied, findings quote text rather than ids, a suggested change
the version cannot hold is refused in words, the QA team checking again does not pile up
copies of one result, the rule checks' findings are fixed in a click, a failed AI review
that named nothing says why, and a new brief is due on its planned day."""

from collections.abc import AsyncIterator
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.creative import checks, draft_notes, qa
from mos.creative.licences import Shown
from mos.creative.models import MasterContent, QaReview
from mos.creative.production import problems_of
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_calendar import Team, problem, team
from tests.test_content_briefs import brief as new_brief
from tests.test_content_briefs import entry
from tests.test_master_content import approved_brief, move, written


def material(**fields: Any) -> checks.Material:
    return checks.Material(
        subject_type="channel_adaptation",
        texts=fields.pop("texts", [("text", "Cool hills")]),
        claim_ids=[],
        claim_texts={},
        unusable=[],
        **fields,
    )


def test_a_check_with_nothing_to_look_at_is_recorded_as_not_applied() -> None:
    ran = {c["check"]: c for c in checks.run(material()).checks}
    for key in (
        "assets_usable",
        "licences_valid",
        "text_contrast",
        "logo_present",
        "claims_usable",
        "figures_from_claims",  # r2 N12: "Cool hills" has no figure
    ):
        assert (ran[key]["outcome"], ran[key].get("applied")) == ("passed", False), key
    assert ran["prohibited_terms"].get("applied") is None  # it read the text
    assert ran["format_limits"]["outcome"] == "failed"  # no format: it still fails
    shown = {
        c["check"]: c for c in checks.run(material(licences=[Shown(0, "valid", None, None)])).checks
    }
    assert shown["licences_valid"].get("applied") is None
    priced = {c["check"]: c for c in checks.run(material(texts=[("text", "Save 40%")])).checks}
    assert priced["figures_from_claims"]["outcome"] == "failed"
    assert priced["figures_from_claims"].get("applied") is None


def test_findings_quote_the_statement_and_name_days_as_people_write_them() -> None:
    claim = uuid4()
    found = checks.run(
        checks.Material(
            subject_type="master_content",
            texts=[],
            claim_ids=[claim],
            claim_texts={claim: "No hidden fees"},
            unusable=[],
            allowed_claim_ids=frozenset(),
        )
    )
    usable = next(c for c in found.checks if c["check"] == "claims_usable")
    assert usable["findings"] == [
        {"field": "claim_ids[0]", "rule": "Claim not in the brief", "excerpt": "No hidden fees"}
    ]
    licences = checks.run(material(licences=[Shown(0, "expired", None, date(2026, 12, 31))]))
    rules = [
        f["rule"] for c in licences.checks for f in c["findings"] if c["check"] == "licences_valid"
    ]
    assert rules == ["The right to use it ends before the day it goes out (31 Dec 2026)"]


def test_a_failed_review_that_named_nothing_says_why() -> None:
    def failed(**check: Any) -> QaReview:
        return QaReview(checks=[{"outcome": "failed", "findings": [], **check}])

    low = problems_of(failed(verdict="pass", score=60, strictness="strict"))
    assert low == [
        "The content review scored it 60 out of 100; your AI team's work needs 85 to pass. "
        "It named nothing to fix: make it clearer and stronger"
    ]
    assert not any("asked to pass" in line for line in low)
    assert problems_of(failed(verdict="pass", score=0, strictness="strict")) == [
        "The review gave no score and named nothing to fix: ask the QA team again"
    ]
    assert problems_of(failed(verdict="reject"))[0].startswith("The review turned it down")
    assert problems_of(failed(verdict="revise"))[0].startswith("The review asked for changes")


def test_a_main_version_is_held_to_its_fields_limits() -> None:
    version = MasterContent()
    draft_notes.check_fits(version, {"headline": "Hills", "body": "x"})
    with pytest.raises(ProblemError) as long:
        draft_notes.check_fits(version, {"headline": "h" * 201})
    assert (long.value.code, long.value.detail) == (
        "field_too_long",
        {"field": "headline", "limit": 200, "length": 201},
    )
    with pytest.raises(ProblemError) as empty:
        draft_notes.check_fits(version, {"headline": "  "})
    assert empty.value.code == "field_empty"
    draft_notes.check_fits(version, {"cta": ""})  # a call to action may be empty


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.mark.integration
async def test_a_suggestion_the_headline_cannot_hold_is_refused_when_made(t: Team) -> None:
    master = await written(t, await approved_brief(t))
    assert (await move(t, "marketer", master, "in_qa")).status_code == 200
    body = {
        "subject_type": "master_content",
        "subject_id": master["id"],
        "field": "headline",
        "kind": "suggestion",
        "quote": "hills",
        "replacement": "x" * 3000,
    }
    r = await t.call("approver", "POST", "/draft-notes", body)
    assert problem(r) == (422, "field_too_long")
    assert r.json()["detail"] == {"field": "headline", "limit": 200, "length": 3021}
    emptied = {**body, "quote": master["headline"], "replacement": ""}
    assert problem(await t.call("approver", "POST", "/draft-notes", emptied)) == (
        422,
        "field_empty",
    )
    fine = await t.call("approver", "POST", "/draft-notes", {**body, "replacement": "mountains"})
    assert fine.status_code == 201, fine.text


@pytest.mark.integration
async def test_checking_again_keeps_one_review_of_the_same_result(
    t: Team, test_db: DbHandles
) -> None:
    master = await written(t, await approved_brief(t), body="Save 40% on hill station flights.")
    assert (await move(t, "marketer", master, "in_qa")).status_code == 200
    ctx = OrgContext(UUID(t.org), "system", None)

    async def count() -> int:
        async with tenant_session(ctx, test_db.app_maker) as s:
            n = await s.scalar(
                select(func.count(QaReview.id)).where(
                    QaReview.master_content_id == UUID(master["id"])
                )
            )
        return int(n or 0)

    assert await count() == 1
    async with tenant_session(ctx, test_db.app_maker) as s:
        again = await qa.review(
            s, ctx, UUID(t.brand), "master_content", UUID(master["id"]), rerun=True
        )
        assert again.outcome == "failed"
    assert await count() == 1  # the same result: no copy
    async with tenant_session(ctx, test_db.app_maker) as s:
        await qa.review(s, ctx, UUID(t.brand), "master_content", UUID(master["id"]))
    assert await count() == 2  # asked for outright, it is recorded


@pytest.mark.integration
async def test_what_the_rule_checks_found_becomes_notes_in_a_click(t: Team) -> None:
    master = await written(t, await approved_brief(t), body="Save 40% on hill station flights.")
    assert (await move(t, "marketer", master, "in_qa")).status_code == 200
    reviews = (
        await t.call(
            "viewer",
            "GET",
            f"/qa-reviews?subject_type=master_content&subject_id={master['id']}",
        )
    ).json()
    assert [(r["stage"], r["outcome"]) for r in reviews] == [("draft", "failed")]
    fixed = await t.call("approver", "POST", f"/qa-reviews/{reviews[0]['id']}/fixes", {})
    assert fixed.status_code == 201, fixed.text
    assert len(fixed.json()["note_ids"]) == 1
    noted = (
        await t.call(
            "viewer",
            "GET",
            f"/draft-notes?subject_type=master_content&subject_id={master['id']}",
        )
    ).json()
    [note] = noted["notes"]
    assert (note["kind"], note["field"], note["quote"]) == (
        "comment",
        "body",
        "Save 40% on hill station flights.",
    )
    assert note["body"] == "Figure not in the claims this content names"


@pytest.mark.integration
async def test_a_new_brief_is_due_on_its_planned_day(t: Team) -> None:
    e = await entry(t)  # planned for 2027-01-05 in the brand's time zone
    r = await new_brief(t, calendar_entry_id=e["id"])
    assert r.status_code == 201, r.text
    assert r.json()["due_on"] == "2027-01-05"
