"""Settings changed in the chat (owner, 2026-12-29: the assistant should "modify settings"):
an AI permission level for this brand, and pausing the AI or starting it again. They run as
the person, through the same governance functions as the AI permissions and Pause switches
pages, with the same rule for the second sign-in step: giving the AI more room (raising a
level, starting it again) needs a recent sign-in with the second factor, and until then the
change is rolled back and the request keeps waiting for Confirm."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient, Response

from mos.assistant import actions, executors
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import auth, make_client
from tests.test_assistant import permissions_for
from tests.test_assistant_actions import proposed
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


async def confirm(t: Team, reply_id: str, *, mfa: bool) -> Response:
    return await t.client.post(
        f"{t.base}/assistant/messages/{reply_id}/proposals/0/confirm",
        headers=auth(t.subs["owner"], mfa=mfa),
    )


async def org_get(t: Team, path: str) -> Any:
    r = await t.client.get(f"/api/v1/orgs/{t.org}{path}", headers=auth(t.subs["owner"]))
    assert r.status_code == 200, r.text
    return r.json()


async def levels(t: Team) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (await org_get(t, "/governance/autonomy"))["settings"]
    return [s for s in found if s["brand_id"] == t.brand and s["action_type"] == "content.publish"]


async def pauses(t: Team) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (await org_get(t, "/governance/pauses"))["pauses"]
    return [p for p in found if p["brand_id"] == t.brand and p["scope_type"] == "brand"]


def test_settings_are_offered_only_to_the_version_that_knows_them_and_to_who_may_change_them() -> (
    None
):
    owner = permissions_for("owner")
    assert {"autonomy.set", "pause.set"} <= {a.key for a in actions.offered(owner, 3)}
    assert not {"autonomy.set", "pause.set"} & {a.key for a in actions.offered(owner, 2)}
    marketer = {a.key for a in actions.offered(permissions_for("marketer"), 3)}
    assert not {"autonomy.set", "pause.set"} & marketer
    assert set(executors.SETTINGS) == {k for k, a in actions.ACTIONS.items() if a.settings}
    dropped = actions.check(
        "autonomy.set",
        [("level", "3"), ("action_type", "content.publish")],
        permissions_for("marketer"),
    )
    assert dropped.dropped is not None
    assert dropped.dropped["reason"] == "permission_missing"
    both = actions.check(
        "autonomy.set",
        [("level", "3"), ("action_type", "content.publish"), ("department", "community")],
        owner,
    )
    assert both.dropped is not None
    assert both.dropped["reason"] == "invalid_arguments"
    made = actions.check(
        "autonomy.set", [("level", "3"), ("action_type", "content.publish")], owner
    )
    assert made.proposal is not None
    assert made.proposal["summary"] == (
        "Set the AI permission for the action content.publish in this brand to level 3, "
        "\u201cAsk first\u201d."
    )


async def test_raising_a_level_asks_for_the_sign_in_code_and_lowering_does_not(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    raise_it = await proposed(
        t, test_db, "owner", "autonomy.set", [("level", "3"), ("action_type", "content.publish")]
    )
    refused = await confirm(t, raise_it, mfa=False)
    assert refused.status_code == 401, refused.text
    assert refused.json()["code"] == "insufficient_user_authentication"
    assert await levels(t) == []  # rolled back
    done = await confirm(t, raise_it, mfa=True)
    assert done.status_code == 200, done.text
    (proposal,) = done.json()["proposals"]
    assert proposal["status"] == "confirmed", proposal
    assert proposal["result_text"].startswith("Saved: level 3, \u201cAsk first\u201d.")
    (setting,) = await levels(t)
    assert (setting["level"], setting["reason"]) == (3, executors.FROM_CHAT)

    lower = await proposed(
        t, test_db, "owner", "autonomy.set", [("level", "2"), ("action_type", "content.publish")]
    )
    lowered = await confirm(t, lower, mfa=False)
    assert lowered.status_code == 200, lowered.text
    assert lowered.json()["proposals"][0]["status"] == "confirmed"
    (setting,) = await levels(t)
    assert setting["level"] == 2


async def test_pausing_needs_no_code_and_starting_again_does(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    nothing = await proposed(
        t, test_db, "owner", "pause.set", [("scope", "brand"), ("paused", "false")]
    )
    failed = await confirm(t, nothing, mfa=True)
    assert failed.status_code == 200, failed.text
    assert (failed.json()["proposals"][0]["status"], failed.json()["proposals"][0]["failure"]) == (
        "failed",
        "not_paused",
    )

    stop = await proposed(
        t, test_db, "owner", "pause.set", [("scope", "brand"), ("paused", "true")]
    )
    paused = await confirm(t, stop, mfa=False)
    assert paused.status_code == 200, paused.text
    assert paused.json()["proposals"][0]["result_text"] == (
        "The AI's outside actions are paused for this brand."
    )
    (switch,) = await pauses(t)
    assert switch["reason"] == executors.PAUSED_FROM_CHAT

    start = await proposed(
        t, test_db, "owner", "pause.set", [("scope", "brand"), ("paused", "false")]
    )
    refused = await confirm(t, start, mfa=False)
    assert refused.status_code == 401, refused.text
    assert len(await pauses(t)) == 1  # still paused
    done = await confirm(t, start, mfa=True)
    assert done.status_code == 200, done.text
    assert done.json()["proposals"][0]["status"] == "confirmed"
    assert await pauses(t) == []
