"""How errors nobody handled are answered (``mos.core.errors``)."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import DataError, IntegrityError

from mos.core.errors import ProblemError, install_handlers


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

    @app.post("/texts/{sqlstate}")
    async def store(sqlstate: str) -> None:
        error = _DatabaseError(sqlstate)
        if sqlstate == "client":
            # asyncpg refuses text it cannot encode before it reaches the server.
            try:
                "\ud800".encode()
            except UnicodeEncodeError as exc:
                error.__cause__ = exc
        raise DataError("INSERT INTO thing …", {"secret": "value"}, error)

    @app.get("/quoted")
    async def quoted() -> None:
        raise ProblemError(422, "unknown_kpi", "unknown KPI '\ud800x'")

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
            assert "INSERT" not in answer.text
            assert "secret" not in answer.text


async def test_text_the_database_cannot_store_is_the_callers_error() -> None:
    transport = ASGITransport(app=_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # A NUL character in text or in JSON, or text that is not valid Unicode.
        for kind in ("22021", "22P05", "client"):
            refused = await client.post(f"/texts/{kind}")
            assert (refused.status_code, refused.json()["code"]) == (422, "invalid_text")
            assert "INSERT" not in refused.text
            assert "secret" not in refused.text
        overflow = await client.post("/texts/22003")
        assert (overflow.status_code, overflow.json()["code"]) == (500, "internal_error")
        # A problem that quotes such text can still be written.
        quoted = await client.get("/quoted")
        assert (quoted.status_code, quoted.json()["code"]) == (422, "unknown_kpi")
