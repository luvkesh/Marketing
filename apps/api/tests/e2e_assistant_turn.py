"""Answers the brand's waiting chat message as the AssistantTurn workflow would, for the
browser tests (apps/web/e2e/assistant.spec.ts). Browser tests run no worker and no live model:
this runs the real turn (``mos.orchestration.assistant_turn.run``: the person's role and
permissions now, the catalogues, the reply's checks) with a scripted model, as
tests/test_assistant.py does, or ends the turn as a failed workflow does. Test data only; not
part of the product.

    uv run python -m tests.e2e_assistant_turn <org id> <brand id> <answer|held|setting|fail>

- ``answer``: a page to open (Calendar) and a request to confirm (ask the research agent);
- ``held``: a figure no tool showed, so the person gets the plain held sentence;
- ``setting``: pausing, which needs the second sign-in step, so it becomes a link to Pause;
- ``fail``: the model stayed unavailable.

Prints ``<status> <reply id>`` on its last line.
"""

import asyncio
import sys
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

import mos.registry  # noqa: F401 (every model, so foreign keys resolve)
from mos.assistant.models import AssistantConversation, AssistantMessage
from mos.core.db import OrgContext, get_sessionmaker, tenant_session
from mos.orchestration import assistant_turn
from tests.test_assistant import Scripted, services

QUESTION = "How is monsoon travel demand changing?"

REPLIES: dict[str, dict[str, Any]] = {
    "answer": {
        "text": (
            "Your content calendar shows what will be posted and when. I can also ask the "
            "research agent about monsoon travel demand for you."
        ),
        "destination": {"key": "calendar"},
        "proposals": [
            {
                "action": "research.ask",
                "args": [{"name": "question", "value": QUESTION}],
                "summary": "Ask the research agent.",
            }
        ],
    },
    "held": {"text": "You had 12,450 visits last week, a great result."},
    "setting": {
        "text": "You can pause the AI for this brand on its own page.",
        "proposals": [
            {
                "action": "pause.change",
                "args": [{"name": "scope", "value": "brand"}],
                "summary": "Pause this brand.",
            }
        ],
    },
}


async def reply(org: UUID, brand: UUID, mode: str) -> str:
    if mode not in (*REPLIES, "fail"):
        raise SystemExit(f"unknown mode {mode!r}")
    maker = get_sessionmaker()
    system = OrgContext(org_id=org, actor_type="system", actor_id=None)
    async with tenant_session(system, maker) as session:
        waiting = await session.scalar(
            select(AssistantMessage.id)
            .join(
                AssistantConversation, AssistantConversation.id == AssistantMessage.conversation_id
            )
            .where(
                AssistantMessage.organization_id == org,
                AssistantConversation.brand_id == brand,
                AssistantMessage.status == "pending",
            )
            .order_by(AssistantMessage.created_at.desc())
            .limit(1)
        )
    if waiting is None:
        raise SystemExit("no message waits for a reply")
    now = datetime.now(UTC)
    async with tenant_session(system, maker) as session:
        if mode == "fail":
            step = await assistant_turn.fail(session, system, waiting, "model_unavailable", now=now)
        else:
            step = await assistant_turn.run(
                session,
                system,
                services(Scripted(REPLIES[mode])),
                waiting,
                final_attempt=True,
                now=now,
            )
    return f"{step.status} {waiting}"


if __name__ == "__main__":
    org, brand, mode = sys.argv[1:4]
    sys.stdout.write(asyncio.run(reply(UUID(org), UUID(brand), mode)) + "\n")
