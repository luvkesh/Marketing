"""Database engine, ORM base and tenant-scoped sessions.

Tenant isolation is enforced by Postgres row-level security (ADR-004). Every
transaction that touches tenant data must run inside :func:`tenant_session`, which
sets ``app.org_id`` / ``app.user_id`` with ``set_config(..., is_local => true)`` so
the setting dies with the transaction. Without it, RLS returns zero rows.
"""

import atexit
import gc
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, MetaData, event, func, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from mos.core.config import get_settings
from mos.core.ids import uuid7

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Values the database sets on a write (``updated_at``'s ``onupdate``, server defaults)
    # come back with the statement. Otherwise an UPDATE leaves them expired, and reading
    # one afterwards is a lazy load, which an async session cannot do: the route that
    # returns ``updated_at`` after changing a row failed with ``MissingGreenlet`` (500).
    __mapper_args__ = {"eager_defaults": True}  # noqa: RUF012 (SQLAlchemy reads it as is)


class IdMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def brand_fk(column: str = "brand_id") -> ForeignKeyConstraint:
    """Composite FK for brand-scoped tables: the database guarantees the same organization.

    Plain foreign keys are checked without row-level security, so a single-column FK to
    ``brand.id`` could reference another organization's brand.
    """
    return ForeignKeyConstraint(
        ["organization_id", column], ["brand.organization_id", "brand.id"], ondelete="CASCADE"
    )


@dataclass(frozen=True)
class OrgContext:
    """Who is acting, and in which organization. Required by every tenant repository."""

    org_id: UUID
    actor_type: str  # user | agent | system | connector | platform
    actor_id: UUID | None
    user_id: UUID | None = None
    role: str | None = None
    permissions: frozenset[str] = field(default_factory=frozenset)
    brand_ids: frozenset[UUID] | None = None  # None = all brands in the org


# Every engine that has connected in this process (weakly held, so a dropped engine goes).
_engines: "weakref.WeakSet[Engine]" = weakref.WeakSet()


@event.listens_for(Engine, "engine_connect")
def _remember_engine(conn: Connection) -> None:
    _engines.add(conn.engine)


@atexit.register
def release_statement_caches() -> None:
    """Empty every engine's compiled statement cache while the interpreter is whole.

    A cached statement keeps the bound values of its first run, and a datetime that
    pydantic parsed from text carries pydantic-core's own ``TzInfo``. Freeing such a
    datetime in Python's last garbage collection, after modules are torn down, crashes the
    process with a segmentation fault (exit 139) once its work is done: the CI integration
    step did this at random after every test had passed (gdb: ``datetime_dealloc`` into
    ``_pydantic_core`` under ``finalize_modules``). Exit handlers run before that teardown,
    so the values are freed here instead. Running it earlier only costs a recompile.
    """
    for engine in list(_engines):
        engine.clear_compiled_cache()
    gc.collect()


_time_limited: "weakref.WeakSet[Engine]" = weakref.WeakSet()


def limit_statement_time(engine: AsyncEngine, seconds: float) -> AsyncEngine:
    """Have Postgres cancel any statement on this engine's connections that runs longer.

    Without a limit, one slow query (a missing index, a lock held elsewhere) keeps its
    connection for as long as it likes, and a handful of them use up the pool and stop the
    whole API. Set on each new connection, so call it before the engine first connects.
    Idempotent; ``seconds`` of 0 sets no limit.
    """
    sync = engine.sync_engine
    if seconds <= 0 or sync in _time_limited:
        return engine
    _time_limited.add(sync)
    milliseconds = int(seconds * 1000)

    @event.listens_for(sync, "connect")
    def _limit(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            # For the session, not the transaction: it holds for the connection's life.
            cursor.execute(
                "SELECT set_config('statement_timeout', $1, false)", (str(milliseconds),)
            )
        finally:
            cursor.close()

    return engine


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(
        str(get_settings().database_url), pool_pre_ping=True, hide_parameters=True
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def set_tenant(session: AsyncSession, org_id: UUID | None, user_id: UUID | None) -> None:
    await session.execute(
        text("SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :usr, true)"),
        {"org": str(org_id) if org_id else "", "usr": str(user_id) if user_id else ""},
    )


@asynccontextmanager
async def tenant_session(
    ctx: OrgContext, maker: async_sessionmaker[AsyncSession] | None = None
) -> AsyncIterator[AsyncSession]:
    """One transaction scoped to ``ctx.org_id``. Commits on success, rolls back on error."""
    maker = maker or get_sessionmaker()
    async with maker() as session, session.begin():
        await set_tenant(session, ctx.org_id, ctx.user_id)
        yield session


@asynccontextmanager
async def stepped_session(
    ctx: OrgContext, maker: async_sessionmaker[AsyncSession] | None = None
) -> AsyncIterator[AsyncSession]:
    """Like :func:`tenant_session`, but the work may be committed part way with
    :func:`commit_step`: an outside send commits "it is being sent" before the platform is
    called, so a worker that dies during the call leaves a record a retry can see, instead
    of a rolled-back transaction that looks never tried (t5-02). Commits what is left on
    success; an error rolls back only the work since the last step."""
    maker = maker or get_sessionmaker()
    async with maker() as session:
        await set_tenant(session, ctx.org_id, ctx.user_id)
        yield session
        await session.commit()


async def commit_step(session: AsyncSession, ctx: OrgContext) -> None:
    """Commit a :func:`stepped_session`'s work so far and scope the next transaction to the
    same organization again (the tenant setting dies with each transaction)."""
    await session.commit()
    await set_tenant(session, ctx.org_id, ctx.user_id)


@asynccontextmanager
async def user_session(
    user_id: UUID, maker: async_sessionmaker[AsyncSession] | None = None
) -> AsyncIterator[AsyncSession]:
    """Transaction with only ``app.user_id`` set: sees the user's own memberships and orgs."""
    maker = maker or get_sessionmaker()
    async with maker() as session, session.begin():
        await set_tenant(session, None, user_id)
        yield session
