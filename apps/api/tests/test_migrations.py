import asyncio

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from mos.core.config import get_settings
from tests.conftest import _recreate_database

pytestmark = pytest.mark.integration


async def test_migrations_upgrade_downgrade_upgrade() -> None:
    base = make_url(str(get_settings().migration_database_url))
    name = f"{base.database}_migrations"
    url = base.set(database=name).render_as_string(hide_password=False)
    await _recreate_database(url, name)
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = url
    await asyncio.to_thread(command.upgrade, cfg, "head")
    await asyncio.to_thread(command.downgrade, cfg, "base")
    await asyncio.to_thread(command.upgrade, cfg, "head")
