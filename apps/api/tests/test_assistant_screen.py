"""Chief Mo sees the person's screen and points at it (owner, 2026-12-29: "creating
highlights, pointers or markings on the screen ... it should be able to see what the user is
doing, his current screen"). A message carries the outline of the page (headings, buttons,
links, tabs, field labels; never what is typed) and the last pages of the tab; an assistant
that reads ``assistant.turn_request@2`` gets them, and its reply may name one element, which
code copies from the outline or drops."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
import yaml
from httpx import AsyncClient

from mos.agents import registry
from mos.agents.definition import AgentDefinition
from mos.assistant import api as assistant
from mos.core.db import tenant_session
from mos.core.storage import S3ObjectStore
from mos.orchestration import agent_tasks, assistant_turn
from tests.conftest import DbHandles
from tests.helpers import make_client
from tests.test_assistant import Scripted, services
from tests.test_assistant_actions import system
from tests.test_calendar import Team, team

pytestmark = pytest.mark.integration

SCREEN = [
    {"ref": "s1", "kind": "heading", "text": "Budgets"},
    {"ref": "s2", "kind": "button", "text": "New budget"},
    {"ref": "s3", "kind": "field", "text": "Monthly limit"},
]


@pytest.fixture
async def client(test_db: DbHandles, s3_store: S3ObjectStore) -> AsyncIterator[AsyncClient]:
    async for c in make_client(test_db, store=s3_store):
        yield c


@pytest.fixture
def sees_the_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The assistant as its next version will read and answer: the @2 contracts, active."""
    source = registry.DEFINITIONS_DIR / "executive_strategy" / "d0.assistant.v2.yaml"
    base = yaml.safe_load(source.read_text())
    base.update(
        version=3,
        input_contract=assistant.SCREEN_CONTRACT,
        output_contract="assistant.reply@2",
    )
    real = [d for d in registry.registry().versions() if d.id != assistant.AGENT]
    agents = registry.Registry([*real, AgentDefinition.model_validate(base)])
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


@pytest.fixture
def before_the_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The assistant as it was before d0.assistant@3 (@1 contracts): v3 and later left out."""
    agents = registry.Registry(
        [d for d in registry.registry().versions() if d.id != assistant.AGENT or d.version < 3]
    )
    monkeypatch.setattr(agent_tasks, "registry", lambda: agents)


async def turn(
    t: Team, test_db: DbHandles, reply: dict[str, Any], **sent: Any
) -> tuple[dict[str, Any], Scripted]:
    """The person writes from the budgets page with ``sent``; the model answers ``reply``."""
    made = await t.made("owner", "POST", "/assistant/conversations", {})
    body = {"text": "Where do I add a budget?", "page": "budgets", **sent}
    posted = await t.call("owner", "POST", f"/assistant/conversations/{made['id']}/messages", body)
    assert posted.status_code == 202, posted.text
    provider = Scripted(reply)
    async with tenant_session(system(t), test_db.app_maker) as session:
        step = await assistant_turn.run(
            session,
            system(t),
            services(provider),
            UUID(posted.json()["reply"]["id"]),
            final_attempt=True,
            now=datetime.now(UTC),
        )
    assert step.status == "answered"
    shown = await t.made("owner", "GET", f"/assistant/conversations/{made['id']}", None)
    return shown, provider


@pytest.mark.usefixtures("sees_the_screen")
async def test_a_reply_points_at_an_element_of_the_screen_the_message_sent(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    said = {"text": "Press New budget, at the top of this page.", "highlight": {"ref": "s2"}}
    shown, provider = await turn(t, test_db, said, screen=SCREEN, recent_pages=["home", "ads"])
    (given,) = provider.inputs
    assert given["screen"] == SCREEN
    assert given["recent_pages"] == ["home", "ads"]
    asked, reply = shown["messages"]
    assert asked["highlight"] is None
    assert reply["highlight"] == {"ref": "s2", "kind": "button", "text": "New budget"}
    assert reply["dropped"] == []

    elsewhere = {"text": "Press New budget.", "highlight": {"ref": "s9"}}
    shown, _ = await turn(t, test_db, elsewhere, screen=SCREEN)
    reply = shown["messages"][-1]
    assert reply["highlight"] is None
    assert reply["dropped"] == [{"kind": "highlight", "key": "s9", "reason": "not_on_screen"}]


@pytest.mark.usefixtures("before_the_screen")
async def test_an_older_assistant_gets_no_screen_and_a_message_refuses_bad_items(
    client: AsyncClient, test_db: DbHandles
) -> None:
    t = await team(client, test_db)
    shown, provider = await turn(t, test_db, {"text": "It is on this page."}, screen=SCREEN)
    (given,) = provider.inputs
    assert "screen" not in given
    assert "recent_pages" not in given
    assert shown["messages"][-1]["highlight"] is None

    made = await t.made("owner", "POST", "/assistant/conversations", {})
    path = f"/assistant/conversations/{made['id']}/messages"
    for bad in (
        {"screen": [{"ref": "x1", "kind": "button", "text": "Save"}]},
        {"screen": [{"ref": "s1", "kind": "paragraph", "text": "Hello"}]},
        {"screen": [{"ref": "s1", "kind": "field", "text": "x" * 81}]},
        {"screen": [{"ref": "s1", "kind": "field", "text": "Name", "value": "Asha"}]},
        {"recent_pages": ["https://example.com"]},
        {"recent_pages": ["home"] * 6},
    ):
        r = await t.call("owner", "POST", path, {"text": "Hi", **bad})
        assert r.status_code == 422, (bad, r.text)
