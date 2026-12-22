"""Autonomy resolution and the preview of a change (AUTONOMY_POLICY.md §1 and §2, backlog 2.4.3).

Pure functions over the current settings, so the gateway's resolution and the preview a
person acknowledges before raising a level are the same code.

The preview lists every place where the effective level would change. It does not list
every brand, department and channel: places that no setting singles out all behave alike,
so each is reported once with ``None`` ("any other").
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Literal, Protocol
from uuid import UUID

from mos.governance.catalog import ACTION_TYPES, ActionType

DEFAULT_LEVEL = 1

Behaviour = Literal["advisory", "prepare", "approval", "routine", "autonomous"]
# From least to most the AI may do on its own.
BEHAVIOURS: tuple[Behaviour, ...] = ("advisory", "prepare", "approval", "routine", "autonomous")


class Setting(Protocol):
    @property
    def brand_id(self) -> UUID | None: ...
    @property
    def department(self) -> str | None: ...
    @property
    def channel(self) -> str | None: ...
    @property
    def action_type(self) -> str | None: ...
    @property
    def level(self) -> int: ...


@dataclass(frozen=True)
class Proposed:
    level: int
    brand_id: UUID | None = None
    department: str | None = None
    channel: str | None = None
    action_type: str | None = None

    def same_scope(self, s: Setting) -> bool:
        return (s.brand_id, s.department, s.channel, s.action_type) == (
            self.brand_id,
            self.department,
            self.channel,
            self.action_type,
        )


def specificity(s: Setting) -> int:
    return sum(x is not None for x in (s.brand_id, s.department, s.channel, s.action_type))


def on_channel(channel: str | None, action_type: str) -> bool:
    """Whether a setting for ``channel`` (None: any) can concern this action at all."""
    action = ACTION_TYPES.get(action_type)
    return (
        channel is None or action is None or action.channels is None or channel in action.channels
    )


def matches(
    s: Setting, brand_id: UUID | None, department: str, channel: str | None, action_type: str
) -> bool:
    """A setting applies where each of its fields is unset or equal (NULL means "any"). A
    setting for one channel never applies to an action that cannot happen there
    (``ActionType.channels``)."""
    return (
        on_channel(s.channel, action_type)
        and (s.brand_id is None or s.brand_id == brand_id)
        and (s.department is None or s.department == department)
        and (s.channel is None or s.channel == channel)
        and (s.action_type is None or s.action_type == action_type)
    )


def pick(found: Sequence[Setting], action_type: str) -> int:
    """§2: the most specific setting wins; for public-facing and financial actions the
    lowest matching level wins. Ties go to the lower level."""
    if not found:
        return DEFAULT_LEVEL
    action = ACTION_TYPES.get(action_type)
    if action is not None and action.sensitive:
        return min(s.level for s in found)
    top = max(specificity(s) for s in found)
    return min(s.level for s in found if specificity(s) == top)


def resolve(
    settings: Iterable[Setting],
    brand_id: UUID | None,
    department: str,
    channel: str | None,
    action_type: str,
) -> int:
    found = [s for s in settings if matches(s, brand_id, department, channel, action_type)]
    return pick(found, action_type)


def behaviour(action: ActionType, level: int) -> Behaviour:
    """What the gateway lets an agent do at this level (gateway.evaluate, step 4)."""
    if level <= 1:
        return "advisory"
    if level == 2:
        return "prepare"
    if level == 3 or level < action.allow_from_level:
        return "approval"
    if level == 4 or action.routine_only:
        return "approval" if action.never_routine else "routine"
    return "autonomous"


@dataclass(frozen=True)
class Change:
    """One place whose effective level changes. ``None`` fields mean "any other"."""

    brand_id: UUID | None
    department: str
    channel: str | None
    action_type: str
    before: int
    after: int
    before_behaviour: Behaviour
    after_behaviour: Behaviour

    @property
    def raises(self) -> bool:
        return self.after > self.before

    @property
    def unlocks(self) -> bool:
        """The AI may do more on its own than before."""
        return BEHAVIOURS.index(self.after_behaviour) > BEHAVIOURS.index(self.before_behaviour)


@dataclass(frozen=True)
class _Row:
    brand_id: UUID | None
    department: str | None
    channel: str | None
    action_type: str | None
    level: int


def preview(settings: Sequence[Setting], proposed: Proposed) -> list[Change]:
    """Every place where ``proposed`` changes the effective level, in a stable order.
    Always-human actions are left out: no level lets an agent request them."""
    after: list[Setting] = [s for s in settings if not proposed.same_scope(s)]
    after.append(
        _Row(
            proposed.brand_id,
            proposed.department,
            proposed.channel,
            proposed.action_type,
            proposed.level,
        )
    )
    return _changes(settings, after, proposed)


# The level a removal is previewed and acknowledged as (``digest``): no setting has it.
REMOVED = 0


def removal(s: Setting) -> Proposed:
    """Taking a setting away, as a proposal for its own scope (``preview_removal``)."""
    return Proposed(REMOVED, s.brand_id, s.department, s.channel, s.action_type)


def preview_removal(settings: Sequence[Setting], removed: Setting) -> list[Change]:
    """Every place whose effective level changes once ``removed`` no longer applies: the
    places it covers fall back on the broader settings (or the default)."""
    after = [s for s in settings if s is not removed]
    return _changes(settings, after, removal(removed))


def _changes(
    settings: Sequence[Setting], after: Sequence[Setting], scope: Proposed
) -> list[Change]:
    brands: set[UUID | None] = (
        {scope.brand_id}
        if scope.brand_id is not None
        else {None} | {s.brand_id for s in settings if s.brand_id is not None}
    )
    channels: set[str | None] = (
        {scope.channel}
        if scope.channel is not None
        else {None} | {s.channel for s in settings if s.channel is not None}
    )
    changes: list[Change] = []
    for action in ACTION_TYPES.values():
        if action.always_human or scope.action_type not in (None, action.key):
            continue
        for department in sorted(action.departments):
            if scope.department not in (None, department):
                continue
            for brand in sorted(brands, key=lambda b: (b is not None, str(b))):
                for channel in sorted(channels, key=lambda c: (c is not None, c or "")):
                    if not on_channel(channel, action.key):
                        continue  # its requests never come on that channel
                    old = resolve(settings, brand, department, channel, action.key)
                    new = resolve(after, brand, department, channel, action.key)
                    if old != new:
                        changes.append(
                            Change(
                                brand,
                                department,
                                channel,
                                action.key,
                                old,
                                new,
                                behaviour(action, old),
                                behaviour(action, new),
                            )
                        )
    return changes


def digest(proposed: Proposed, changes: Sequence[Change]) -> str:
    """Binds an acknowledgement to exactly the change and consequences that were shown."""
    body = {
        "proposed": {k: v and str(v) for k, v in asdict(proposed).items() if k != "level"}
        | {"level": proposed.level},
        "changes": [
            {k: (str(v) if isinstance(v, UUID) else v) for k, v in asdict(c).items()}
            for c in changes
        ],
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
