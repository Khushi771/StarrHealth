import asyncio

import asyncpg
from fastapi import APIRouter, HTTPException, Request

from app.db.connection import vector_version

router = APIRouter()


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    try:
        async with asyncio.timeout(3):
            version = await vector_version(request.app.state.pool)
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
        raise HTTPException(503, "Database unavailable") from None

    if not version:
        raise HTTPException(503, "pgvector is missing")

    return {"status": "healthy", "database": "connected", "pgvector": version}
