"""Read-only tools for ``llm_tool_loop`` agents (backlog 2.3.3).

A tool is a name from the catalogue (``catalog.TOOLS``), a Pydantic model for its
arguments and a handler that reads, under the caller's tenant session, and returns text, or
a ``ToolAnswer``: text with the refs of what it read ("source:<id>"), which the runtime
records and hands to the output checks (a research finding may cite only a source the agent
read). The
runtime offers a tool only when the agent's definition allows it, validates every call's
arguments, and runs the handler inside a savepoint so a failing read cannot spoil the
execution's transaction. Handlers live with the modules they read and are passed in by the
caller (``mos.orchestration``), since ``mos.agents`` cannot import its sibling modules.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from mos.agents.catalog import TOOLS
from mos.core.db import OrgContext
from mos.model_gateway.types import ToolSpec

# Provider tool names allow letters, digits, "_" and "-": "knowledge.search" is offered to the
# model as "knowledge_search".
_PROVIDER_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


@dataclass(frozen=True)
class ToolContext:
    session: AsyncSession
    ctx: OrgContext
    brand_id: UUID | None


@dataclass(frozen=True)
class ToolAnswer:
    text: str
    # What the answer showed the model, e.g. "source:<id>": the runtime logs these and passes
    # them to the output checks (``validation.validate(read=...)``).
    refs: tuple[str, ...] = ()


Handler = Callable[[ToolContext, Any], Awaitable[str | ToolAnswer]]


def answer_of(value: str | ToolAnswer) -> ToolAnswer:
    return value if isinstance(value, ToolAnswer) else ToolAnswer(value)


@dataclass(frozen=True)
class AgentTool:
    name: str
    arguments: type[BaseModel]
    handler: Handler

    def __post_init__(self) -> None:
        if self.name not in TOOLS:
            raise ValueError(f"{self.name!r} is not in the tool catalogue")

    @property
    def provider_name(self) -> str:
        name = self.name.replace(".", "_")
        assert _PROVIDER_NAME.match(name)  # noqa: S101 (catalogue names are fixed)
        return name

    def spec(self) -> ToolSpec:
        return ToolSpec(self.provider_name, TOOLS[self.name], self.arguments.model_json_schema())
