"""Utilitaires partagés par les scripts d'import."""
import asyncio
from collections.abc import Awaitable, Callable, Iterable, Iterator
from datetime import date
from typing import TypeVar

import httpx
from sqlalchemy import text

from app.cache import Cache
from app.config import get_settings
from app.database import session_scope

T = TypeVar("T")


def chunked(items: Iterable[T], size: int) -> Iterator[list[T]]:
    batch: list[T] = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


async def with_retries(call: Callable[[], Awaitable[T]], attempts: int = 4) -> T:
    """Relance un appel réseau qui échoue, avec une attente croissante."""
    for attempt in range(1, attempts + 1):
        try:
            return await call()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            client_error = (isinstance(exc, httpx.HTTPStatusError)
                            and exc.response.status_code < 500
                            and exc.response.status_code != 429)
            if attempt == attempts or client_error:
                raise
            await asyncio.sleep(2 ** attempt)
    raise AssertionError("inatteignable")


async def get_json(client: httpx.AsyncClient, url: str, params: dict):
    async def call():
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()

    return await with_retries(call)


async def clear_cache() -> None:
    """Les cartes en cache sont périmées dès qu'un import modifie les données."""
    settings = get_settings()
    cache = Cache(settings.redis_url, settings.cache_ttl_seconds)
    deleted = await cache.clear()
    await cache.close()
    if deleted:
        print(f"  cache vidé ({deleted} entrées)")


async def record_import(name: str, rows: int, source_date: date | None = None, details: str = "") -> None:
    """Note qu'un import a réussi (affiché dans le portail et par /api/sources)."""
    async with session_scope() as session:
        await session.execute(text("""
            INSERT INTO data_sources (name, imported_at, source_date, rows, details)
            VALUES (:name, now(), CAST(:source_date AS date), CAST(:rows AS int), :details)
            ON CONFLICT (name) DO UPDATE SET imported_at = now(), source_date = EXCLUDED.source_date,
                                             rows = EXCLUDED.rows, details = EXCLUDED.details
        """), {"name": name, "rows": rows, "source_date": source_date, "details": details[:300] or None})
