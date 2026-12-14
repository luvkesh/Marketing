from decimal import Decimal
from fnmatch import fnmatchcase
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mos.agents.catalog import MEMORY_SCOPES, TOOL_SCOPES, TOOLS
from mos.agents.contracts import CONTRACTS
from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.iam.permissions import ROLES

AGENT_ID = r"^(cmo|d\d{1,2})\.[a-z][a-z0-9_]{1,59}$"
NANOS_PER_USD = 10**9


class ModelPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    # A task type of the model gateway's routing table.
    task_type: str


class CostLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    per_execution_usd: Decimal = Field(gt=0, le=100)

    @property
    def per_execution_nanos(self) -> int:
        nanos = self.per_execution_usd * NANOS_PER_USD
        if nanos != nanos.to_integral_value():
            raise ValueError("cost limits are whole nanos")
        return int(nanos)


class Escalation(BaseModel):
    """Who takes over: another agent id or ``human.<role>``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    on_invalid_output: str
    on_low_confidence: str | None = None
    on_policy_flag: str | None = None

    def targets(self) -> list[str]:
        return [
            t for t in (self.on_invalid_output, self.on_low_confidence, self.on_policy_flag) if t
        ]


class AgentDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=AGENT_ID)
    version: int = Field(ge=1)
    status: Literal["draft", "active", "retired"]
    department: str
    role: str = Field(min_length=10, max_length=300)
    responsibilities: tuple[str, ...] = Field(min_length=1, max_length=20)
    runtime_template: Literal["llm_structured", "llm_tool_loop", "deterministic", "hybrid"]
    model_policy: ModelPolicy
    input_contract: str
    output_contract: str
    memory_scopes: tuple[str, ...]
    tools_allowed: tuple[str, ...] = ()
    # Action-type patterns ("*", "ads.*"). Agents never execute actions; this documents and
    # enforces what a workflow may not submit on the agent's behalf.
    actions_prohibited: tuple[str, ...] = Field(min_length=1)
    # Action types a workflow may submit to the Action Gateway on the agent's behalf (its
    # delegation, gateway step 3). The gateway still decides each request; an agent never
    # executes anything itself.
    actions_requested: tuple[str, ...] = ()
    cost_limits: CostLimits
    escalation: Escalation
    performance_objectives: tuple[str, ...] = ()
    # The prompt. Part of the version: a wording change is a new version.
    instructions: str = Field(min_length=50, max_length=20_000)

    @field_validator("department")
    @classmethod
    def _department(cls, value: str) -> str:
        if value not in DEPARTMENTS:
            raise ValueError(f"unknown department {value!r}")
        return value

    @field_validator("input_contract", "output_contract")
    @classmethod
    def _contract(cls, value: str) -> str:
        if value not in CONTRACTS:
            raise ValueError(f"unknown contract {value!r}")
        return value

    @field_validator("memory_scopes")
    @classmethod
    def _scopes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(value) - MEMORY_SCOPES)
        if unknown:
            raise ValueError(f"unknown memory scopes {unknown}")
        return value

    @field_validator("tools_allowed")
    @classmethod
    def _tools(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(value) - set(TOOLS))
        if unknown:
            raise ValueError(f"tools outside the read-only catalogue: {unknown}")
        return value

    @field_validator("actions_prohibited")
    @classmethod
    def _actions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in value:
            if not any(fnmatchcase(key, pattern) for key in ACTION_TYPES):
                raise ValueError(f"{pattern!r} matches no action type")
        return value

    @field_validator("actions_requested")
    @classmethod
    def _requested(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for key in value:
            action = ACTION_TYPES.get(key)
            if action is None:
                raise ValueError(f"unknown action type {key!r}")
            if action.always_human:
                raise ValueError(f"{key} is always done by a person")
        if len(set(value)) != len(value):
            raise ValueError("actions_requested lists an action type twice")
        return value

    @field_validator("escalation")
    @classmethod
    def _humans(cls, value: Escalation) -> Escalation:
        for target in value.targets():
            if target.startswith("human.") and target.removeprefix("human.") not in ROLES:
                raise ValueError(f"{target!r} is not a role")
        return value

    @model_validator(mode="after")
    def _delegation(self) -> "AgentDefinition":
        for key in self.actions_requested:
            if self.department not in ACTION_TYPES[key].departments:
                raise ValueError(f"{self.department} cannot request {key}")
            if self.prohibits(key):
                raise ValueError(f"{key} is both requested and prohibited")
        return self

    @model_validator(mode="after")
    def _tool_scopes(self) -> "AgentDefinition":
        for tool in self.tools_allowed:
            scope = TOOL_SCOPES[tool]
            if scope is not None and scope not in self.memory_scopes:
                raise ValueError(f"tool {tool} reads {scope}, which memory_scopes must declare")
        return self

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def prohibits(self, action_type: str) -> bool:
        return any(fnmatchcase(action_type, p) for p in self.actions_prohibited)
