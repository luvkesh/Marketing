from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.api.bi_routes import router as bi_router
from mos.api.objective_routes import router as objective_router
from mos.api.routes import router as api_router
from mos.core.config import Settings, get_settings
from mos.core.db import get_sessionmaker
from mos.core.errors import install_handlers
from mos.core.health import CheckFn, build_router
from mos.iam.auth import TokenVerifier, verifier_from_settings


def create_app(
    settings: Settings | None = None,
    checks: dict[str, CheckFn] | None = None,
    *,
    verifier: TokenVerifier | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="AI Marketing & Growth OS API", version="0.1.0")
    app.state.settings = settings
    app.state.verifier = verifier or verifier_from_settings(settings)
    app.state.sessionmaker = maker or get_sessionmaker()
    install_handlers(app)
    app.include_router(build_router(settings, checks))
    app.include_router(api_router)
    app.include_router(bi_router)
    app.include_router(objective_router)
    return app


app = create_app()
