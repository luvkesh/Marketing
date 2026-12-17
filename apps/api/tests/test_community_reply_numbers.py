"""A posted reply's numbers (backlog 6.8.5): read by the account's sync, stored by
measurement, and each names its source; what the platform does not report is unavailable."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import DbHandles
from tests.test_calendar import Team, team
from tests.test_community_external import approve, client, connect, drafted, found

pytestmark = pytest.mark.integration
__all__ = ["client"]


@pytest.fixture
async def t(client: AsyncClient, test_db: DbHandles) -> Team:
    return await team(client, test_db)


async def posted(t: Team, channel: str) -> tuple[dict[str, Any], str]:
    ref = await connect(t, channel)
    thread, *_ = await found(t, channel)
    made = (await approve(t, await drafted(t, thread))).json()
    done = await t.made("owner", "POST", f"/external-replies/{made['id']}/post", None)
    assert done["status"] == "posted", done
    return done, ref


async def sync(t: Team, ref: str) -> dict[str, Any]:
    accounts = (await t.call("owner", "GET", "/integrations")).json()
    (account,) = [a for a in accounts if a["account_ref"] == ref]
    today = datetime.now(UTC).date()
    window = {
        "resource": "reply_metrics",
        "window_start": str(today - timedelta(days=1)),
        "window_end": str(today),
    }
    return await t.made("owner", "POST", f"/integrations/{account['id']}/sync", window)


async def test_a_replys_numbers_name_their_source(t: Team) -> None:
    reply, ref = await posted(t, "reddit")
    before = await t.made("viewer", "GET", f"/external-replies/{reply['id']}/numbers", None)
    assert {v["classification"] for v in before["values"]} == {"unavailable"}
    synced = await sync(t, ref)
    assert synced["written"] == 2
    numbers = await t.made("viewer", "GET", f"/external-replies/{reply['id']}/numbers", None)
    by_key = {v["kpi"]: v for v in numbers["values"]}
    assert set(by_key) == {"reply_score", "reply_answers"}
    assert all(v["classification"] == "measured" for v in by_key.values())
    assert by_key["reply_score"]["value"] is not None
    assert numbers["source"]["connector"] == "simulated_reddit"
    assert numbers["source"]["data_realm"] == "demo"
    assert numbers["runs"]
    assert all(o["entity_id"] == reply["external_id"] for o in numbers["observations"])


async def test_what_discord_does_not_report_is_unavailable(t: Team) -> None:
    reply, ref = await posted(t, "discord")
    await sync(t, ref)
    numbers = await t.made("viewer", "GET", f"/external-replies/{reply['id']}/numbers", None)
    by_key = {v["kpi"]: v for v in numbers["values"]}
    assert by_key["reply_score"]["classification"] == "measured"
    assert by_key["reply_answers"]["classification"] == "unavailable"
    assert by_key["reply_answers"]["value"] is None
    assert "does not report reply_answers" in by_key["reply_answers"]["reason"]


async def test_a_reply_a_person_posted_has_no_numbers_read_here(t: Team) -> None:
    thread, *_ = await found(t, "stackexchange", ai_replies_allowed=False)
    made = (await approve(t, await drafted(t, thread))).json()
    link = "https://travel.stackexchange.com/a/42"
    await t.made("marketer", "POST", f"/external-replies/{made['id']}/posted", {"url": link})
    numbers = await t.made("viewer", "GET", f"/external-replies/{made['id']}/numbers", None)
    assert {v["classification"] for v in numbers["values"]} == {"unavailable"}
    assert numbers["source"] is None
