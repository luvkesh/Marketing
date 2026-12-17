"""The versioned KPI registry (docs/KPI_REGISTRY.md, backlog 2.6.3).

Each definition is a reviewed file ``kpis/<key>.v<version>.yaml``. A published version never
changes: ``kpis/registry.lock.json`` holds a hash of every version, and the test suite fails
if a definition changes without a new version or a version disappears. Calculations store
the key and version they used, so a formula change is never retroactive.
"""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mos.measurement.formula import Dimension, Formula, parse

KPI_DIR = Path(__file__).parent / "kpis"
# Metric keys a platform reports about itself, by its own attribution rules (KPI_REGISTRY.md
# §3.6): conversions and their value from ad and social platforms, and Google Analytics key
# events. A KPI with one of them as an input is never computed over more than one channel,
# whatever its file says (P7 exit 4: no cross-platform conversion sums; engine.py).
PLATFORM_REPORTED: frozenset[str] = frozenset(
    {"conversions", "attributed_revenue", "landing_key_events"}
)
LOCK_FILE = KPI_DIR / "registry.lock.json"

Unit = Literal["percent", "count", "currency", "ratio", "score", "days", "position", "milliseconds"]
InputUnit = Literal[
    "count", "currency", "score", "days", "position", "ratio", "percent", "milliseconds"
]


class KpiDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    version: int = Field(ge=1)
    name: str = Field(min_length=2, max_length=120)
    category: Literal[
        "reach", "engagement", "traffic", "search", "leads", "revenue",
        "efficiency", "retention", "reputation", "operations", "site_health",
    ]  # fmt: skip
    unit: Unit
    direction: Literal["higher_is_better", "lower_is_better"]
    formula: str
    inputs: dict[str, InputUnit]
    # sum: additive measured values; ratio_of_sums: sum each input, then apply the formula
    # once (never an average of ratios); not_additive: only one row may be used.
    aggregation: Literal["sum", "ratio_of_sums", "not_additive"]
    cross_channel_sum_allowed: bool
    classification: Literal["measured", "calculated", "estimated"]
    decimals: int = Field(ge=0, le=6)
    requires_context: tuple[str, ...] = ()
    notes: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "KpiDefinition":
        formula = self.parsed
        if formula.inputs != set(self.inputs):
            raise ValueError(
                f"{self.key}: formula uses {sorted(formula.inputs)}, inputs declare "
                f"{sorted(self.inputs)}"
            )
        dims: dict[str, Dimension] = {
            name: "money" if unit == "currency" else "number" for name, unit in self.inputs.items()
        }
        result = formula.dimension(dims)
        if (result == "money") != (self.unit == "currency"):
            raise ValueError(f"{self.key}: formula gives {result} but unit is {self.unit}")
        single = len(self.inputs) == 1 and self.formula.strip() in self.inputs
        if self.classification == "measured" and not single:
            raise ValueError(f"{self.key}: a measured KPI is a single source metric")
        if self.aggregation in ("sum", "not_additive") and not single:
            raise ValueError(f"{self.key}: {self.aggregation} applies to a single metric")
        if self.aggregation == "ratio_of_sums" and single:
            raise ValueError(f"{self.key}: a single metric aggregates by sum or not at all")
        return self

    @property
    def parsed(self) -> Formula:
        return _parse_cached(self.formula)

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}"

    def fingerprint(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


@lru_cache(maxsize=256)
def _parse_cached(text: str) -> Formula:
    return parse(text)


_FILENAME = re.compile(r"^(?P<key>[a-z][a-z0-9_]*)\.v(?P<version>\d+)\.yaml$")


class Registry:
    def __init__(self, definitions: list[KpiDefinition]) -> None:
        self._all = {(d.key, d.version): d for d in definitions}
        self._latest: dict[str, KpiDefinition] = {}
        for d in sorted(definitions, key=lambda d: d.version):
            self._latest[d.key] = d

    def get(self, key: str, version: int | None = None) -> KpiDefinition | None:
        return self._latest.get(key) if version is None else self._all.get((key, version))

    def latest(self) -> list[KpiDefinition]:
        return sorted(self._latest.values(), key=lambda d: d.key)

    def versions(self) -> list[KpiDefinition]:
        return [self._all[k] for k in sorted(self._all)]

    def __contains__(self, key: object) -> bool:
        return key in self._latest


def load(directory: Path = KPI_DIR) -> Registry:
    definitions: list[KpiDefinition] = []
    for path in sorted(directory.glob("*.yaml")):
        match = _FILENAME.match(path.name)
        if not match:
            raise ValueError(f"{path.name}: KPI files are named <key>.v<version>.yaml")
        definition = KpiDefinition.model_validate(yaml.safe_load(path.read_text("utf-8")))
        if (definition.key, definition.version) != (match["key"], int(match["version"])):
            raise ValueError(f"{path.name}: file name does not match key and version")
        definitions.append(definition)
    return Registry(definitions)


@lru_cache(maxsize=1)
def registry() -> Registry:
    return load()


def lock_entries(reg: Registry) -> dict[str, str]:
    return {d.ref: d.fingerprint() for d in reg.versions()}
