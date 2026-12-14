"""Quality checks on creative versions (backlog 4.4.1).

Approving master content needs a passing QA review of that exact version. The review
table and the deterministic check registry arrive with backlog 4.4.1; until then no version
has a review, so none has passed and approval is refused.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


async def passed(session: AsyncSession, subject_type: str, subject_id: UUID) -> bool:
    """Whether the newest QA review of the subject version passed."""
    del session, subject_type, subject_id
    return False
