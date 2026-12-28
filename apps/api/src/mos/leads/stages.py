"""``lead-stage@1``: which stage a lead is in, worked out in code from its signals and what
a person learned when checking it. A stage a person set is never changed by the rule.

- won: the contact bought after they were first seen as a lead;
- lost: the check says what they can spend does not fit;
- ready: the check names what they need, they want it now or this month, the budget is
  not too low, and the brand can reach them (a contact with an address, or a chat);
- checking: they asked about buying (buying words, a sign-up, a note after a reply);
- watching: everything else (only interest words so far).

Booked is set when a call is booked (Lead Hunter part 3), never by this rule.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

RULE: Final = "lead-stage@1"
# Signal kinds that ask about buying itself.
STRONG: Final = frozenset(
    {
        "buying_words",
        "form_signup",
        "double_opt_in",
        "reply_note",
        "whatsapp_message",
        "person",
        "quiz_completed",
        "ad_form",
        "ad_chat",
    }
)


@dataclass(frozen=True)
class Facts:
    signal_kinds: frozenset[str]
    need: str | None
    timing: str
    budget: str
    reachable: bool
    bought_at: datetime | None
    first_seen_at: datetime


@dataclass(frozen=True)
class Decided:
    stage: str
    reason: str


def kinds(values: Iterable[str]) -> frozenset[str]:
    return frozenset(values)


def decide(facts: Facts) -> Decided:
    if facts.bought_at is not None and facts.bought_at >= facts.first_seen_at:
        return Decided("won", f"{RULE}: bought after they were first seen as a lead")
    if facts.budget == "too_low":
        return Decided("lost", f"{RULE}: the check says the budget does not fit")
    checked = bool(facts.need and facts.need.strip())
    soon = facts.timing in ("now", "this_month")
    if checked and soon and facts.budget != "too_low" and facts.reachable:
        return Decided(
            "ready", f"{RULE}: they need it {_when(facts.timing)} and you can reach them"
        )
    if facts.signal_kinds & STRONG:
        missing = _missing(checked, soon, facts.reachable)
        return Decided("checking", f"{RULE}: asked about buying; still to find out {missing}")
    return Decided("watching", f"{RULE}: only showed interest so far")


def _when(timing: str) -> str:
    return "now" if timing == "now" else "this month"


def _missing(checked: bool, soon: bool, reachable: bool) -> str:
    parts = []
    if not checked:
        parts.append("what they need")
    if not soon:
        parts.append("when they want it")
    if not reachable:
        parts.append("a way to reach them")
    if not parts:
        return "nothing more"
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]
