"""Cache Redis, facultatif : si Redis est absent ou en panne, l'API calcule."""
import hashlib
import logging

import redis.asyncio as redis
from redis.exceptions import RedisError

log = logging.getLogger(__name__)

# Incrémenter quand le format des valeurs mises en cache change.
PREFIX = "dm:v2:"


class Cache:
    def __init__(self, url: str, ttl: int):
        self._client = redis.from_url(url) if url else None
        self._ttl = ttl

    @staticmethod
    def key(*parts: object) -> str:
        raw = "|".join("" if p is None else str(p) for p in parts)
        return PREFIX + hashlib.sha256(raw.encode()).hexdigest()

    async def get(self, key: str) -> bytes | None:
        if not self._client:
            return None
        try:
            return await self._client.get(key)
        except (RedisError, OSError) as exc:
            log.warning("cache indisponible en lecture : %s", exc)
            return None

    async def set(self, key: str, value: bytes) -> None:
        if not self._client:
            return
        try:
            await self._client.set(key, value, ex=self._ttl)
        except (RedisError, OSError) as exc:
            log.warning("cache indisponible en écriture : %s", exc)

    async def clear(self) -> int:
        """Vide les résultats en cache. À appeler après un import de données."""
        if not self._client:
            return 0
        deleted = 0
        try:
            async for key in self._client.scan_iter(match=PREFIX + "*", count=500):
                deleted += await self._client.delete(key)
        except (RedisError, OSError) as exc:
            log.warning("cache indisponible : %s", exc)
        return deleted

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
