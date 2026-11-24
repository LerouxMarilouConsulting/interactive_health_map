"""Connexion asynchrone à PostgreSQL/PostGIS et création du schéma."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

engine = create_async_engine(
    get_settings().database_url,
    pool_size=10,
    max_overflow=10,
    pool_pre_ping=True,
)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncIterator[AsyncSession]:
    """Dépendance FastAPI : une session par requête."""
    async with SessionFactory() as session:
        yield session


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Session transactionnelle pour les scripts ETL (commit à la sortie)."""
    async with SessionFactory() as session:
        async with session.begin():
            yield session


def specialty_index_ddl() -> list[str]:
    """Un index spatial par spécialité.

    La carte cherche toujours « les praticiens de TELLE spécialité autour d'un
    point ». Un index partiel par spécialité est petit et ne contient que les
    lignes utiles : sur un jeu d'essai de taille nationale, il s'est montré
    environ 7 fois plus rapide qu'un index unique (spécialité, position).
    """
    from app.referentiel import SPECIALTIES

    return [
        f"CREATE INDEX IF NOT EXISTS ix_practitioners_geom_{slug.replace('-', '_')} "
        f"ON practitioners USING gist (geom) WHERE specialty = '{slug}'"
        for slug in SPECIALTIES
    ]


# Mises à niveau des bases créées par une version antérieure : `create_all` ne
# modifie pas une table existante. Chaque instruction doit pouvoir être rejouée.
_MIGRATIONS = (
    # L'APL est conservé par millésime : l'année entre dans la clé primaire.
    """
    DO $$
    BEGIN
        IF (SELECT count(*) FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
            WHERE i.indrelid = 'access_scores'::regclass AND i.indisprimary) = 2 THEN
            ALTER TABLE access_scores DROP CONSTRAINT access_scores_pkey;
            ALTER TABLE access_scores ADD PRIMARY KEY (insee, specialty, year);
        END IF;
    END $$
    """,
)


async def init_schema() -> None:
    """Crée extensions, tables et index. Idempotent."""
    from app import models  # noqa: F401  (enregistre les tables)

    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await conn.run_sync(Base.metadata.create_all)
        for ddl in _MIGRATIONS:
            await conn.execute(text(ddl))
        for ddl in specialty_index_ddl():
            await conn.execute(text(ddl))
