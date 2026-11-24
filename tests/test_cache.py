"""Cache des cartes et garde-fou de durée. Le cache exige un Redis local
(REDIS_TEST_URL, par défaut redis://localhost:6379/15) ; sinon ces tests sont sautés."""
import asyncio
import os

import pytest

from app import scoring
from app.cache import Cache
from app.config import get_settings
from app.routers import deserts as deserts_router
from tests import data

REDIS_TEST_URL = os.environ.get("REDIS_TEST_URL", "redis://localhost:6379/15")


@pytest.fixture(scope="module")
def keys(client, run):
    return run(data.seed)


@pytest.fixture
def cache(client, run):
    async def connect():
        cache = Cache(REDIS_TEST_URL, ttl=60)
        try:
            await asyncio.wait_for(cache._client.ping(), timeout=1)
        except Exception:
            return None
        await cache.clear()
        return cache

    cache = run(connect)
    if cache is None:
        pytest.skip("Redis de test indisponible")
    previous, client.app.state.cache = client.app.state.cache, cache
    yield cache
    run(cache.clear)
    run(cache.close)
    client.app.state.cache = previous


@pytest.fixture
def database_calls(monkeypatch):
    calls = []
    original = deserts_router.load_map_data

    async def counting(session, query):
        calls.append(query)
        return await original(session, query)

    monkeypatch.setattr(deserts_router, "load_map_data", counting)
    return calls


def ask(client, key, **params):
    response = client.get("/api/deserts", params={"specialty": "generaliste", **params},
                          headers={"X-API-Key": key})
    assert response.status_code == 200, response.text
    return response.json()


def test_cache_round_trip_and_clear(cache, run):
    async def scenario():
        key = Cache.key("a", 1, None)
        assert await cache.get(key) is None
        await cache.set(key, b"valeur")
        assert await cache.get(key) == b"valeur"
        assert await cache.clear() == 1
        return await cache.get(key)

    assert run(scenario) is None


def test_threshold_and_horizon_reuse_the_cached_computation(client, keys, cache, database_calls):
    """Région 84 : aucun âge connu, donc un seul calcul pour tous les horizons."""
    first = ask(client, keys["admin"], region="84")
    assert len(database_calls) == 1
    assert ask(client, keys["admin"], region="84") == first
    stricter = ask(client, keys["admin"], region="84", threshold=5)
    assert stricter["stats"]["desert_communes"] == 1 and first["stats"]["desert_communes"] == 0
    later = ask(client, keys["admin"], region="84", years_ahead=10)
    assert later["communes"][0]["value"] < first["communes"][0]["value"]
    assert len(database_calls) == 1

    ask(client, keys["admin"], region="84", radius_km=20)
    assert len(database_calls) == 2


def test_known_ages_are_cached_per_horizon(client, keys, cache, database_calls):
    """Région 76 : un praticien a une année de naissance, le calcul dépend de l'horizon."""
    ask(client, keys["admin"], region="76")
    ask(client, keys["admin"], region="76", years_ahead=10)
    assert len(database_calls) == 2
    ask(client, keys["admin"], region="76", years_ahead=10, threshold=1)
    assert len(database_calls) == 2


def test_cache_is_not_shared_across_license_perimeters(client, keys, cache, database_calls):
    everything = ask(client, keys["admin"])
    regional = ask(client, keys["ars76"])
    assert len(database_calls) == 2
    assert len(everything["communes"]) == 5 and len(regional["communes"]) == 3


def test_api_works_when_redis_is_down(client, keys):
    previous = client.app.state.cache
    client.app.state.cache = Cache("redis://localhost:1/0", ttl=60)  # port fermé
    try:
        assert len(ask(client, keys["admin"], region="76")["communes"]) == 3
    finally:
        client.app.state.cache = previous


def test_slow_query_is_cut_off_with_a_clear_message(client, keys, monkeypatch):
    monkeypatch.setattr(scoring, "_RADIUS_SQL", scoring._RADIUS_SQL.replace("FROM c\n", "FROM c, pg_sleep(0.3)\n", 1))
    monkeypatch.setattr(get_settings(), "statement_timeout_ms", 50)
    response = client.get("/api/deserts", params={"specialty": "generaliste"},
                          headers={"X-API-Key": keys["admin"]})
    assert response.status_code == 504
    assert "filtrez sur une région" in response.json()["detail"]
    # La connexion reste utilisable ensuite.
    monkeypatch.undo()
    assert client.get("/api/deserts", params={"specialty": "generaliste"},
                      headers={"X-API-Key": keys["admin"]}).status_code == 200
