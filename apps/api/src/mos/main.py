from fastapi import FastAPI

from mos.core.config import Settings, get_settings
from mos.core.health import CheckFn, build_router


def create_app(
    settings: Settings | None = None, checks: dict[str, CheckFn] | None = None
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="AI Marketing & Growth OS API", version="0.1.0")
    app.include_router(build_router(settings, checks))
    return app


app = create_app()
