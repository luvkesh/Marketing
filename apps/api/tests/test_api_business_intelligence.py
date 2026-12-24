from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from mos.audit.models import AuditEvent
from mos.brand import service as brand_svc
from mos.catalog.models import Product
from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from tests.conftest import DbHandles
from tests.helpers import add_member, auth, first_brand, make_client, new_org, new_sub, user_id_of

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.fixture
async def setup(client: AsyncClient) -> tuple[str, str, str]:
    owner = new_sub()
    org = await new_org(client, owner)
    brand = await first_brand(client, owner, org["id"])
    return owner, org["id"], f"/api/v1/orgs/{org['id']}/brands/{brand}"


async def test_profile_versioning(client: AsyncClient, setup: tuple[str, str, str]) -> None:
    owner, _, base = setup
    h = auth(owner)
    assert (await client.get(f"{base}/profile", headers=h)).json() is None
    v1 = {"industry": "Travel", "business_models": ["b2c"], "languages": ["en", "hi"]}
    assert (await client.put(f"{base}/profile", json=v1, headers=h)).json()["version"] == 1
    assert (await client.put(f"{base}/profile", json=v1, headers=h)).json()["version"] == 1
    v2 = {
        **v1,
        "industry": "Online travel",
        "seasonality": [{"period": "Oct-Nov", "effect": "peak"}],
    }
    assert (await client.put(f"{base}/profile", json=v2, headers=h)).json()["version"] == 2
    diff = (await client.get(f"{base}/profile/diff?from_version=1&to_version=2", headers=h)).json()
    assert set(diff["changes"]) == {"industry", "seasonality"}
    restored = (await client.post(f"{base}/profile/versions/1/restore", headers=h)).json()
    assert restored["version"] == 3
    assert restored["content"]["industry"] == "Travel"
    versions = (await client.get(f"{base}/profile/versions", headers=h)).json()
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert [v["is_current"] for v in versions] == [True, False, False]
    bad = await client.put(f"{base}/profile", json={"unexpected": 1}, headers=h)
    assert bad.status_code == 422


async def test_profile_save_keeps_fields_it_leaves_out(
    client: AsyncClient, setup: tuple[str, str, str]
) -> None:
    """The Company profile form does not show the website and Instagram name given at the
    start of setup: a save without them keeps them, and one that sends them changes them."""
    owner, _, base = setup
    h = auth(owner)
    start = {"website": "alpha.example", "instagram": "alpha.travels"}
    assert (await client.put(f"{base}/profile", json=start, headers=h)).status_code == 200
    saved = (await client.put(f"{base}/profile", json={"industry": "Travel"}, headers=h)).json()
    assert saved["version"] == 2
    assert (saved["content"]["website"], saved["content"]["instagram"]) == (
        "alpha.example",
        "alpha.travels",
    )
    assert saved["content"]["industry"] == "Travel"
    cleared = (
        await client.put(
            f"{base}/profile", json={"industry": "Travel", "instagram": None}, headers=h
        )
    ).json()
    assert (cleared["content"]["website"], cleared["content"]["instagram"]) == (
        "alpha.example",
        None,
    )


