"""Drafts a month plan ("Plan my month", backlog 3.4.4) as the month kit workflow would, for
the browser tests (apps/web/e2e). The browser tests run without a workflow worker or a live
model, so a month plan asked for on the page stays "asked for"; this runs the workflow's own
steps on it with the scripted AI team of tests/test_month_kits.py and the strategy writer
made active, as that test's fixture does. Test data only; not part of the product.

    uv run python -m tests.e2e_month_kit <org id> <brand id> <kit id>

The ideas step runs when the business has research findings, and the strategy step unless an
approved strategy already covers the month. Prints ``<status> <kit id> <month>`` on its last
line.
"""

import asyncio
import sys
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.agents import registry
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.orchestration import agent_tasks
from mos.planning import month_kits
from tests.test_month_kits import Team, run_kit, strategists
from tests.test_monthly_plans import ACTIVE
from tests.test_opportunity_suggestions import analysts

TOPICS = (
    "Five weekend trips under three hours away",
    "What to pack for a monsoon trek",
    "A family's first hill station holiday",
    "How to book the best seat for less",
    "Three days in the hills: a ready plan",
    "Guest story: our rainy week in Munnar",
    "Travel tips nobody tells first-time flyers",
    "Last-minute long weekend ideas",
)
THEMES = (
    ("trips", "Trips", "Ready-made short trips people can book this month."),
    ("tips", "Tips", "Practical travel advice that saves time and money."),
)


class Studio(Team):
    """The scripted AI team, planning the month it is asked for: as many posts as wanted
    (eight at most), spread over the month and shared between the strategy's themes."""

    def _StrategyDraft(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        draft = super()._StrategyDraft(given)
        month = date.fromisoformat(given["period_start"])
        draft["title"] = f"Strategy for {month:%B %Y}"
        draft["pillars"] = [
            {"key": key, "name": name, "description": about, "mix_target_pct": 50}
            for key, name, about in THEMES
        ]
        return draft

    def _MonthlyPlan(self, given: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        month = date.fromisoformat(given["month"])
        keys = [p["key"] for p in given["pillars"]] or [None]
        wanted = min(int(given["entries_wanted"]), len(TOPICS))
        items = []
        for n in range(wanted):
            item = self._item(given, f"entry-{n}", 1, "instagram", pillar_key=keys[n % len(keys)])
            item["topic"] = TOPICS[n]
            item["format"] = "reel" if n % 3 == 2 else "carousel"
            item["day"] = (month + timedelta(days=4 + n * 3)).isoformat()
            items.append(item)
        return {"summary": "A month of short trips and travel tips.", "items": items}


def _activate() -> None:
    """The real definitions, with every agent a month plan uses active."""
    scripted = {d.id: d for d in [*analysts(), *strategists(active=True)]}
    for definition in ACTIVE.versions():
        scripted.setdefault(definition.id, definition)
    real = [d for d in registry.registry().versions() if d.id not in scripted]
    agents = registry.Registry(real + list(scripted.values()))
    agent_tasks.registry = lambda: agents  # type: ignore[attr-defined,assignment]


async def draft(org: UUID, brand: UUID, kit_id: UUID) -> str:
    _activate()
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    handles = cast(Any, SimpleNamespace(app_maker=maker))
    desk = cast(Any, SimpleNamespace(system=system, org=org))
    await run_kit(handles, desk, str(kit_id), Studio())
    async with tenant_session(system, maker) as session:
        kit = await month_kits.get(session, brand, kit_id)
        return f"{kit.status} {kit.id} {kit.month.isoformat()}"


if __name__ == "__main__":
    org_id, brand_id, kit = sys.argv[1:4]
    sys.stdout.write(asyncio.run(draft(UUID(org_id), UUID(brand_id), UUID(kit))) + "\n")
