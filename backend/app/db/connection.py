import asyncpg

from app.core.config import database_settings


async def create_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        **database_settings(), min_size=0, max_size=5, timeout=3, command_timeout=3
    )


async def vector_version(pool: asyncpg.Pool) -> str | None:
    return await pool.fetchval(
        "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
    )
