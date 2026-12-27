"""t5-01: every "as the person who asked" flow refuses a person who lost the brand, before
any step runs (the after_approval savepoints then hold the post or page)."""

from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from mos.core.db import OrgContext
from mos.core.errors import ProblemError
from mos.core.storage import ObjectStore
from mos.creative import auto_posts, photo_posts
from mos.website import trend_flow


def person(brand_ids: frozenset[Any] | None) -> OrgContext:
    return OrgContext(
        uuid4(),
        "user",
        uuid4(),
        user_id=uuid4(),
        role="marketer",
        permissions=frozenset({"creative.write", "actions.execute"}),
        brand_ids=brand_ids,
    )


@pytest.mark.parametrize("flow", ["auto", "photo", "trend"])
async def test_a_person_without_the_brand_is_refused(flow: str) -> None:
    row: Any = SimpleNamespace(brand_id=uuid4())
    ctx = person(frozenset({uuid4()}))
    session = cast(AsyncSession, None)
    with pytest.raises(ProblemError) as caught:
        if flow == "auto":
            await auto_posts.proceed(session, ctx, row)
        elif flow == "photo":
            await photo_posts.proceed(session, ctx, row)
        else:
            await trend_flow.proceed(session, ctx, cast(ObjectStore, None), row)
    assert (caught.value.status, caught.value.code) == (403, "brand_access_lost")
