"""The daily approval digest (backlog I.1.3): who it lists requests for, and its words."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.db import OrgContext, tenant_session
from mos.core.errors import ProblemError
from mos.governance import approvals
from mos.governance.gateway import Requester
from mos.governance.models import ActionRequest
from mos.iam.permissions import permissions_for
from mos.notices import digest
from tests.conftest import DbHandles
from tests.helpers import first_brand, make_client, new_org, new_sub, set_level, user_id_of
from tests.test_api_governance import Delegated, Org, publish, submit

NOW = datetime(2026, 12, 19, 3, 30, tzinfo=UTC)
ORG, BRAND = uuid4(), uuid4()
WEB = "https://app.example.test/"


def item(n: int, **fields: object) -> digest.Item:
    values: dict[str, object] = {
        "approval_id": UUID(int=n),
        "action_type": "content.publish",
        "excerpt": f"Post {n}",
        "estimated_cost_minor": None,
        "currency": None,
        "expires_at": NOW + timedelta(hours=30),
        "low_risk": True,
        **fields,
    }
    return digest.Item(**values)  # type: ignore[arg-type]


def test_excerpt_is_the_first_words_on_one_line() -> None:
    assert digest.excerpt({"text": "  Monsoon fares\n to Goa "}) == "Monsoon fares to Goa"
    assert digest.excerpt({"text": "body", "title": "Title first"}) == "Title first"
    long = digest.excerpt({"text": "word " * 40})
    assert long is not None
    assert (len(long), long[-1]) == (digest.EXCERPT, "…")
    assert digest.excerpt({"budget_minor": 5000, "text": "  "}) is None


def test_a_digest_lists_each_request_with_its_link() -> None:
    money = item(
        2,
        action_type="ads.budget_change",
        excerpt=None,
        estimated_cost_minor=250_000,
        currency="INR",
        expires_at=NOW + timedelta(minutes=59),
        low_risk=False,
    )
    made = digest.compose(
        "Aertrip", [item(1), money], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW
    )
    assert made.subject == "2 requests wait for your approval at Aertrip"
    assert made.approval_ids == (UUID(int=1), UUID(int=2))
    lines = made.text.splitlines()
    assert lines[3] == "1. Content publish, “Post 1”, 30 hours left"
    assert lines[4] == f"   https://app.example.test/a/{ORG}/{BRAND}/{UUID(int=1)}"
    assert lines[5] == "2. Ads budget change, about INR 2,500.00, less than an hour left"
    assert f"https://app.example.test/o/{ORG}/b/{BRAND}/approvals" in lines[-1]
    assert "approved together" not in made.text

    one = digest.compose("Aertrip", [item(1)], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)
    assert one.subject == "1 request waits for your approval at Aertrip"

    many = [item(n) for n in range(1, 14)]
    full = digest.compose("Aertrip", many, web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)
    assert "10. Content publish" in full.text
    assert "11. " not in full.text
    assert "And 3 more." in full.text
    assert "13 of them can be ticked there and approved together." in full.text
    assert len(full.approval_ids) == 13
    with pytest.raises(ValueError, match="nothing waits"):
        digest.compose("Aertrip", [], web_url=WEB, org_id=ORG, brand_id=BRAND, now=NOW)


@pytest.fixture
async def client(test_db: DbHandles) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db):
        yield c


@pytest.mark.integration
async def test_a_person_is_shown_only_what_they_may_decide(
    client: AsyncClient, test_db: DbHandles
) -> None:
    owner = new_sub()
    created = await new_org(client, owner)
    brand = UUID(await first_brand(client, owner, created["id"]))
    org = Org(owner, UUID(created["id"]), brand, await user_id_of(client, owner))
    ctx = org.ctx()
    async with tenant_session(ctx, test_db.app_maker) as session:
        await set_level(session, ctx, 3, department="organic_social")
    asked = await submit(
        test_db,
        org,
        publish(org, "d-1", payload={"text": "Diwali fares to Dubai"}),
        Requester("agent", "d6.channel_specialist@1"),
        delegations=Delegated("content.publish"),
    )
    assert asked.request.decision == "needs_approval"
    now = datetime.now(UTC)
    async with tenant_session(ctx, test_db.app_maker) as session:
        # The owner's own request: someone else decides it, so their digest leaves it out.
        mine = ActionRequest(
            organization_id=org.org_id,
            brand_id=brand,
            requester_type="user",
            requester_ref=str(org.owner_id),
            department="organic_social",
            action_type="content.publish",
            payload={"text": "Mine"},
            payload_hash="0" * 64,
            idempotency_key="mine-1",
            decision="needs_approval",
            policy_version="none",
        )
        session.add(mine)
        await session.flush()
        await approvals.open_for(session, ctx, mine)
        [found] = await digest.waiting_for(session, ctx, brand, now)
        assert (found.excerpt, found.low_risk) == ("Diwali fares to Dubai", True)
        # Past its 48 hours nothing waits.
        assert await digest.waiting_for(session, ctx, brand, now + timedelta(hours=49)) == []

        other = uuid4()
        approver = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="approver",
            permissions=permissions_for("approver"),
        )
        both = await digest.waiting_for(session, approver, brand, now)
        assert sorted(i.excerpt or "" for i in both) == ["Diwali fares to Dubai", "Mine"]
        viewer = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="viewer",
            permissions=permissions_for("viewer"),
        )
        assert await digest.waiting_for(session, viewer, brand, now) == []
        elsewhere = OrgContext(
            org_id=org.org_id,
            actor_type="user",
            actor_id=other,
            user_id=other,
            role="approver",
            permissions=permissions_for("approver"),
            brand_ids=frozenset({uuid4()}),
        )
        with pytest.raises(ProblemError) as hidden:
            await digest.waiting_for(session, elsewhere, brand, now)
        assert hidden.value.status == 404
