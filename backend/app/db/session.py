"""Async SQLAlchemy engine and session management (SQLite dev / PostgreSQL prod)."""

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.models import Base

settings = get_settings()

engine = create_async_engine(settings.database_url, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_db() -> None:
    """Create database tables and apply lightweight SQLite column migrations."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if settings.database_url.startswith("sqlite"):
            cols = (await conn.execute(text("PRAGMA table_info(sources)"))).fetchall()
            col_names = {row[1] for row in cols}
            if "citation_count" not in col_names:
                await conn.execute(text("ALTER TABLE sources ADD COLUMN citation_count INTEGER"))


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield an async database session per request."""
    async with AsyncSessionLocal() as session:
        yield session
