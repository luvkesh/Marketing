"""How errors nobody handled are answered (``mos.core.errors``)."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from mos.core.errors import install_handlers


class _DatabaseError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("constraint violated")
        self.sqlstate = sqlstate


def _app() -> FastAPI:
    app = FastAPI()
    install_handlers(app)

    @app.post("/things/{sqlstate}")
    async def make(sqlstate: str) -> None:
        raise IntegrityError("INSERT INTO thing …", {"secret": "value"}, _DatabaseError(sqlstate))

    return app


async def test_a_unique_index_that_refuses_a_row_is_a_conflict_and_others_stay_errors() -> None:
    transport = ASGITransport(app=_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        twice = await client.post("/things/23505")
        assert (twice.status_code, twice.json()["code"]) == (409, "conflict")
        assert twice.headers["content-type"] == "application/problem+json"
        # A check or foreign key our code let through is our fault: logged, 500, no detail.
        for sqlstate in ("23514", "23503", "23502"):
            broken = await client.post(f"/things/{sqlstate}")
            assert (broken.status_code, broken.json()["code"]) == (500, "internal_error")
        for answer in (twice, broken):
            assert "INSERT" not in answer.text and "secret" not in answer.text
