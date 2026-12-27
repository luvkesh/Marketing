"""When an approval closes, and who hears of it (findings t1-04, t3-02, t3-05): one for a
scheduled post stays open until the post's time when that is beyond 48 hours; one for a
WhatsApp reply closes with the 24-hour window if that comes first; a closed approval clears
the approvers' "waiting" alerts, and one that ran out tells the person who asked."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient

from mos.core.db import OrgContext, tenant_session
from mos.core.storage import S3ObjectStore
from mos.governance import approvals
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_calendar import Team, team
from tests.test_publications import approved_adaptation, connect
from tests.test_publish_engine import (
    ask_approval_for_posts,
    attempt,
    decide,
    pending,
    scheduled,
)
from tests.test_whatsapp_inbox import body, inbox_of, read, send

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def _scheduled_at(t: Team, test_db: DbHandles, when: datetime) -> dict[str, Any]:
    a = await approved_adaptation(t, test_db)
    account = await connect(t, "simulated_instagram", f"ig-{uuid4().hex[:8]}")
    payload = {
        "adaptation_id": a["id"],
        "integration_account_id": account["id"],
        "scheduled_at": when.isoformat(),
        "idempotency_key": f"pub-{uuid4()}",
    }
    return await t.made("marketer", "POST", "/publications", payload)


async def _alerts(t: Team, client: AsyncClient, who: str) -> list[dict[str, Any]]:
    r = await client.get(f"/api/v1/orgs/{t.org}/alerts", headers=auth(t.subs[who]))
    assert r.status_code == 200, r.text
    return sorted(r.json()["alerts"], key=lambda a: (a["created_at"], a["id"]))


async def test_a_post_days_away_keeps_its_approval_open_until_its_time(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    await ask_approval_for_posts(t, client)
    due = (datetime.now(UTC) + timedelta(days=6)).replace(microsecond=0)
    pub = await _scheduled_at(t, test_db, due)
    (approval,) = await pending(t, test_db, pub)
    assert approval.expires_at == due
    # Three days on, it is still waiting for a decision, not held.
    res = await attempt(t, test_db, s3_store, pub, now=datetime.now(UTC) + timedelta(days=3))
    assert res.status == "awaiting_approval"
    listed = (await t.call("approver", "GET", "/approvals?status=pending")).json()
    assert [datetime.fromisoformat(a["expires_at"]) for a in listed] == [due]

    # A post due soon keeps the usual 48 hours.
    before = datetime.now(UTC)
    soon = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}")
    (short,) = await pending(t, test_db, soon)
    assert before + approvals.APPROVAL_TTL <= short.expires_at
    assert short.expires_at <= datetime.now(UTC) + approvals.APPROVAL_TTL


async def test_an_expired_approval_clears_the_alerts_and_tells_the_asker(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    await ask_approval_for_posts(t, client)
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}")
    (approval,) = await pending(t, test_db, pub)
    waiting = [a for a in await _alerts(t, client, "approver") if a["kind"] == "approval_waiting"]
    assert [a["read_at"] for a in waiting] == [None]

    later = datetime.now(UTC) + timedelta(hours=49)
    ctx = OrgContext(UUID(t.org), "system", None)
    async with tenant_session(ctx, test_db.app_maker) as s:
        await approvals.expire(s, ctx, approval.id, now=later)
    # The approver's bell no longer says it waits.
    (cleared,) = [a for a in await _alerts(t, client, "approver") if a["id"] == waiting[0]["id"]]
    assert cleared["read_at"] is not None
    owner = [a for a in await _alerts(t, client, "owner") if a["kind"] == "approval_waiting"]
    assert owner
    assert all(a["read_at"] is not None for a in owner)
    # The person who scheduled it is told it was held.
    told = [
        a
        for a in await _alerts(t, client, "marketer")
        if a["title"] == "Nobody approved it in time"
    ]
    assert len(told) == 1
    assert told[0]["read_at"] is None
    assert told[0]["body"].startswith("Your post was held")
    assert told[0]["link_path"] == f"/o/{t.org}/b/{t.brand}/approvals?status=expired"
    held = await attempt(t, test_db, s3_store, pub, now=later)
    assert held.status == "held"

    # A decision clears them too, and tells nobody that it ran out.
    pub = await scheduled(t, test_db, f"ig-{uuid4().hex[:8]}")
    await decide(t, test_db, pub, "approve")
    unread = [
        a
        for a in await _alerts(t, client, "approver")
        if a["kind"] == "approval_waiting" and a["read_at"] is None
    ]
    assert unread == []
    told = [
        a
        for a in await _alerts(t, client, "marketer")
        if a["title"] == "Nobody approved it in time"
    ]
    assert len(told) == 1


async def test_a_whatsapp_reply_approval_closes_with_the_24_hour_window(
    t: Team, test_db: DbHandles, s3_store: S3ObjectStore, client: AsyncClient
) -> None:
    rules = [
        {
            "id": "all-replies",
            "description": "Every WhatsApp reply needs a second look",
            "scope": {"action_types": ["whatsapp.reply"]},
            "when": {"kind": "number_above", "path": "not_there", "value": 0},
            "effect": "require_approval",
        }
    ]
    r = await client.put(
        f"/api/v1/orgs/{t.org}/governance/policies",
        json={"rules": rules},
        headers=auth(t.subs["owner"], mfa=True),
    )
    assert r.status_code == 201, r.text
    account = await connect(t, "simulated_whatsapp", f"waba-{uuid4().hex[:8]}")
    await read(t, account)
    question = (await inbox_of(t))["Do you have fares to Shimla this weekend?"]
    closes = datetime.fromisoformat(question["window_closes_at"])
    # The customer wrote less than a day ago: the window closes before 48 hours pass.
    assert closes < datetime.now(UTC) + approvals.APPROVAL_TTL
    held = await t.made(
        "marketer", "POST", f"/comments/{question['id']}/replies", body("We do, from Delhi.")
    )
    assert await send(t, test_db, s3_store, held["id"]) == "awaiting_approval"
    (waiting,) = (await t.call("approver", "GET", "/approvals?status=pending")).json()
    assert datetime.fromisoformat(waiting["expires_at"]) == closes
    assert datetime.fromisoformat(waiting["action_request"]["target_ref"]["send_by"]) == closes
