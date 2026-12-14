"""Loads and checks every agent definition. ``definitions/<department>/<id>.v<version>.yaml``;
the test suite (and so CI) fails on any invalid file, broken reference or changed published
version."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

import yaml

from mos.agents import hybrid
from mos.agents.definition import AgentDefinition
from mos.model_gateway import routing

DEFINITIONS_DIR = Path(__file__).parent / "definitions"
LOCK_FILE = DEFINITIONS_DIR / "registry.lock.json"
_FILENAME = re.compile(r"^(?P<id>[a-z0-9_.]+)\.v(?P<version>\d+)\.yaml$")


class Registry:
    def __init__(self, definitions: list[AgentDefinition]) -> None:
        self._all = {(d.id, d.version): d for d in definitions}

    def get(self, agent_id: str, version: int | None = None) -> AgentDefinition | None:
        """A specific version, or the highest active one."""
        if version is not None:
            return self._all.get((agent_id, version))
        active = [d for (i, _), d in self._all.items() if i == agent_id and d.status == "active"]
        return max(active, key=lambda d: d.version, default=None)

    def versions(self) -> list[AgentDefinition]:
        return [self._all[k] for k in sorted(self._all)]

    def ids(self) -> set[str]:
        return {i for i, _ in self._all}

    def by_ref(self, ref: str) -> AgentDefinition | None:
        """``<id>@<version>``, as action requests name agents."""
        agent_id, _, version = ref.partition("@")
        return self.get(agent_id, int(version)) if version.isdigit() else None

    def delegated(self, agent_ref: str) -> frozenset[str]:
        """What the gateway lets a workflow request for this agent (governance Delegations).

        Only active versions are delegated anything; draft and retired versions get nothing.
        """
        definition = self.by_ref(agent_ref)
        if definition is None or definition.status != "active":
            return frozenset()
        return frozenset(definition.actions_requested)


# Fields added after versions were published. Left out of the fingerprint while unset, so
# a published version stays valid; setting one changes the definition (a new version).
_ADDED_LATER = ("actions_requested",)


def fingerprint(definition: AgentDefinition) -> str:
    """What a version does, for the lock and eval records. ``status`` is where the version is
    in its life, not what it does: it is hashed as ``draft`` whatever it is, so promoting an
    evaluated draft keeps both its lock entry and its eval record (and drafts kept the hash
    they were locked with when this rule came in)."""
    body = definition.model_dump(mode="json")
    body["status"] = "draft"
    for name in _ADDED_LATER:
        if not body[name]:
            del body[name]
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def load(directory: Path = DEFINITIONS_DIR) -> Registry:
    definitions: list[AgentDefinition] = []
    for path in sorted(directory.rglob("*.yaml")):
        name = path.relative_to(directory)
        match = _FILENAME.match(path.name)
        if not match:
            raise ValueError(f"{name}: agent files are named <id>.v<version>.yaml")
        try:
            definition = AgentDefinition.model_validate(yaml.safe_load(path.read_text("utf-8")))
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
        if (definition.id, definition.version) != (match["id"], int(match["version"])):
            raise ValueError(f"{name}: file name does not match id and version")
        if path.parent.name != definition.department:
            raise ValueError(f"{name}: belongs in definitions/{definition.department}/")
        definitions.append(definition)
    registry = Registry(definitions)
    check(registry)
    return registry


def check(registry: Registry, tables: list[routing.RoutingTable] | None = None) -> None:
    """References between definitions and to the platform."""
    tables = tables or [routing.standard_table(), routing.fake_table()]
    for d in registry.versions():
        for table in tables:
            if not table.for_task(d.model_policy.task_type):
                raise ValueError(f"{d.ref}: no model route for task {d.model_policy.task_type!r}")
        for target in d.escalation.targets():
            if not target.startswith("human.") and target not in registry.ids():
                raise ValueError(f"{d.ref}: escalates to unknown agent {target!r}")
            if target == d.id:
                raise ValueError(f"{d.ref}: cannot escalate to itself")
        d.cost_limits.per_execution_nanos  # noqa: B018 (raises when not whole nanos)
        if d.runtime_template == "hybrid" and not hybrid.rules_for(
            d.input_contract, d.output_contract
        ):
            raise ValueError(f"{d.ref}: no hybrid checks for its contracts")


def lock_entries(registry: Registry) -> dict[str, str]:
    return {d.ref: fingerprint(d) for d in registry.versions()}


def lock_problems(registry: Registry, locked: dict[str, str]) -> list[str]:
    """Published versions that changed or disappeared."""
    current = lock_entries(registry)
    changed = sorted(k for k in locked.keys() & current.keys() if locked[k] != current[k])
    removed = sorted(locked.keys() - current.keys())
    return [f"{k} changed" for k in changed] + [f"{k} removed" for k in removed]


@lru_cache(maxsize=1)
def registry() -> Registry:
    return load()