async def test_guidelines_confirmed_vs_proposed(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    h = auth(owner)
    brand_id = UUID(base.rsplit("/", 1)[1])
    r = await client.put(
        f"{base}/guidelines/tone_of_voice", json={"content": {"text": "Warm"}}, headers=h
    )
    assert r.status_code == 200
    assert r.json()["status"] == "confirmed"
    # The same words again make no new version; a section has a size limit.
    same = await client.put(
        f"{base}/guidelines/tone_of_voice", json={"content": {"text": "Warm"}}, headers=h
    )
    assert (same.json()["version"], same.json()["id"]) == (1, r.json()["id"])
    long = await client.put(
        f"{base}/guidelines/tone_of_voice", json={"content": {"text": "x" * 100_000}}, headers=h
    )
    assert long.status_code == 422
    assert (
        await client.put(f"{base}/guidelines/nonsense", json={"content": {}}, headers=h)
    ).status_code == 404

    agent = OrgContext(org_id=UUID(org_id), actor_type="agent", actor_id=None)
    async with tenant_session(agent, test_db.app_maker) as session:
        p1 = await brand_svc.propose_section(
            session,
            agent,
            brand_id,
            "tone_of_voice",
            {"text": "Playful"},
            rationale="website analysis",
            source_refs=["https://example.test/about"],
        )
        p2 = await brand_svc.propose_section(
            session,
            agent,
            brand_id,
            "positioning",
            {"text": "Cheapest"},
            rationale="guess",
            source_refs=[],
        )
    with pytest.raises(ProblemError, match="only a person"):
        async with tenant_session(agent, test_db.app_maker) as session:
            await brand_svc.decide_proposal(session, agent, brand_id, p1.id, accept=True)

    overview = (await client.get(f"{base}/guidelines", headers=h)).json()
    assert [g["content"]["text"] for g in overview["confirmed"]] == ["Warm"]
    assert {g["section"] for g in overview["pending_proposals"]} == {"tone_of_voice", "positioning"}
    assert "positioning" in overview["missing_sections"]

    ok = await client.post(
        f"{base}/guidelines/proposals/{p1.id}/decision", json={"accept": True}, headers=h
    )
    assert ok.json()["status"] == "confirmed"
    no = await client.post(
        f"{base}/guidelines/proposals/{p2.id}/decision", json={"accept": False}, headers=h
    )
    assert no.json()["status"] == "rejected"
    again = await client.post(
        f"{base}/guidelines/proposals/{p2.id}/decision", json={"accept": True}, headers=h
    )
    assert again.status_code == 409

    overview = (await client.get(f"{base}/guidelines", headers=h)).json()
    assert [g["content"]["text"] for g in overview["confirmed"]] == ["Playful"]
    assert overview["pending_proposals"] == []
    history = (await client.get(f"{base}/guidelines/tone_of_voice/history", headers=h)).json()
    assert [(g["version"], g["status"], g["is_current"]) for g in history] == [
        (2, "confirmed", True),
        (1, "confirmed", False),
    ]


async def test_claim_lifecycle(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    owner_id = await user_id_of(client, owner)
    marketer, _ = await add_member(test_db, UUID(org_id), owner_id, "marketer")
    approver, _ = await add_member(test_db, UUID(org_id), owner_id, "approver")

    claim = (
        await client.post(
            f"{base}/claims",
            json={"claim_text": "Lowest fares to Goa", "markets": ["IN"]},
            headers=auth(marketer),
        )
    ).json()
    cid = claim["id"]
    assert claim["status"] == "draft"
    early = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "approve"}, headers=auth(approver)
    )
    assert early.status_code == 409
    # Sent without evidence or the "none" tick, it would wait where nobody can edit it and
    # nobody can approve it, so it is not sent.
    no_evidence = await client.post(f"{base}/claims/{cid}/submit", headers=auth(marketer))
    assert no_evidence.status_code == 422
    assert no_evidence.json()["code"] == "evidence_required"
    await client.patch(
        f"{base}/claims/{cid}", json={"no_evidence_acknowledged": True}, headers=auth(marketer)
    )
    sent = await client.post(f"{base}/claims/{cid}/submit", headers=auth(marketer))
    assert sent.status_code == 200, sent.text
    forbidden = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "approve"}, headers=auth(marketer)
    )
    assert forbidden.status_code == 403
    locked = await client.patch(
        f"{base}/claims/{cid}", json={"claim_text": "x y z"}, headers=auth(marketer)
    )
    assert locked.status_code == 409
    await client.post(
        f"{base}/claims/{cid}/decision",
        json={"action": "reject", "note": "needs proof"},
        headers=auth(approver),
    )
    evidence = [{"kind": "internal_data", "ref": "fare-audit-2026-11.xlsx"}]
    await client.patch(f"{base}/claims/{cid}", json={"evidence": evidence}, headers=auth(marketer))
    await client.post(f"{base}/claims/{cid}/submit", headers=auth(marketer))
    approved = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "approve"}, headers=auth(approver)
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_by"] is not None


