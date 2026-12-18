"""Health and diagnostics endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.api_route("/health", methods=["GET", "HEAD"])
async def health_check(db: AsyncSession = Depends(get_db)) -> dict:
    """Return service, database, and configured provider status."""
    settings = get_settings()
    await db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.app_env,
        "database": "connected",
        "redis_configured": bool(settings.redis_url),
        "providers": {
            "gemini": bool(settings.gemini_api_key),
            "openai": bool(settings.openai_api_key),
            "semantic_scholar": bool(settings.s2_api_key),
            "uspto": bool(settings.uspto_api_key),
        },
    }
