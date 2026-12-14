"""The business state machine (ORCHESTRATION_DESIGN.md §3, diagrams/04-marketing-workflow.md).
Pure: no database, so every edge and guard rule is tested directly."""

from dataclasses import dataclass
from typing import Final

MAIN_PATH: Final = (
    "draft",
    "planned",
    "assigned",
    "in_progress",
    "qa_review",
    "revision_required",
    "approved",
    "awaiting_approval",
    "scheduled",
    "executing",
    "completed",
    "measuring",
    "optimizing",
    "archived",
)
SIDE_STATES: Final = ("blocked", "paused", "failed", "rejected", "cancelled")
STATES: Final = MAIN_PATH + SIDE_STATES

TERMINAL: Final = frozenset({"archived", "failed", "rejected", "cancelled"})
# Holding states: work stops, and resuming returns to the state held before.
HOLDS: Final = frozenset({"blocked", "paused"})
ACTIVE: Final = frozenset(STATES) - TERMINAL - HOLDS

EDGES: Final[dict[str, frozenset[str]]] = {
    "draft": frozenset({"planned"}),
    "planned": frozenset({"assigned"}),
    "assigned": frozenset({"in_progress"}),
    "in_progress": frozenset({"qa_review"}),
    "qa_review": frozenset({"approved", "revision_required", "rejected"}),
    "revision_required": frozenset({"in_progress"}),
    # The Action Gateway may need a person's approval before anything is scheduled.
    "approved": frozenset({"awaiting_approval", "scheduled", "executing"}),
    "awaiting_approval": frozenset({"approved", "rejected"}),
    "scheduled": frozenset({"executing"}),
    "executing": frozenset({"completed", "failed"}),
    "completed": frozenset({"measuring", "archived"}),
    "measuring": frozenset({"optimizing", "archived"}),
    "optimizing": frozenset({"archived"}),
}

# Guards checked by the service, which can read the database.
NEEDS_REVIEWER_NOT_CREATOR: Final = frozenset({("qa_review", "approved")})
NEEDS_PERSON_APPROVAL: Final = frozenset({("awaiting_approval", "approved")})
NEEDS_ALLOWED_ACTION: Final = frozenset({("approved", "scheduled"), ("approved", "executing")})
NEEDS_VERIFICATION: Final = frozenset({("executing", "completed")})
NEEDS_REASON: Final = frozenset(
    {"blocked", "paused", "cancelled", "rejected", "failed", "revision_required"}
)

# Loop guards (ORCHESTRATION_DESIGN.md §6).
MAX_TASKS_PER_WORKFLOW: Final = 200
MAX_DEPTH: Final = 6
MAX_REVISIONS: Final = 3


class InvalidTransitionError(ValueError):
    def __init__(self, current: str, target: str, why: str) -> None:
        super().__init__(f"{current} → {target}: {why}")
        self.current = current
        self.target = target
        self.why = why


@dataclass(frozen=True)
class Move:
    target: str
    # What a hold must restore on resume, or None when leaving or not entering a hold.
    held_from: str | None


def plan(current: str, target: str, held_from: str | None) -> Move:
    """Where ``target`` is reachable from ``current``, the move to make; else an error.
    ``held_from`` is the state saved when the entity entered a hold."""
    if target not in STATES:
        raise InvalidTransitionError(current, target, "unknown state")
    if current in TERMINAL:
        raise InvalidTransitionError(current, target, f"{current} is final")
    if target == current:
        raise InvalidTransitionError(current, target, "already in this state")
    if current in HOLDS:
        if target == "cancelled":
            return Move(target, None)
        if target == held_from:
            return Move(target, None)
        raise InvalidTransitionError(
            current, target, f"a {current} item can only resume to {held_from} or be cancelled"
        )
    if target in HOLDS or target == "cancelled":
        return Move(target, current if target in HOLDS else None)
    if target not in EDGES.get(current, frozenset()):
        raise InvalidTransitionError(current, target, "not an allowed step")
    return Move(target, None)
