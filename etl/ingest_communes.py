"""Charge les communes (contour, centre, population, région) depuis geo.api.gouv.fr.

    python -m etl.ingest_communes

Le téléchargement se fait département par département : chaque réponse reste
de taille raisonnable et un échec ne fait rejouer qu'un département.
"""
import argparse
import asyncio
import json

import httpx
from sqlalchemy import text
from tqdm import tqdm

from app.config import get_settings
from app.database import engine, session_scope
from etl.common import chunked, clear_cache, get_json, record_import

FIELDS = "nom,code,codeDepartement,codeRegion,population,centre"

# Si l'API ne fournit pas le centre, on prend un point à l'intérieur du contour.
UPSERT = text("""
    INSERT INTO communes (insee, name, departement, region, population, geom, centroid)
    SELECT :insee, :name, :departement, :region, CAST(:population AS int), g.geom,
           COALESCE(ST_SetSRID(ST_MakePoint(CAST(:lon AS float8), CAST(:lat AS float8)), 4326),
                    ST_PointOnSurface(g.geom))
    FROM (SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(
              ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326)), 3)) AS geom) g
    ON CONFLICT (insee) DO UPDATE SET
        name = EXCLUDED.name, departement = EXCLUDED.departement, region = EXCLUDED.region,
        population = EXCLUDED.population, geom = EXCLUDED.geom, centroid = EXCLUDED.centroid
""")


def parse_features(features: list[dict]) -> list[dict]:
    """Convertit les entités GeoJSON de l'API en lignes prêtes à insérer."""
    rows = []
    for feature in features:
        props, geom = feature["properties"], feature.get("geometry")
        centre = (props.get("centre") or {}).get("coordinates") or (None, None)
        # Sans région (collectivités d'outre-mer), la commune n'entre dans aucun périmètre.
        if not geom or not props.get("codeRegion"):
            continue
        rows.append({
            "insee": props["code"],
            "name": props["nom"],
            "departement": props.get("codeDepartement", ""),
            "region": props["codeRegion"],
            "population": props.get("population") or 0,
            "geom": json.dumps(geom),
            "lon": centre[0],
            "lat": centre[1],
        })
    return rows


async def fetch_departements(client: httpx.AsyncClient) -> list[str]:
    url = f"{get_settings().geo_api_url}/departements"
    return [d["code"] for d in await get_json(client, url, {"fields": "code"})]


async def fetch_communes(client: httpx.AsyncClient, departement: str) -> list[dict]:
    url = f"{get_settings().geo_api_url}/departements/{departement}/communes"
    data = await get_json(client, url, {"fields": FIELDS, "format": "geojson", "geometry": "contour"})
    return parse_features(data["features"])


async def ingest(client: httpx.AsyncClient) -> int:
    departements = await fetch_departements(client)
    total = 0
    for departement in tqdm(departements, desc="Départements"):
        rows = await fetch_communes(client, departement)
        async with session_scope() as session:
            for batch in chunked(rows, 200):
                await session.execute(UPSERT, batch)
        total += len(rows)
    return total


async def main() -> None:
    async with httpx.AsyncClient(timeout=120) as client:
        total = await ingest(client)
    print(f"✓ {total} communes chargées")
    await record_import("communes", total, details="API Géo")
    await clear_cache()
    await engine.dispose()


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    asyncio.run(main())
