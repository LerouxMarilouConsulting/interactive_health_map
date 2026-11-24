"""Petit territoire fictif mais géographiquement réaliste, pour les tests.

Région 76 : A (centre), B (20 km à l'est de A), D (isolée, 110 km au sud)
Région 84 : C          Région 11 : P
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database import session_scope
from app.models import License
from app.security import generate_key

# insee, nom, département, région, population, lat, lon
COMMUNES = [
    ("31001", "Alphaville", "31", "76", 1000, 43.60, 1.44),
    ("31002", "Betaville", "31", "76", 500, 43.60, 1.69),
    ("09001", "Deltaville", "09", "76", 200, 42.60, 1.44),
    ("69001", "Gammaville", "69", "84", 2000, 45.76, 4.83),
    ("75001", "Pivilleville", "75", "11", 5000, 48.85, 2.35),
]

# spécialité, lat, lon, insee, année de naissance
PRACTITIONERS = [
    ("generaliste", 43.601, 1.441, "31001", None),
    ("generaliste", 43.602, 1.442, "31001", None),
    ("generaliste", 43.603, 1.443, "31001", 1955),
    ("generaliste", 43.600, 1.74, "31002", None),   # 4 km à l'est de B, 24 km de A
    ("generaliste", 45.761, 4.831, "69001", None),
    ("generaliste", 45.762, 4.832, "69001", None),
    ("generaliste", 48.851, 2.351, "75001", None),
    ("pediatrie", 43.601, 1.441, "31001", None),
]

APL = [("31001", 3.1), ("31002", 2.0)]  # D sans donnée

# Isochrones voiture 20 min : un carré de ±0,1° autour de A et de B.
ISOCHRONES = [("31001", 43.60, 1.44), ("31002", 43.60, 1.69)]

LICENSES = {
    "admin": dict(plan="admin", allowed_regions=["*"]),
    "ars76": dict(plan="ars", allowed_regions=["76"]),
    "pro84": dict(plan="pro", allowed_regions=["84"]),
    "free11": dict(plan="free", allowed_regions=["11"]),
    "expired": dict(plan="ars", allowed_regions=["76"],
                    expires_at=datetime.now(timezone.utc) - timedelta(days=1)),
    "revoked": dict(plan="ars", allowed_regions=["76"], active=False),
}

TABLES = "isochrone_history, indicator_history, data_sources, audit_log, licenses, commune_isochrones, access_scores, practitioners, communes"


def _square(lat: float, lon: float, half: float) -> str:
    w, e, s, n = lon - half, lon + half, lat - half, lat + half
    return f"MULTIPOLYGON((({w} {s},{e} {s},{e} {n},{w} {n},{w} {s})))"


async def truncate() -> None:
    async with session_scope() as session:
        await session.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))


async def seed_communes() -> None:
    async with session_scope() as session:
        for insee, name, dep, region, pop, lat, lon in COMMUNES:
            await session.execute(text(
                "INSERT INTO communes VALUES (:i, :n, :d, :r, :p, "
                "ST_GeomFromText(:g, 4326), ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))"
            ), dict(i=insee, n=name, d=dep, r=region, p=pop, g=_square(lat, lon, 0.02), lat=lat, lon=lon))


async def seed() -> dict[str, str]:
    """Remplit la base et renvoie {nom de licence: clé API}."""
    await truncate()
    await seed_communes()
    keys = {}
    async with session_scope() as session:
        for k, (spec, lat, lon, insee, birth) in enumerate(PRACTITIONERS):
            await session.execute(text(
                "INSERT INTO practitioners (site_key, rpps, last_name, first_name, specialty, "
                "rpps_code, address, postal_code, city, insee, geom, birth_year) VALUES "
                "(:k, :k, 'Nom', 'Prénom', :s, 'SM54', '1 rue X', '31000', 'Ville', :i, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :b)"
            ), dict(k=f"site{k}", s=spec, i=insee, lat=lat, lon=lon, b=birth))
        for insee, apl in APL:
            await session.execute(text(
                "INSERT INTO access_scores VALUES (:i, 'generaliste', :a, 2023)"), dict(i=insee, a=apl))
        for insee, lat, lon in ISOCHRONES:
            await session.execute(text(
                "INSERT INTO commune_isochrones (insee, transport, minutes, geom) "
                "VALUES (:i, 'driving', 20, ST_GeomFromText(:g, 4326))"
            ), dict(i=insee, g=_square(lat, lon, 0.1)))
        for name, fields in LICENSES.items():
            api_key, prefix, key_hash = generate_key()
            session.add(License(key_prefix=prefix, key_hash=key_hash, label=name, **fields))
            keys[name] = api_key
    return keys
