"""Utilitaires partagés par les scripts d'import."""
import asyncio
from collections.abc import Awaitable, Callable, Iterable, Iterator
from typing import TypeVar

import httpx

from app.cache import Cache
from app.config import get_settings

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
