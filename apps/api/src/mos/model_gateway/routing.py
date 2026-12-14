"""The routing table: for each task type, the ordered routes the gateway tries
(SYSTEM_ARCHITECTURE.md §7). Versioned in ``routes.v<N>.yaml``; a change is a new version."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mos.model_gateway.types import Route

ROUTES_FILE = Path(__file__).parent / "routes.v2.yaml"


class _RouteIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    model: str = Field(min_length=1, max_length=100)
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = Field(default=16_000, ge=1, le=128_000)


class _TableIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    routes: dict[str, list[_RouteIn]] = Field(min_length=1)


@dataclass(frozen=True)
class RoutingTable:
    version: int
    routes: dict[str, tuple[Route, ...]]

    def for_task(self, task_type: str) -> tuple[Route, ...]:
        return self.routes.get(task_type, ())

    def all_routes(self) -> set[Route]:
        return {r for routes in self.routes.values() for r in routes}


def parse(data: object) -> RoutingTable:
    table = _TableIn.model_validate(data)
    for task, routes in table.routes.items():
        if not routes:
            raise ValueError(f"task type {task!r} has no routes")
    return RoutingTable(
        table.version,
        {
            task: tuple(Route(**r.model_dump()) for r in routes)
            for task, routes in table.routes.items()
        },
    )


@cache
def standard_table() -> RoutingTable:
    return parse(yaml.safe_load(ROUTES_FILE.read_text()))


def fake_table() -> RoutingTable:
    """Local and CI: every task type answered by the deterministic fake provider."""
    return RoutingTable(
        standard_table().version,
        {task: (Route("fake", "fake-echo"),) for task in standard_table().routes},
    )
