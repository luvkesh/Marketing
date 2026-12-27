"""How errors nobody handled are answered (``mos.core.errors``)."""

from datetime import date, timedelta

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError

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
        if sqlstate == "overflow":
            error.__cause__ = OverflowError("value out of int64 range")
        raise DataError("INSERT INTO thing …", {"secret": "value"}, error)

    @app.get("/slow/{sqlstate}")
    async def slow(sqlstate: str) -> None:
        raise DBAPIError("SELECT pg_sleep(60)", {"secret": "value"}, _DatabaseError(sqlstate))

    @app.get("/dates")
    async def dates() -> str:
        return (date.max + timedelta(days=1)).isoformat()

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
        # A number too large for its column, or a date past the calendar's ends.
        for kind in ("22003", "22008", "overflow"):
            beyond = await client.post(f"/texts/{kind}")
            assert (beyond.status_code, beyond.json()["code"]) == (422, "out_of_range")
        assert (await client.get("/dates")).json()["code"] == "out_of_range"
        other = await client.post("/texts/22012")
        assert (other.status_code, other.json()["code"]) == (500, "internal_error")
        # A problem that quotes such text can still be written.
        quoted = await client.get("/quoted")
        assert (quoted.status_code, quoted.json()["code"]) == (422, "unknown_kpi")


async def test_a_statement_stopped_at_the_time_limit_asks_the_caller_to_try_again() -> None:
    transport = ASGITransport(app=_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        stopped = await client.get("/slow/57014")
        assert (stopped.status_code, stopped.json()["code"]) == (503, "query_timeout")
        assert stopped.headers["retry-after"] == "5"
        assert stopped.headers["content-type"] == "application/problem+json"
        assert "pg_sleep" not in stopped.text
        assert "secret" not in stopped.text
        # Any other database failure (a lost connection) is still a server error.
        other = await client.get("/slow/08006")
        assert (other.status_code, other.json()["code"]) == (500, "internal_error")


async def test_a_transaction_rolled_back_by_a_concurrent_one_asks_the_caller_to_retry() -> None:
    transport = ASGITransport(app=_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # A deadlock or a serialization failure: nothing was written, so the same request
        # again is expected to go through.
        for sqlstate in ("40P01", "40001"):
            busy = await client.get(f"/slow/{sqlstate}")
            assert (busy.status_code, busy.json()["code"]) == (503, "try_again")
            assert busy.headers["retry-after"] == "1"
            assert busy.headers["content-type"] == "application/problem+json"
            assert "pg_sleep" not in busy.text
            assert "secret" not in busy.text