async def test_a_lone_writer_may_approve_their_own_statement_with_the_tick(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    """Rule 12 with ADR-030's one-person exception, as for posts: a writer approves their
    own statement only when nobody else who can see the brand may approve statements, only
    with the tick, and the history marks it. Rejecting one's own stays refused."""
    owner, org_id, base = setup
    h = auth(owner)
    made = await client.post(
        f"{base}/claims",
        json={"claim_text": "24x7 support", "no_evidence_acknowledged": True},
        headers=h,
    )
    cid = made.json()["id"]
    sent = await client.post(f"{base}/claims/{cid}/submit", headers=h)
    assert sent.status_code == 200
    assert (sent.json()["you_may_decide"], sent.json()["you_may_self_approve"]) == (False, True)
    rows = (await client.get(f"{base}/claims", headers=h)).json()
    assert (rows[0]["you_may_decide"], rows[0]["you_may_self_approve"]) == (False, True)
    # Without the tick, and any rejection, stay refused.
    for body in (
        {"action": "approve"},
        {"action": "reject"},
        {"action": "reject", "self_approve": True},
    ):
        own = await client.post(f"{base}/claims/{cid}/decision", json=body, headers=h)
        assert own.status_code == 403, own.text
        assert own.json()["code"] == "creator_cannot_approve"
        assert own.json()["detail"] == {"only_approver": True}
    assert (await client.get(f"{base}/claims", headers=h)).json()[0]["status"] == (
        "pending_approval"
    )
    done = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "approve", "self_approve": True}, headers=h
    )
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["self_approved"]) == ("approved", True)
    assert done.json()["you_may_self_approve"] is False
    async with tenant_session(
        OrgContext(UUID(org_id), "system", None), test_db.app_maker
    ) as session:
        data = await session.scalar(
            select(AuditEvent.data).where(
                AuditEvent.action == "claim.approve", AuditEvent.entity_id == UUID(cid)
            )
        )
    assert data is not None
    assert data["self_approved"] is True
    # Retiring keeps the mark: the decision was the writer's own.
    retired = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "retire"}, headers=h
    )
    assert (retired.json()["status"], retired.json()["self_approved"]) == ("retired", True)


