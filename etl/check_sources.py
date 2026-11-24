"""Vérifie que les sources de données externes répondent toujours au format attendu.

    python -m etl.check_sources

N'écrit rien et n'utilise pas la base. Contrôle, sur les vrais services :
- le fichier RPPS publié sur data.gouv.fr : présent, et son en-tête contient
  les colonnes dont l'import a besoin ;
- l'API Géo : liste des départements ;
- le géocodeur de la Géoplateforme : une adresse connue est bien localisée.

Lancé chaque semaine par GitHub Actions : un changement de format chez un
fournisseur est ainsi signalé avant de faire échouer un import.
"""
import asyncio
import csv
import io
import sys

import httpx

from app.config import get_settings
from etl.common import get_json
from etl.ingest_rpps import MIN_FILE_SIZE, column_index, find_resource, geocode

# Ministère de la Santé, Paris 7e : adresse stable, résultat attendu sans ambiguïté.
KNOWN_ADDRESS = {"address": "14 AVENUE DUQUESNE", "postal_code": "75007", "city": "PARIS", "insee": "75056"}


async def check_rpps(client: httpx.AsyncClient) -> str:
    resource = await find_resource(client)
    if resource["size"] and resource["size"] < MIN_FILE_SIZE:
        raise SystemExit(f"fichier anormalement petit : {resource['size']} octets")
    # Seul le début du fichier est lu : l'en-tête suffit.
    head = b""
    async with client.stream("GET", resource["url"], follow_redirects=True) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(65536):
            head += chunk
            if b"\n" in head or len(head) > 1_000_000:
                break
    header = next(csv.reader(io.StringIO(head.decode("utf-8", errors="replace")), delimiter="|"))
    index = column_index(header)
    print(f"  {len(header)} colonnes : {' | '.join(h.strip() for h in header if h.strip())}")
    return f"« {resource['title']} » publié le {resource['date'] or '?'}, {len(index)} colonnes reconnues"


async def check_geo(client: httpx.AsyncClient) -> str:
    departements = await get_json(client, f"{get_settings().geo_api_url}/departements", {"fields": "code"})
    if len(departements) < 96:
        raise SystemExit(f"{len(departements)} départements seulement")
    return f"{len(departements)} départements"


async def check_geocoder(client: httpx.AsyncClient) -> str:
    rows = [dict(KNOWN_ADDRESS)]
    await geocode(client, rows)
    lat, lon, score = rows[0]["lat"], rows[0]["lon"], rows[0]["geocoding_score"]
    if lat is None or not (48.84 < lat < 48.86 and 2.30 < lon < 2.32):
        raise SystemExit(f"adresse témoin mal localisée : lat={lat}, lon={lon}, score={score}")
    return f"adresse témoin localisée (score {score:.2f})"


async def main() -> int:
    checks = {"RPPS (data.gouv.fr)": check_rpps, "API Géo": check_geo, "Géocodeur (Géoplateforme)": check_geocoder}
    failures = 0
    async with httpx.AsyncClient(timeout=120) as client:
        for name, check in checks.items():
            try:
                print(f"✓ {name} : {await check(client)}")
            except (SystemExit, httpx.HTTPError, KeyError, ValueError, StopIteration) as exc:
                failures += 1
                print(f"✗ {name} : {exc or type(exc).__name__}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
