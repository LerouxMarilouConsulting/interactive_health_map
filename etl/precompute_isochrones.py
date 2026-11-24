"""Précalcule les isochrones des communes et les stocke en base.

    python -m etl.precompute_isochrones --region 76
    python -m etl.precompute_isochrones --minutes 10 20 30 --transport driving
    python -m etl.precompute_isochrones --force        # recalcule l'existant

Le traitement est reprenable : il enregistre au fil de l'eau et, relancé,
ne calcule que ce qui manque. Une commune en échec n'arrête pas le lot ;
relancer la commande la retente.

Avec OpenRouteService (quota et débit limités), utiliser --concurrency 1 et
procéder région par région.
"""
import argparse
import asyncio
import json

import httpx
from sqlalchemy import text
from tqdm import tqdm

from app.config import get_settings
from app.database import engine, session_scope
from app.isochrones import MAX_CONTOURS, Fetcher, get_fetcher
from app.referentiel import REGIONS, TRANSPORTS
from etl.common import chunked, clear_cache, with_retries

CHUNK = 200

# Communes du périmètre auxquelles il manque au moins une des durées demandées.
PENDING = """
    SELECT c.insee, ST_X(c.centroid), ST_Y(c.centroid)
    FROM communes c
    WHERE {scope}
      AND ({force} OR (
          SELECT count(*) FROM commune_isochrones i
          WHERE i.insee = c.insee AND i.transport = :transport
            AND i.minutes = ANY(CAST(:minutes AS int[]))
      ) < :expected)
    ORDER BY c.insee
"""

# La simplification peut produire un polygone invalide : on le répare.
UPSERT = text("""
    INSERT INTO commune_isochrones (insee, transport, minutes, geom, computed_at)
    VALUES (:insee, :transport, CAST(:minutes AS int),
            ST_Multi(ST_CollectionExtract(ST_MakeValid(
                ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)), 3)),
            now())
    ON CONFLICT (insee, transport, minutes)
    DO UPDATE SET geom = EXCLUDED.geom, computed_at = now()
""")


async def pending_communes(region: str | None, minutes: list[int], transport: str, force: bool) -> list:
    sql = PENDING.format(scope="c.region = :region" if region else "TRUE",
                         force="TRUE" if force else "FALSE")
    params = {"transport": transport, "minutes": minutes, "expected": len(minutes)}
    if region:
        params["region"] = region
    async with session_scope() as session:
        return (await session.execute(text(sql), params)).all()


async def precompute(client: httpx.AsyncClient, fetch: Fetcher, region: str | None,
                     minutes: list[int], transport: str, concurrency: int, force: bool) -> dict:
    todo = await pending_communes(region, minutes, transport, force)
    semaphore = asyncio.Semaphore(concurrency)
    done = failed = 0

    async def one(insee: str, lon: float, lat: float) -> list[dict]:
        async with semaphore:
            try:
                contours = await with_retries(lambda: fetch(client, lon, lat, minutes, transport), attempts=3)
            except (httpx.HTTPError, KeyError, ValueError):
                return []
        return [
            {"insee": insee, "transport": transport, "minutes": m, "geom": json.dumps(geom)}
            for m, geom in contours.items() if m in minutes and geom.get("coordinates")
        ]

    progress = tqdm(total=len(todo), desc="Communes")
    for chunk in chunked(todo, CHUNK):
        results = await asyncio.gather(*(one(*commune) for commune in chunk))
        rows = [row for result in results for row in result]
        if rows:
            async with session_scope() as session:
                await session.execute(UPSERT, rows)
        failed += sum(not result for result in results)
        done += sum(bool(result) for result in results)
        progress.update(len(chunk))
    progress.close()
    return {"pending": len(todo), "done": done, "failed": failed}


async def main(args: argparse.Namespace) -> None:
    fetch = get_fetcher()
    print(f"Service : {get_settings().isochrone_provider} — {args.transport}, {args.minutes} min")
    async with httpx.AsyncClient(timeout=120) as client:
        result = await precompute(client, fetch, args.region, args.minutes, args.transport,
                                  args.concurrency, args.force)
    print(f"✓ {result['done']} communes calculées sur {result['pending']} à traiter")
    if result["failed"]:
        print(f"⚠ {result['failed']} communes en échec. Relancer la commande les retente ; celles qui "
              "n'ont aucune route à proximité de leur centre (îles, haute montagne) resteront sans isochrone.")
    await clear_cache()
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", choices=sorted(REGIONS), help="code région INSEE (défaut : toutes)")
    parser.add_argument("--minutes", nargs="+", type=int, default=[10, 20, 30])
    parser.add_argument("--transport", choices=TRANSPORTS, default="driving")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--force", action="store_true", help="recalculer aussi l'existant")
    arguments = parser.parse_args()
    if not 1 <= len(arguments.minutes) <= MAX_CONTOURS:
        parser.error(f"entre 1 et {MAX_CONTOURS} durées par lancement")
    if any(not 5 <= m <= 60 for m in arguments.minutes):
        parser.error("durées comprises entre 5 et 60 minutes")
    asyncio.run(main(arguments))
