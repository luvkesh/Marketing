"""Agent definitions (backlog 2.3.1): every file in the repository loads, published versions
never change, and invalid definitions fail the suite (and so CI)."""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import anthropic
import pytest
import yaml

from mos.agents import registry
from mos.agents.contracts import CONTRACTS
from mos.governance.catalog import ACTION_TYPES

SOURCE = registry.DEFINITIONS_DIR / "analytics" / "d10.data_analyst.v1.yaml"


def test_every_definition_loads_and_is_locked() -> None:
    reg = registry.load()
    locked = json.loads(registry.LOCK_FILE.read_text())
    assert registry.lock_problems(reg, locked) == []
    unlocked = set(registry.lock_entries(reg)) - set(locked)
    assert unlocked == set(), f"run `python -m mos.cli agents-lock` for {sorted(unlocked)}"
    assert {d.ref for d in reg.versions()} >= {
        "cmo.planner@1",
        "d10.data_analyst@1",
        "d5.brand_guardian@1",
    }


# Action types added after these versions were evaluated and locked: a locked version
# cannot change (its eval record names its hash), so it states nothing about them, and it is
# never delegated them (only ``actions_requested`` is). Keep this list short: every version
# written after an action type exists states it.
NEWER_THAN_VERSION: dict[str, frozenset[str]] = {
    # First Hello part 4 (2026-12-29): replies to Instagram and Messenger private messages.
    "community.message_reply": frozenset(
        {"d9.community_manager@2", "d9.community_manager@3", "d9.community_manager@4"}
    ),
}


def test_agents_hold_no_actions_and_their_contracts_are_valid_schemas() -> None:
    for d in registry.load().versions():
        # Every action type is either prohibited or one the agent's workflow may submit to
        # the gateway for it (its delegation); nothing is left unstated.
        for action in ACTION_TYPES:
            if d.ref in NEWER_THAN_VERSION.get(action, frozenset()):
                assert action not in registry.load().delegated(d.ref), (d.ref, action)
                continue
            assert d.prohibits(action) or action in d.actions_requested, (d.ref, action)
        for contract in (d.input_contract, d.output_contract):
            schema = CONTRACTS[contract].model_json_schema()
            # The Claude API accepts the schema after the SDK's transform (structured output).
            anthropic.transform_schema(schema)


def test_the_highest_active_version_is_current(tmp_path: Path) -> None:
    folder = tmp_path / "analytics"
    folder.mkdir()
    base = yaml.safe_load(SOURCE.read_text())
    for version, status in ((1, "retired"), (2, "active"), (3, "draft")):
        (folder / f"d10.data_analyst.v{version}.yaml").write_text(
            yaml.safe_dump({**base, "version": version, "status": status})
        )
    reg = registry.load(tmp_path)
    current = reg.get("d10.data_analyst")
    assert current is not None
    assert current.version == 2
    assert reg.get("d10.data_analyst", 3) is not None
    assert reg.get("d99.nobody") is None


def _write(tmp_path: Path, changes: dict[str, Any], folder: str = "analytics") -> None:
    data = {**yaml.safe_load(SOURCE.read_text()), **changes}
    target = tmp_path / folder
    target.mkdir(exist_ok=True)
    (target / f"{data['id']}.v{data['version']}.yaml").write_text(yaml.safe_dump(data))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"temperature": 0.2}, "Extra inputs are not permitted"),
        ({"department": "astrology"}, "unknown department"),
        ({"output_contract": "data_analyst.narrative@9"}, "unknown contract"),
        ({"tools_allowed": ["social.post"]}, "read-only catalogue"),
        ({"memory_scopes": ["all_customer_data"]}, "unknown memory scopes"),
        ({"actions_prohibited": ["rockets.*"]}, "matches no action type"),
        ({"actions_prohibited": []}, "at least 1 item"),
        ({"actions_requested": ["rockets.launch"]}, "unknown action type"),
        ({"actions_requested": ["integration.connect"]}, "always done by a person"),
        ({"actions_requested": ["calendar.revise_future"]}, "analytics cannot request"),
        (
            {
                "department": "content_strategy",
                "actions_requested": ["calendar.revise_future", "calendar.revise_future"],
                "actions_prohibited": ["ads.*"],
            },
            "lists an action type twice",
        ),
        (
            {"department": "content_strategy", "actions_requested": ["calendar.revise_future"]},
            "both requested and prohibited",
        ),
        ({"escalation": {"on_invalid_output": "human.ceo"}}, "is not a role"),
        ({"escalation": {"on_invalid_output": "d4.copywriter"}}, "unknown agent"),
        ({"escalation": {"on_invalid_output": "d10.data_analyst"}}, "itself"),
        ({"model_policy": {"task_type": "unrouted"}}, "no model route"),
        ({"cost_limits": {"per_execution_usd": "0.0000000001"}}, "whole nanos"),
        ({"instructions": "Be helpful."}, "at least 50 characters"),
        ({"status": "live"}, "Input should be 'draft', 'active' or 'retired'"),
        ({"version": 0}, "greater than or equal to 1"),
    ],
)
def test_invalid_definitions_fail(tmp_path: Path, changes: dict[str, Any], message: str) -> None:
    _write(tmp_path, changes)
    with pytest.raises(ValueError, match=message):
        registry.load(tmp_path)


