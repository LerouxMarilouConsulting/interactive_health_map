"""Application FastAPI. Toutes les routes sont sous /api.

Documentation interactive : /api/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.cache import Cache
from app.config import get_settings
from app.database import engine
from app.routers import admin, deserts, meta


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.cache = Cache(settings.redis_url, settings.cache_ttl_seconds)
    yield
    await app.state.cache.close()
    await engine.dispose()


app = FastAPI(
    title="Déserts médicaux — API",
    description=(
        "Cartographie de l'accès aux soins par commune. Chaque clé API est "
        "limitée aux régions de sa licence.\n\n"
        "Authentification : en-tête `X-API-Key`."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)

app.include_router(meta.router)
app.include_router(deserts.router)
app.include_router(admin.router)
