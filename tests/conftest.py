"""Fixtures communes. Les tests d'intégration exigent une base PostGIS dédiée.

Par défaut : postgresql+asyncpg://desertmed:desertmed@localhost:5432/desertmed_test
(surchargeable par TEST_DATABASE_URL). Les tables y sont détruites et
recréées : le nom de la base doit se terminer par « _test ».
"""
import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://desertmed:desertmed@localhost:5432/desertmed_test",
)
if not TEST_DATABASE_URL.rsplit("/", 1)[-1].split("?")[0].endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL doit désigner une base dont le nom finit par « _test »")

# À définir avant tout import de l'application.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["REDIS_URL"] = ""
os.environ["COOKIE_SECURE"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.database import Base, engine, init_schema  # noqa: E402
from app.main import app  # noqa: E402


async def _recreate_schema() -> None:
    from app import models  # noqa: F401
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await conn.run_sync(Base.metadata.drop_all)
    await init_schema()


@pytest.fixture(scope="session")
def client():
    """Client HTTP de test. Tout le code asynchrone tourne dans sa boucle :
    utiliser `client.portal.call(fonction_async, ...)` pour l'appeler."""
    with TestClient(app) as test_client:
        try:
            test_client.portal.call(_recreate_schema)
        except Exception as exc:  # base injoignable
            pytest.skip(f"Base de test indisponible : {exc}")
        yield test_client


@pytest.fixture(scope="session")
def run(client):
    return client.portal.call
