from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router
from app.db.connection import create_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = await create_pool()
    app.state.pool = pool
    try:
        yield
    finally:
        await pool.close()


app = FastAPI(title="StarrHealth", lifespan=lifespan)
app.include_router(router)
