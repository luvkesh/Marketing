"""Site changes (backlog 6.1.2, 6.1.3): a versioned draft of one page, kept with the page as
it was, refused in a protected zone before anything reaches the Action Gateway, checked
when sent for review, decided by someone other than its writer, and never edited."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from mos.audit.models import AuditEvent
from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance.models import ActionRequest
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, problem, team
from tests.test_publications import connect

pytestmark = pytest.mark.integration

META = "Meet the people who plan your trips, and how we help families travel across India."


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


@pytest.fixture
async def site(t: Team) -> dict[str, Any]:
    account = await connect(t, "simulated_wordpress", f"wp-{uuid4().hex[:8]}")
    body = {"name": "Main site", "integration_account_id": account["id"]}
    return await t.made("owner", "POST", "/sites", body)


async def page_at(t: Team, site: dict[str, Any], path: str) -> dict[str, Any]:
    r = await t.call("viewer", "GET", f"/sites/{site['id']}/pages")
    assert r.status_code == 200, r.text
    pages: list[dict[str, Any]] = r.json()
    return next(p for p in pages if p["path"] == path)


async def draft(t: Team, site: dict[str, Any], who: str = "marketer", **body: Any) -> Any:
    return await t.call(who, "POST", f"/sites/{site['id']}/changes", body)


async def drafted(t: Team, site: dict[str, Any], who: str = "marketer", **body: Any) -> Any:
    r = await draft(t, site, who, **body)
    assert r.status_code == 201, r.text
    return r.json()


async def act(
    t: Team, site: dict[str, Any], who: str, change: dict[str, Any], step: str, body: Any = None
) -> Any:
    return await t.call(who, "POST", f"/sites/{site['id']}/changes/{change['id']}/{step}", body)


async def gateway_requests(t: Team, test_db: DbHandles) -> int:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        count = await session.scalar(
            select(func.count())
            .select_from(ActionRequest)
            .where(ActionRequest.action_type.like("website.%"))
        )
        return int(count or 0)


async def audit_actions(t: Team, test_db: DbHandles) -> list[str]:
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as session:
        rows = await session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.action.like("website.change%"))
            .order_by(AuditEvent.seq)
        )
        return list(rows)


async def test_an_update_keeps_the_page_as_it_was_and_is_decided_by_another_person(
    t: Team, site: dict[str, Any], test_db: DbHandles
) -> None:
    about = await page_at(t, site, "/about")
    change = await drafted(
        t, site, page_ref=about["ref"], fields={"title": "About our team", "meta_description": META}
    )
    assert (change["kind"], change["status"], change["path"]) == ("update", "draft", "/about")
    assert change["page_kind"] == "page"
    assert change["before"]["fields"]["title"] == "About us"
    assert change["before"]["version"] == about["version"] == change["before_version"]
    assert change["before"]["url"] == f"{site['base_url']}/about"
    # The page's other fields are kept; only what was given changes.
    assert change["fields"]["title"] == "About our team"
    assert change["fields"]["body"] == change["before"]["fields"]["body"]
    assert change["qa"] is None

    submitted = (await act(t, site, "marketer", change, "submit")).json()
    assert submitted["status"] == "in_review"
    assert submitted["qa"]["outcome"] == "passed"
    assert submitted["qa"]["stage"] == "draft"
    assert {c["check"] for c in submitted["qa"]["checks"]} >= {"html_allowed", "prohibited_terms"}
    again = await act(t, site, "marketer", change, "submit")
    assert problem(again) == (409, "not_a_draft")
    # The marketer cannot approve; the approver can, and did not write it.
    yes = {"decision": "approved"}
    assert (await act(t, site, "marketer", change, "decision", yes)).status_code == 403
    approved = (await act(t, site, "approver", change, "decision", yes)).json()
    assert approved["status"] == "approved"
    assert approved["decided_by"] != approved["created_by"]

    listed = await t.call("viewer", "GET", f"/sites/{site['id']}/changes")
    assert [c["id"] for c in listed.json()] == [change["id"]]
    shown = await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{change['id']}", None)
    assert shown["status"] == "approved"
    # Nothing went to the Action Gateway: drafting and deciding change nothing on the site.
    assert await gateway_requests(t, test_db) == 0
    assert await audit_actions(t, test_db) == [
        "website.change_drafted",
        "website.change_checks_passed",
        "website.change_submitted",
        "website.change_approved",
    ]


async def test_protected_pages_are_refused_before_the_gateway(
    t: Team, site: dict[str, Any], test_db: DbHandles
) -> None:
    for path in ("/cart", "/checkout", "/my-account", "/refund-policy"):
        page = await page_at(t, site, path)
        r = await draft(t, site, page_ref=page["ref"], fields={"title": "Changed"})
        assert problem(r) == (409, "protected_zone"), path
        assert r.json()["detail"]["zone"]["source"] == "default"
    new_checkout = await draft(t, site, page_kind="page", slug="checkout", fields={"title": "x"})
    assert problem(new_checkout) == (409, "protected_zone")
    theme = await draft(t, site, page_kind="theme", slug="dark", fields={"title": "x"})
    assert problem(theme) == (409, "protected_zone")
    plugin = await draft(t, site, page_kind="plugin", slug="seo", fields={"title": "x"})
    assert plugin.json()["detail"]["zone"]["source"] == "platform"

    # A zone the brand adds protects from then on, drafts already written included.
    about = await page_at(t, site, "/about")
    change = await drafted(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    zone = {"kind": "path", "pattern": "/about", "reason": "Legal reviews this page."}
    made = await t.client.post(
        f"{t.base}/sites/{site['id']}/zones", json=zone, headers=auth(t.subs["owner"], mfa=True)
    )
    assert made.status_code == 201, made.text
    assert problem(await draft(t, site, page_ref=about["ref"], fields={"title": "x"})) == (
        409,
        "protected_zone",
    )
    assert problem(await act(t, site, "marketer", change, "submit")) == (409, "protected_zone")
    assert await gateway_requests(t, test_db) == 0


async def test_a_new_page_gets_the_cms_address_for_its_kind(t: Team, site: dict[str, Any]) -> None:
    fields = {"title": "Monsoon offers", "body": "<p>Hill stations</p>", "meta_description": META}
    change = await drafted(t, site, page_kind="post", slug="monsoon-offers", fields=fields)
    assert (change["kind"], change["path"], change["slug"]) == (
        "new",
        "/blog/monsoon-offers",
        "monsoon-offers",
    )
    assert change["before"] is None
    assert change["page_ref"] is None
    taken = await draft(t, site, page_kind="post", slug="monsoon-getaways", fields=fields)
    assert problem(taken) == (409, "page_exists")
    for slug in ("Monsoon Offers", "a--b", "-x", "x" * 101):
        assert problem(await draft(t, site, page_kind="post", slug=slug, fields=fields)) == (
            422,
            "validation_failed",
        ), slug
    unknown = await draft(t, site, page_kind="landing", slug="goa", fields=fields)
    assert problem(unknown) == (422, "kind_not_writable")
    untitled = await draft(t, site, page_kind="post", slug="goa", fields={"body": "<p>x</p>"})
    assert problem(untitled) == (422, "validation_failed")
    neither = await draft(t, site, fields=fields)
    assert problem(neither) == (422, "validation_failed")
    extra = await draft(t, site, page_kind="post", slug="goa", fields={**fields, "script": "x"})
    assert problem(extra) == (422, "validation_failed")


async def test_a_newer_draft_supersedes_the_open_one(t: Team, site: dict[str, Any]) -> None:
    about = await page_at(t, site, "/about")
    same = await draft(t, site, page_ref=about["ref"], fields={"title": "About us"})
    assert problem(same) == (422, "nothing_changed")
    first = await drafted(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    # A blank field keeps the page's value: a draft of only blanks changes nothing, and
    # leaves the person's open draft as it was (it used to replace it).
    blank = await draft(t, site, page_ref=about["ref"], fields={"title": "  "})
    assert problem(blank) == (422, "nothing_changed")
    kept = await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{first['id']}", None)
    assert kept["status"] == "draft"
    second = await drafted(t, site, page_ref=about["ref"], fields={"title": "Our team"})
    older = await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{first['id']}", None)
    assert older["status"] == "superseded"
    assert older["superseded_by_id"] == second["id"]
    # An approved change is superseded too, never edited.
    await act(t, site, "marketer", second, "submit")
    await act(t, site, "approver", second, "decision", {"decision": "approved"})
    third = await drafted(t, site, page_ref=about["ref"], fields={"title": "The team"})
    approved = await t.made("viewer", "GET", f"/sites/{site['id']}/changes/{second['id']}", None)
    assert (approved["status"], approved["superseded_by_id"]) == ("superseded", third["id"])
    drafts = await t.call("viewer", "GET", f"/sites/{site['id']}/changes?status=draft")
    assert [c["id"] for c in drafts.json()] == [third["id"]]


async def test_failed_checks_block_approval_and_a_rejection_says_why(
    t: Team, site: dict[str, Any]
) -> None:
    body = '<p>Book now</p><script>steal()</script><img src="/a.jpg">'
    change = await drafted(
        t, site, "owner", page_kind="post", slug="book", fields={"title": "Book", "body": body}
    )
    checked = (await act(t, site, "owner", change, "submit")).json()
    assert checked["status"] == "in_review"
    assert checked["qa"]["outcome"] == "failed"
    failed = {c["check"] for c in checked["qa"]["checks"] if c["outcome"] == "failed"}
    assert failed == {"html_allowed", "images_alt"}
    yes = {"decision": "approved"}
    # Its writer cannot decide it, whatever their role.
    assert problem(await act(t, site, "owner", change, "decision", yes)) == (
        403,
        "creator_cannot_review",
    )
    assert problem(await act(t, site, "approver", change, "decision", yes)) == (
        409,
        "qa_not_passed",
    )
    no = {"decision": "rejected"}
    assert problem(await act(t, site, "approver", change, "decision", no)) == (
        422,
        "validation_failed",
    )
    rejected = (
        await act(t, site, "approver", change, "decision", {**no, "note": "Remove the script."})
    ).json()
    assert (rejected["status"], rejected["decision_note"]) == ("rejected", "Remove the script.")
    assert problem(await act(t, site, "approver", change, "decision", yes)) == (
        409,
        "not_in_review",
    )


async def test_roles_sites_and_organizations(
    t: Team, site: dict[str, Any], client: AsyncClient, test_db: DbHandles
) -> None:
    about = await page_at(t, site, "/about")
    viewer = await draft(t, site, "viewer", page_ref=about["ref"], fields={"title": "x"})
    assert viewer.status_code == 403
    assisted = await t.made("owner", "POST", "/sites", {"name": "Blog", "base_url": "blog.example"})
    r = await draft(t, assisted, page_kind="post", slug="x", fields={"title": "x"})
    assert problem(r) == (409, "assisted_site")
    missing = await draft(t, site, page_ref="no-such-page", fields={"title": "x"})
    assert problem(missing) == (404, "page_not_found")
    change = await drafted(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    other_site = await t.call("viewer", "GET", f"/sites/{assisted['id']}/changes/{change['id']}")
    assert problem(other_site) == (404, "not_found")
    other = await team(client, test_db)
    theirs = await other.call("owner", "GET", f"/sites/{site['id']}/changes")
    assert problem(theirs) == (404, "not_found")


async def test_a_change_is_never_edited(t: Team, site: dict[str, Any], test_db: DbHandles) -> None:
    about = await page_at(t, site, "/about")
    change = await drafted(t, site, page_ref=about["ref"], fields={"title": "About our team"})
    await act(t, site, "marketer", change, "submit")
    await act(t, site, "approver", change, "decision", {"decision": "approved"})
    ctx = OrgContext(UUID(t.org), "system", None)
    for statement in (
        'UPDATE site_change SET fields = \'{"title": "Sneaky"}\' WHERE id = :id',
        "UPDATE site_change SET before_version = '9' WHERE id = :id",
        "UPDATE site_change SET status = 'in_review' WHERE id = :id",
        "UPDATE site_change SET decision_note = 'later' WHERE id = :id",
    ):
        with pytest.raises(DBAPIError, match=r"never edited|cannot go from|keeps its decision"):
            async with tenant_session(ctx, test_db.app_maker) as session:
                await session.execute(text(statement), {"id": change["id"]})
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(ctx, test_db.app_maker) as session:
            await session.execute(
                text("DELETE FROM site_change WHERE id = :id"), {"id": change["id"]}
            )
