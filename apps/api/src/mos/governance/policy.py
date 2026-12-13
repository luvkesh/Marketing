"""Policy rules v1 (ADR-006, backlog 2.4.4): a typed, versioned rule set per organization,
evaluated in code at gateway step 5. No model is involved.

A rule names a scope (action types, departments, channels, brands; empty means any), a
condition and an effect: ``deny`` or ``require_approval``. A rule in ``dry_run`` mode is
evaluated and recorded on the decision, but changes nothing, so a rule can be watched before
it is enforced. Conditions fail safe: a request the condition cannot judge (no cost, a
missing field) counts as matching.
"""

import re
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mos.governance.catalog import ACTION_TYPES, DEPARTMENTS
from mos.governance.gateway import Reason

MAX_RULES = 200
Slug = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Scope(_Strict):
    """Which requests a rule looks at. An empty list means any."""

    action_types: tuple[str, ...] = ()
    departments: tuple[str, ...] = ()
    channels: tuple[Annotated[str, Field(min_length=1, max_length=40)], ...] = ()
    brand_ids: tuple[UUID, ...] = ()

    @field_validator("action_types")
    @classmethod
    def _known_actions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(value) - set(ACTION_TYPES))
        if unknown:
            raise ValueError(f"unknown action types: {', '.join(unknown)}")
        return value

    @field_validator("departments")
    @classmethod
    def _known_departments(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(value) - set(DEPARTMENTS))
        if unknown:
            raise ValueError(f"unknown departments: {', '.join(unknown)}")
        return value


class CostAbove(_Strict):
    """The estimated cost is above an amount. A cost in another currency matches, and so
    does a missing estimate for an action type that spends: an unknown cost is not known to
    be below the limit. Action types that cannot spend have nothing to limit."""

    kind: Literal["cost_above"]
    amount_minor: int = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class OutsideHours(_Strict):
    """The request arrives outside a daily window, in a time zone. ``days`` are ISO
    weekdays (1 = Monday); a day not listed is outside the window all day."""

    kind: Literal["outside_hours"]
    timezone: str
    start: time
    end: time
    days: tuple[Annotated[int, Field(ge=1, le=7)], ...] = (1, 2, 3, 4, 5, 6, 7)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"unknown time zone {value!r}") from None
        return value

    @model_validator(mode="after")
    def _window(self) -> "OutsideHours":
        if self.start >= self.end:
            raise ValueError("start must be before end (windows do not cross midnight)")
        return self


class ContainsTerms(_Strict):
    """Any text in the payload contains one of the terms as a whole word or phrase, in any
    case, spacing, look-alike or hidden characters."""

    kind: Literal["contains_terms"]
    terms: tuple[Annotated[str, Field(min_length=1, max_length=100)], ...] = Field(
        min_length=1, max_length=200
    )


class NumberAbove(_Strict):
    """A number in the payload (``path`` is dotted, e.g. ``budget.change_percent``) is above
    a value. A missing or non-numeric value matches."""

    kind: Literal["number_above"]
    path: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")
    value: Decimal


Condition = Annotated[
    CostAbove | OutsideHours | ContainsTerms | NumberAbove, Field(discriminator="kind")
]


class Rule(_Strict):
    id: Slug
    description: str = Field(min_length=3, max_length=300)
    scope: Scope = Scope()
    when: Condition
    effect: Literal["deny", "require_approval"]
    mode: Literal["enforce", "dry_run"] = "enforce"


class RuleSet(_Strict):
    rules: tuple[Rule, ...] = Field(default=(), max_length=MAX_RULES)

    @field_validator("rules")
    @classmethod
    def _unique_ids(cls, value: tuple[Rule, ...]) -> tuple[Rule, ...]:
        ids = [r.id for r in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"rule ids must be unique: {', '.join(duplicates)}")
        return value


@dataclass(frozen=True)
class Subject:
    """What the rules see of a request."""

    brand_id: UUID
    action_type: str
    department: str
    channel: str | None
    payload: Mapping[str, Any]
    estimated_cost_minor: int | None
    currency: str | None
    at: datetime


@dataclass(frozen=True)
class Outcome:
    version: str
    denials: tuple[Reason, ...] = ()
    approvals: tuple[Reason, ...] = ()
    # What dry-run rules would have done; recorded, never applied.
    dry_run: tuple[Reason, ...] = ()


NO_POLICY = Outcome(version="none")


def evaluate(rules: RuleSet, version: str, subject: Subject) -> Outcome:
    denials: list[Reason] = []
    approvals: list[Reason] = []
    dry_run: list[Reason] = []
    for rule in rules.rules:
        if not (_in_scope(rule.scope, subject) and matches(rule.when, subject)):
            continue
        if rule.mode == "dry_run":
            would = "deny" if rule.effect == "deny" else "need approval"
            dry_run.append(
                Reason("policy", f"rule:{rule.id}", f"Would {would}: {rule.description}")
            )
        elif rule.effect == "deny":
            denials.append(Reason("policy", f"rule:{rule.id}", rule.description))
        else:
            approvals.append(Reason("policy", f"rule:{rule.id}", rule.description))
    return Outcome(version, tuple(denials), tuple(approvals), tuple(dry_run))


def _in_scope(scope: Scope, s: Subject) -> bool:
    return (
        (not scope.action_types or s.action_type in scope.action_types)
        and (not scope.departments or s.department in scope.departments)
        and (not scope.channels or s.channel in scope.channels)
        and (not scope.brand_ids or s.brand_id in scope.brand_ids)
    )


def matches(condition: CostAbove | OutsideHours | ContainsTerms | NumberAbove, s: Subject) -> bool:
    match condition:
        case CostAbove():
            if s.estimated_cost_minor is None:
                action = ACTION_TYPES.get(s.action_type)
                return action is None or action.spends
            if s.currency != condition.currency:
                return True
            return s.estimated_cost_minor > condition.amount_minor
        case OutsideHours():
            local = s.at.astimezone(ZoneInfo(condition.timezone))
            if local.isoweekday() not in condition.days:
                return True
            return not (condition.start <= local.time() < condition.end)
        case ContainsTerms():
            text = " ".join(normal(t) for t in _strings(s.payload))
            return any(_word(normal(term)).search(text) for term in condition.terms)
        case NumberAbove():
            number = _number(_at_path(s.payload, condition.path))
            return number is None or number > condition.value


def normal(text: str) -> str:
    """Case-folded NFKC with invisible format characters dropped and runs of whitespace,
    hyphens and underscores collapsed to one space."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    visible = "".join(ch for ch in folded if unicodedata.category(ch) != "Cf")
    return re.sub(r"[\s\-_]+", " ", visible).strip()


def _word(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)")


def _strings(value: Any, depth: int = 0) -> Iterator[str]:
    if depth > 10:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item, depth + 1)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item, depth + 1)


_MISSING = object()


def _at_path(payload: Mapping[str, Any], path: str) -> Any:
    value: Any = payload
    for key in path.split("."):
        if not isinstance(value, Mapping) or key not in value:
            return _MISSING
        value = value[key]
    return value


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None