async def test_a_statement_is_decided_by_someone_else_when_there_is_one(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    h = auth(owner)
    owner_id = await user_id_of(client, owner)
    made = await client.post(
        f"{base}/claims",
        json={"claim_text": "24x7 support", "no_evidence_acknowledged": True},
        headers=h,
    )
    cid = made.json()["id"]
    assert (await client.post(f"{base}/claims/{cid}/submit", headers=h)).status_code == 200

    # Someone who only sent it for approval is one of its writers too.
    admin, _ = await add_member(test_db, UUID(org_id), owner_id, "admin")
    other = await client.post(
        f"{base}/claims",
        json={"claim_text": "Free date change", "no_evidence_acknowledged": True},
        headers=h,
    )
    oid = other.json()["id"]
    assert (
        await client.post(f"{base}/claims/{oid}/submit", headers=auth(admin))
    ).status_code == 200
    sender = await client.post(
        f"{base}/claims/{oid}/decision", json={"action": "approve"}, headers=auth(admin)
    )
    assert (sender.status_code, sender.json()["code"]) == (403, "creator_cannot_approve")
    assert sender.json()["detail"] == {"only_approver": False}
    # With the tick while someone else may approve statements: they decide it.
    for token, claim in ((admin, oid), (owner, cid)):
        ticked = await client.post(
            f"{base}/claims/{claim}/decision",
            json={"action": "approve", "self_approve": True},
            headers=auth(token),
        )
        assert (ticked.status_code, ticked.json()["code"]) == (403, "other_approver_exists")

    # The list says who may decide each one, by the same rule, so a page shows no button
    # that would fail: the owner wrote both, the admin wrote neither but sent the second.
    async def may(token: str) -> dict[str, tuple[bool, bool]]:
        rows = (await client.get(f"{base}/claims", headers=auth(token))).json()
        return {r["id"]: (r["you_may_decide"], r["you_may_self_approve"]) for r in rows}

    assert await may(owner) == {cid: (False, False), oid: (False, False)}
    assert await may(admin) == {cid: (True, False), oid: (False, False)}
    marketer, _ = await add_member(test_db, UUID(org_id), owner_id, "marketer")
    assert await may(marketer) == {cid: (False, False), oid: (False, False)}

    # Another person decides it: not self-approved.
    decided = await client.post(
        f"{base}/claims/{cid}/decision", json={"action": "approve"}, headers=auth(admin)
    )
    assert (decided.status_code, decided.json()["status"]) == (200, "approved")
    assert decided.json()["self_approved"] is False


async def test_an_agent_never_approves_a_statement(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    made = await client.post(
        f"{base}/claims",
        json={"claim_text": "Best prices", "no_evidence_acknowledged": True},
        headers=auth(owner),
    )
    cid = UUID(made.json()["id"])
    await client.post(f"{base}/claims/{cid}/submit", headers=auth(owner))
    brand_id = UUID(base.rsplit("/", 1)[1])
    agent = OrgContext(UUID(org_id), "agent", None, permissions=frozenset({"claims.approve"}))
    async with tenant_session(agent, test_db.app_maker) as session:
        with pytest.raises(ProblemError) as refused:
            await brand_svc.transition_claim(
                session, agent, brand_id, cid, "approve", self_approve=True
            )
    assert refused.value.code == "human_confirmation_required"


async def test_claim_validity_dates_are_kept(
    client: AsyncClient, setup: tuple[str, str, str]
) -> None:
    owner, _, base = setup
    made = await client.post(
        f"{base}/claims",
        json={"claim_text": "Winter sale", "valid_from": "2027-01-01", "valid_to": "2027-01-31"},
        headers=auth(owner),
    )
    assert made.status_code == 201, made.text
    assert (made.json()["valid_from"], made.json()["valid_to"]) == ("2027-01-01", "2027-01-31")
    changed = await client.patch(
        f"{base}/claims/{made.json()['id']}", json={"valid_to": "2027-02-28"}, headers=auth(owner)
    )
    assert changed.status_code == 200, changed.text
    assert (changed.json()["valid_from"], changed.json()["valid_to"]) == (
        "2027-01-01",
        "2027-02-28",
    )
    # A statement cannot stop applying before it starts, made or edited.
    backwards = await client.post(
        f"{base}/claims",
        json={"claim_text": "Spring sale", "valid_from": "2027-05-01", "valid_to": "2027-01-01"},
        headers=auth(owner),
    )
    assert (backwards.status_code, backwards.json()["code"]) == (422, "invalid_period")
    edited = await client.patch(
        f"{base}/claims/{made.json()['id']}", json={"valid_to": "2026-12-01"}, headers=auth(owner)
    )
    assert (edited.status_code, edited.json()["code"]) == (422, "invalid_period")


async def test_products_margin_and_import(client: AsyncClient, setup: tuple[str, str, str]) -> None:
    owner, _, base = setup
    h = auth(owner)
    p = (
        await client.post(
            f"{base}/products",
            json={
                "sku": "GOA-3N",
                "name": "Goa 3 nights",
                "currency": "INR",
                "price_minor": 1899900,
                "unit_cost_minor": 1500000,
            },
            headers=h,
        )
    ).json()
    assert p["gross_margin"] == {"value_pct": "21.05", "status": "ok", "reason": None}
    dup = await client.post(
        f"{base}/products", json={"sku": "GOA-3N", "name": "x", "currency": "INR"}, headers=h
    )
    assert dup.status_code == 409

    bad_csv = "sku,name,price\nX1,Ok,10\nX2,Bad,1.234\n"
    r = await client.post(
        f"{base}/products/import", content=bad_csv, headers={**h, "Content-Type": "text/csv"}
    )
    assert r.status_code == 422
    assert r.json()["detail"][0]["line"] == 3
    assert len((await client.get(f"{base}/products", headers=h)).json()) == 1

    good_csv = (
        "sku,name,price,unit_cost,availability\n"
        "GOA-3N,Goa 3N updated,18999,,limited\n"
        "KER-5N,Kerala 5N,24999,,in_stock\n"
    )
    r = await client.post(
        f"{base}/products/import", content=good_csv, headers={**h, "Content-Type": "text/csv"}
    )
    assert r.json() == {"created": 1, "updated": 1, "errors": [], "archived_updated": 0}
    products = {p["sku"]: p for p in (await client.get(f"{base}/products", headers=h)).json()}
    assert products["GOA-3N"]["name"] == "Goa 3N updated"
    assert products["KER-5N"]["gross_margin"]["status"] == "unavailable"

    # An archived product named in a file is updated, stays archived, and the result says so.
    r = await client.patch(
        f"{base}/products/{products['KER-5N']['id']}", json={"status": "archived"}, headers=h
    )
    assert r.status_code == 200
    r = await client.post(
        f"{base}/products/import",
        content="sku,name,price\nKER-5N,Kerala 5N again,25999\n",
        headers={**h, "Content-Type": "text/csv"},
    )
    assert r.json() == {"created": 0, "updated": 1, "errors": [], "archived_updated": 1}
    kerala = next(
        p for p in (await client.get(f"{base}/products", headers=h)).json() if p["sku"] == "KER-5N"
    )
    assert (kerala["name"], kerala["status"]) == ("Kerala 5N again", "archived")


async def test_markets_competitors_audiences(
    client: AsyncClient, setup: tuple[str, str, str]
) -> None:
    owner, _, base = setup
    h = auth(owner)
    ok = await client.post(
        f"{base}/markets",
        json={"country": "IN", "currency": "INR", "languages": ["en-IN", "hi-IN"]},
        headers=h,
    )
    assert ok.status_code == 201
    assert (
        await client.post(
            f"{base}/markets", json={"country": "India", "currency": "INR"}, headers=h
        )
    ).status_code == 422
    again = {"country": "IN", "currency": "INR", "languages": ["en-IN"]}
    assert (await client.post(f"{base}/markets", json=again, headers=h)).status_code == 409
    comp = await client.post(
        f"{base}/competitors", json={"name": "RivalTrips", "domains": ["rival.example"]}, headers=h
    )
    assert comp.status_code == 201
    # The same name in other letter case is the same competitor.
    same = await client.post(f"{base}/competitors", json={"name": " rivaltrips "}, headers=h)
    assert same.status_code == 409
    assert same.json()["code"] == "conflict"
    other = await client.post(f"{base}/competitors", json={"name": "Rival Tours"}, headers=h)
    assert other.status_code == 201
    renamed = await client.put(
        f"{base}/competitors/{other.json()['id']}", json={"name": "RIVALTRIPS"}, headers=h
    )
    assert renamed.status_code == 409
    kept = await client.put(
        f"{base}/competitors/{comp.json()['id']}", json={"name": "Rivaltrips"}, headers=h
    )
    assert kept.status_code == 200
    # Websites are kept as domains, and something that is not one is refused (bug sweep).
    tidy = await client.post(
        f"{base}/competitors",
        json={"name": "Rival One", "domains": ["https://www.Rival.com/path", "rival.com"]},
        headers=h,
    )
    assert (tidy.status_code, tidy.json()["domains"]) == (201, ["rival.com"])
    bad = await client.post(
        f"{base}/competitors", json={"name": "Odd", "domains": ["not a domain!!"]}, headers=h
    )
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_domain")
    blocked = await client.post(
        f"{base}/audiences",
        json={"name": "Pilgrims", "definition": {"interests": ["Hindu temples"]}},
        headers=h,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "sensitive_attribute"
    good = await client.post(
        f"{base}/audiences",
        json={
            "name": "Weekend travellers",
            "definition": {"geographies": ["IN-MH"], "interests": ["short trips"]},
            "journey_stage": "consideration",
        },
        headers=h,
    )
    assert good.status_code == 201
    # Bug sweep (F12): a pasted wall of text is refused, not saved to stretch the page.
    for body in (
        {"name": "Long", "description": "x" * 2001},
        {"name": "Long", "definition": {"needs": ["x" * 1001]}},
        {"name": "Long", "definition": {"how_to_speak": "x" * 1001}},
        {"name": "Long", "definition": {"interests": ["trips"] * 51}},
    ):
        long = await client.post(f"{base}/audiences", json=body, headers=h)
        assert long.status_code == 422, body
    # A name that differs only in case or spaces is the same group.
    twin = await client.post(f"{base}/audiences", json={"name": "weekend Travellers "}, headers=h)
    assert (twin.status_code, twin.json()["code"]) == (409, "conflict")
    other = await client.post(f"{base}/audiences", json={"name": " Students "}, headers=h)
    assert (other.status_code, other.json()["name"]) == (201, "Students")
    renamed = await client.put(
        f"{base}/audiences/{other.json()['id']}", json={"name": "WEEKEND TRAVELLERS"}, headers=h
    )
    assert (renamed.status_code, renamed.json()["code"]) == (409, "conflict")
    same = await client.put(
        f"{base}/audiences/{good.json()['id']}", json={"name": "Weekend Travellers"}, headers=h
    )
    assert same.status_code == 200, same.text


async def test_cross_org_and_brand_scope(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    other = new_sub()
    other_org = await new_org(client, other)
    other_brand = await first_brand(client, other, other_org["id"])
    # Owner of org A addresses org B's brand through org A's URL: brand not found.
    r = await client.post(
        f"/api/v1/orgs/{org_id}/brands/{other_brand}/products",
        json={"sku": "S", "name": "n", "currency": "INR"},
        headers=auth(owner),
    )
    assert r.status_code == 404
    # The composite FK refuses a row that pairs org A with org B's brand, even below the API.
    ctx = OrgContext(org_id=UUID(org_id), actor_type="system", actor_id=None)
    with pytest.raises(IntegrityError):
        async with tenant_session(ctx, test_db.app_maker) as session:
            session.add(
                Product(
                    organization_id=UUID(org_id),
                    brand_id=UUID(other_brand),
                    sku="S",
                    name="n",
                    currency="INR",
                    availability="in_stock",
                    status="active",
                )
            )
            await session.flush()
    # A member scoped to brand 1 cannot read brand 2.
    owner_id = await user_id_of(client, owner)
    second = (
        await client.post(
            f"/api/v1/orgs/{org_id}/brands", json={"name": "Second"}, headers=auth(owner)
        )
    ).json()
    scoped, _ = await add_member(
        test_db, UUID(org_id), owner_id, "marketer", [UUID(base.rsplit("/", 1)[1])]
    )
    assert (await client.get(f"{base}/products", headers=auth(scoped))).status_code == 200
    blocked = await client.get(
        f"/api/v1/orgs/{org_id}/brands/{second['id']}/products", headers=auth(scoped)
    )
    assert blocked.status_code == 404


async def test_viewer_is_read_only(
    client: AsyncClient, setup: tuple[str, str, str], test_db: DbHandles
) -> None:
    owner, org_id, base = setup
    viewer, _ = await add_member(test_db, UUID(org_id), await user_id_of(client, owner), "viewer")
    h = auth(viewer)
    assert (await client.get(f"{base}/products", headers=h)).status_code == 200
    for method, path, body in [
        ("PUT", "/profile", {}),
        ("PUT", "/guidelines/values", {"content": {}}),
        ("POST", "/claims", {"claim_text": "abc"}),
        ("POST", "/products", {"sku": "a", "name": "b", "currency": "INR"}),
        ("POST", "/markets", {"country": "IN", "currency": "INR"}),
        ("POST", "/audiences", {"name": "x"}),
    ]:
        assert (
            await client.request(method, f"{base}{path}", json=body, headers=h)
        ).status_code == 403, path


async def test_saves_from_a_stale_form_are_refused(
    client: AsyncClient, setup: tuple[str, str, str]
) -> None:
    """Bug t3-1: profile, brand style and guideline saves made from a form loaded before
    someone else saved are refused (409 version_conflict) instead of undoing that save."""
    owner, _, base = setup
    h = auth(owner)
    # Company profile: both people loaded "none yet" (0); the second save is refused.
    first = await client.put(
        f"{base}/profile?expected_version=0", json={"industry": "Travel"}, headers=h
    )
    assert first.status_code == 200, first.text
    late = await client.put(
        f"{base}/profile?expected_version=0", json={"industry": "Hotels"}, headers=h
    )
    assert late.status_code == 409
    assert late.json()["code"] == "version_conflict"
    assert (await client.get(f"{base}/profile", headers=h)).json()["content"]["industry"] == (
        "Travel"
    )
    ok = await client.put(
        f"{base}/profile?expected_version=1", json={"industry": "Hotels"}, headers=h
    )
    assert ok.status_code == 200
    assert ok.json()["version"] == 2
    # Brand style: a new profile version, checked against the same number.
    style = {"tier": "premium"}
    stale = await client.put(f"{base}/style?expected_version=1", json=style, headers=h)
    assert stale.status_code == 409, stale.text
    fresh = await client.put(f"{base}/style?expected_version=2", json=style, headers=h)
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["profile_version"] == 3
    # A guideline section.
    url = f"{base}/guidelines/tone_of_voice"
    a = await client.put(f"{url}?expected_version=0", json={"content": {"text": "A"}}, headers=h)
    assert a.status_code == 200, a.text
    b = await client.put(f"{url}?expected_version=0", json={"content": {"text": "B"}}, headers=h)
    assert b.status_code == 409
    c = await client.put(
        f"{url}?expected_version={a.json()['version']}", json={"content": {"text": "C"}}, headers=h
    )
    assert c.status_code == 200, c.text