def test_files_must_be_named_and_placed_by_id_version_and_department(tmp_path: Path) -> None:
    _write(tmp_path, {}, folder="qa_governance")
    with pytest.raises(ValueError, match=re.escape("belongs in definitions/analytics/")):
        registry.load(tmp_path)
    shutil.rmtree(tmp_path / "qa_governance")
    folder = tmp_path / "analytics"
    folder.mkdir()
    shutil.copy(SOURCE, folder / "d10.data_analyst.v2.yaml")
    with pytest.raises(ValueError, match="does not match id and version"):
        registry.load(tmp_path)
    (folder / "d10.data_analyst.v2.yaml").unlink()
    shutil.copy(SOURCE, folder / "analyst.yaml")
    with pytest.raises(ValueError, match=re.escape("named <id>.v<version>.yaml")):
        registry.load(tmp_path)
    (folder / "analyst.yaml").unlink()
    (folder / "d10.data_analyst.v1.yaml").write_text("id: [unclosed")
    with pytest.raises(ValueError, match=re.escape("d10.data_analyst.v1.yaml")):
        registry.load(tmp_path)


def test_a_published_version_cannot_change(tmp_path: Path) -> None:
    _write(tmp_path, {})
    locked = registry.lock_entries(registry.load(tmp_path))
    _write(tmp_path, {"role": "Explains KPI results, now with a different wording here."})
    assert registry.lock_problems(registry.load(tmp_path), locked) == ["d10.data_analyst@1 changed"]
    (tmp_path / "analytics" / "d10.data_analyst.v1.yaml").unlink()
    assert registry.lock_problems(registry.load(tmp_path), locked) == ["d10.data_analyst@1 removed"]


def test_delegation_comes_from_active_definitions(tmp_path: Path) -> None:
    """What the gateway lets a workflow request for an agent (step 3, authority)."""
    folder = tmp_path / "content_strategy"
    folder.mkdir()
    base = {
        **yaml.safe_load(SOURCE.read_text()),
        "department": "content_strategy",
        "actions_requested": ["calendar.revise_future"],
        "actions_prohibited": ["ads.*", "content.*"],
    }
    for version, status in ((1, "active"), (2, "draft")):
        (folder / f"d10.data_analyst.v{version}.yaml").write_text(
            yaml.safe_dump({**base, "version": version, "status": status})
        )
    reg = registry.load(tmp_path)
    assert reg.delegated("d10.data_analyst@1") == {"calendar.revise_future"}
    assert reg.delegated("d10.data_analyst@2") == frozenset()  # drafts are delegated nothing
    assert reg.delegated("d10.data_analyst@3") == frozenset()
    assert reg.delegated("d10.data_analyst") == frozenset()
    # Published versions keep their fingerprint while the field is unset; setting it counts.
    published = registry.load().get("d10.data_analyst", 1)
    assert published is not None
    assert (
        registry.fingerprint(published)
        == json.loads(registry.LOCK_FILE.read_text())["d10.data_analyst@1"]
    )
    changed = published.model_copy(update={"actions_requested": ("calendar.revise_future",)})
    assert registry.fingerprint(changed) != registry.fingerprint(published)


def test_promoting_a_draft_keeps_its_fingerprint() -> None:
    """The lock entry and eval record of an evaluated draft still name it once active."""
    published = registry.load().get("d10.data_analyst", 1)
    assert published is not None
    for status in ("draft", "retired"):
        moved = published.model_copy(update={"status": status})
        assert registry.fingerprint(moved) == registry.fingerprint(published)
