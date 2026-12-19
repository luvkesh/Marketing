"""Engines' statement caches are emptied before the interpreter tears its modules down.

A cached statement keeps the values bound on its first run. A datetime that pydantic
parsed from text carries pydantic-core's ``TzInfo``, and freeing one in Python's final
garbage collection crashed the CI integration step with exit 139 after every test passed.
``mos.core.db.release_statement_caches`` runs at exit and frees them while it is safe.
"""

import gc
from datetime import datetime

import pytest
from pydantic import BaseModel
from pydantic_core import TzInfo
from sqlalchemy import literal, select
from sqlalchemy.sql.elements import BindParameter

from mos.core import db
from tests.conftest import DbHandles


class _Stamp(BaseModel):
    at: datetime


def _cached_pydantic_datetimes() -> int:
    gc.collect()
    return sum(
        1
        for o in gc.get_objects()
        if type(o) is BindParameter
        and isinstance(o.__dict__.get("value"), datetime)
        and type(o.__dict__["value"].tzinfo) is TzInfo
    )


@pytest.mark.integration
async def test_a_cached_pydantic_datetime_is_freed_by_the_exit_handler(
    test_db: DbHandles,
) -> None:
    at = _Stamp.model_validate_json('{"at": "2026-12-19T03:00:00Z"}').at
    assert type(at.tzinfo) is TzInfo
    async with test_db.app_engine.connect() as conn:
        assert (await conn.execute(select(literal(at)))).scalar_one() == at
    del at
    assert _cached_pydantic_datetimes() >= 1  # the cache holds it past the query

    db.release_statement_caches()

    assert _cached_pydantic_datetimes() == 0
