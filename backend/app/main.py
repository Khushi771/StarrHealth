import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api import audit, evaluation, network, queue
from app.api.claims import router as claims_router
from app.api.health import router
from app.api.policies import router as policy_router
from app.core.config import SoapSettings
from app.db.claims import initialize
from app.db.connection import create_pool
from app.services.policies import PolicyClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = SoapSettings.from_env()
    pool = await create_pool()
    app.state.pool = pool
    try:
        await initialize(pool)
        async with httpx.AsyncClient(timeout=settings.timeout_seconds) as http:
            app.state.policies = PolicyClient(http, settings)
            yield
    finally:
        await pool.close()


app = FastAPI(title="StarrHealth", lifespan=lifespan)
app.include_router(router)
app.include_router(policy_router)
app.include_router(claims_router)

app.include_router(network.router)
app.include_router(queue.router)
app.include_router(audit.router)
if os.getenv("ENABLE_EVAL", "").lower() in {"1", "true"}:
    app.include_router(evaluation.router)
