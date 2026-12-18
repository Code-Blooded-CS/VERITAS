"""VERITAS FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize relational tables on application startup."""
    await init_db()
    yield


def create_app() -> FastAPI:
    """Construct and configure the FastAPI instance."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)

    @app.api_route("/", methods=["GET", "HEAD"], tags=["root"])
    async def root() -> dict[str, str]:
        """Return basic service metadata for root URL health probes."""
        return {
            "service": settings.app_name,
            "status": "ok",
            "health": "/api/v1/health",
            "docs": "/docs",
        }

    return app


app = create_app()
