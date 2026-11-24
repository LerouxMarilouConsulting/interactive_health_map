"""Calcul de la carte : pour chaque commune, l'offre de soins accessible.

Trois modes, un même format de résultat :
- `radius`    : praticiens à moins de N km à vol d'oiseau du centre de la commune ;
- `isochrone` : praticiens dans la zone atteignable en N minutes (précalculée) ;
- `apl`       : indicateur officiel de la DREES, lu tel quel.

Le périmètre de la licence (`allowed_regions`) est appliqué dans le WHERE de
chaque requête : une licence régionale ne reçoit aucune ligne hors périmètre,
quoi qu'envoie le client.

Les praticiens situés hors périmètre mais à portée d'une commune du périmètre
sont comptés : un habitant consulte de l'autre côté d'une limite régionale.

Le calcul se fait en deux temps. `load_map_data` interroge la base et renvoie
des comptages bruts, indépendants du seuil (et de l'horizon tant qu'aucun âge
individuel n'est connu) : c'est la partie coûteuse, mise en cache. `build_map`
applique ensuite seuil et projection, en quelques millisecondes.
"""
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.projection import RETIREMENT_MU, RETIREMENT_SIGMA, mean_retention
from app.referentiel import SPECIALTIES

DEFAULT_THRESHOLD = {"radius": 2.0, "isochrone": 2.0, "apl": 2.5}
UNIT = {
    "radius": "praticiens accessibles",
    "isochrone": "praticiens accessibles",
    "apl": "consultations accessibles par an et par habitant",
}


class NoData(Exception):
    """Les données nécessaires au mode demandé n'ont pas été importées."""


@dataclass(frozen=True)
class MapQuery:
    specialty: str
    mode: str = "radius"
    radius_km: int = 10
    transport: str = "driving"
    minutes: int = 20
    years_ahead: int = 0
    region: str | None = None
    departement: str | None = None
    # None = toutes les régions ; () = aucune.
    allowed_regions: tuple[str, ...] | None = None

    def cache_parts(self, with_horizon: bool = False) -> tuple:
        """Paramètres dont dépend le résultat de `load_map_data`.

        Seuls ceux du mode actif comptent. L'horizon (et l'année courante, qui
        fixe les âges) n'entre en jeu que si des âges individuels sont connus.
        """
        scope = (self.region, self.departement,
                 "*" if self.allowed_regions is None else ",".join(sorted(self.allowed_regions)))
        if self.mode == "apl":
            return ("apl", self.specialty, *scope)
        reach = self.radius_km if self.mode == "radius" else f"{self.transport}:{self.minutes}"
        horizon = (self.years_ahead, date.today().year) if with_horizon else ()
        return (self.mode, self.specialty, reach, *horizon, *scope)


# --- SQL -------------------------------------------------------------------
# `{specialty}` est remplacé par un identifiant du référentiel (jamais par une
# saisie libre) : c'est ce littéral qui permet à PostgreSQL de choisir l'index
# partiel de la spécialité.

# Praticiens dont l'année de naissance est connue : leur nombre, et la somme
# de leurs probabilités d'exercer encore à l'horizon (cf. app.projection).
_AGE = "LEAST(GREATEST(CAST(:year AS int) - p.birth_year, 25), 95)::float8"
_COUNTS = f"""
    count(*) AS n,
    count(p.birth_year) AS n_known,
    coalesce(sum(
        (1 + exp(({_AGE} - {RETIREMENT_MU}) / {RETIREMENT_SIGMA}))
      / (1 + exp(({_AGE} + CAST(:years_ahead AS int) - {RETIREMENT_MU}) / {RETIREMENT_SIGMA}))
    ) FILTER (WHERE p.birth_year IS NOT NULL), 0)::float8 AS known_value
"""

_COMMUNE_COLUMNS = """
    c.insee, c.name, c.departement, c.region, c.population,
    round(c.lat::numeric, 5)::float8 AS lat, round(c.lon::numeric, 5)::float8 AS lon
"""
# Longueur d'un degré de latitude (ky) et de longitude (kx), en mètres, à la
# latitude `xy.lat` sur l'ellipsoïde WGS84 ; kt corrige kx quand on s'écarte
# vers le nord ou le sud. Calculés une fois par commune.
_SCALE = """
    111132.954 - 559.822 * cos(2 * radians(xy.lat)) + 1.175 * cos(4 * radians(xy.lat)) AS ky,
    111412.84 * cos(radians(xy.lat)) - 93.5 * cos(3 * radians(xy.lat)) + 0.118 * cos(5 * radians(xy.lat)) AS kx,
    tan(radians(xy.lat)) * radians(1) / 2 AS kt
"""

# Communes du périmètre, avec les coordonnées de leur centre. MATERIALIZED est
# indispensable : sans lui, PostgreSQL recopie ces expressions dans le filtre de
# distance et les recalcule pour chaque couple commune × praticien.
_COMMUNES = f"""
    WITH c AS MATERIALIZED (
        SELECT c.insee, c.name, c.departement, c.region, c.population, xy.lon, xy.lat, {_SCALE}
        FROM communes c
        CROSS JOIN LATERAL (SELECT ST_X(c.centroid) AS lon, ST_Y(c.centroid) AS lat) xy
        WHERE {{where}}
    )"""

# Mode rayon. L'index spatial sélectionne les praticiens d'un rectangle
# englobant le cercle (2 % de marge), puis une distance calculée directement
# sur les coordonnées fait le tri : écarts en degrés convertis en mètres avec
# les échelles locales ci-dessus. C'est de l'arithmétique pure — environ trois
# fois plus rapide qu'un appel PostGIS, pour une opération faite des millions
# de fois — et l'écart avec la distance géodésique reste inférieur à 0,1 %
# jusqu'à 60 km (vérifié par tests/test_api.py).
_DX = "((p.lon - c.lon) * c.kx * (1 - c.kt * (p.lat - c.lat)))"
_DY = "((p.lat - c.lat) * c.ky)"
_RADIUS = "CAST(:radius_m AS float8)"

_RADIUS_SQL = f"""
    {_COMMUNES}
    SELECT {_COMMUNE_COLUMNS}, s.n, s.n_known, s.known_value
    FROM c
    CROSS JOIN LATERAL (
        SELECT {_COUNTS}
        FROM practitioners p
        WHERE p.specialty = '{{specialty}}'
          AND p.geom && ST_MakeEnvelope(
                  c.lon - 1.02 * {_RADIUS} / c.kx, c.lat - 1.02 * {_RADIUS} / c.ky,
                  c.lon + 1.02 * {_RADIUS} / c.kx, c.lat + 1.02 * {_RADIUS} / c.ky, 4326)
          AND {_DX} * {_DX} + {_DY} * {_DY} <= {_RADIUS} * {_RADIUS}
    ) s
"""

_ISOCHRONE_SQL = f"""
    {_COMMUNES}
    SELECT {_COMMUNE_COLUMNS}, s.n, s.n_known, s.known_value
    FROM c
    JOIN commune_isochrones i
      ON i.insee = c.insee
     AND i.transport = CAST(:transport AS varchar)
     AND i.minutes = CAST(:minutes AS int)
    CROSS JOIN LATERAL (
        SELECT {_COUNTS}
        FROM practitioners p
        WHERE p.specialty = '{{specialty}}' AND ST_Intersects(i.geom, p.geom)
    ) s
"""

_APL_SQL = f"""
    {_COMMUNES}
    SELECT {_COMMUNE_COLUMNS}, NULL::int, 0, round(a.apl::numeric, 3)::float8
    FROM c
    LEFT JOIN access_scores a
      ON a.insee = c.insee AND a.specialty = '{{specialty}}'
     AND a.year = (SELECT max(year) FROM access_scores WHERE specialty = '{{specialty}}')
"""

# Praticiens installés dans le périmètre.
_SUPPLY_SQL = f"""
    SELECT {_COUNTS}
    FROM practitioners p
    JOIN communes c ON c.insee = p.insee
    WHERE p.specialty = '{{specialty}}' AND {{where}}
"""


def scope_clause(q: MapQuery) -> tuple[str, dict]:
    """Clause WHERE sur les communes : filtres demandés + périmètre de licence."""
    clauses, params = ["TRUE"], {}
    if q.region is not None:
        clauses.append("c.region = CAST(:region AS varchar)")
        params["region"] = q.region
    if q.departement is not None:
        clauses.append("c.departement = CAST(:departement AS varchar)")
        params["departement"] = q.departement
    if q.allowed_regions is not None:
        clauses.append("c.region = ANY(CAST(:allowed AS varchar[]))")
        params["allowed"] = list(q.allowed_regions)
    return " AND ".join(clauses), params


async def load_map_data(session: AsyncSession, q: MapQuery) -> dict:
    """Renvoie {"rows": [...], "supply": [n, n_known, known_value], "ages": bool}.

    Chaque ligne : insee, nom, département, région, population, lat, lon,
    puis (n, n_known, known_value) — ou (None, 0, score) en mode APL.
    """
    if q.specialty not in SPECIALTIES:
        raise ValueError(f"spécialité inconnue : {q.specialty}")
    where, scope_params = scope_clause(q)
    projection = {"year": date.today().year,
                  "years_ahead": 0 if q.mode == "apl" else q.years_ahead}

    if q.mode == "radius":
        sql, params = _RADIUS_SQL, {**projection, "radius_m": q.radius_km * 1000}
    elif q.mode == "isochrone":
        sql, params = _ISOCHRONE_SQL, {**projection, "transport": q.transport, "minutes": q.minutes}
    else:
        sql, params = _APL_SQL, {}

    await session.execute(
        text("SELECT set_config('statement_timeout', :ms, true)"),
        {"ms": str(get_settings().statement_timeout_ms)},
    )
    result = await session.execute(
        text(sql.format(specialty=q.specialty, where=where)), {**scope_params, **params})
    rows = [list(r) for r in result]

    if q.mode == "isochrone" and not rows:
        raise NoData(
            f"Aucune isochrone {q.transport} de {q.minutes} min n'est précalculée pour ce "
            "périmètre (voir etl.precompute_isochrones)."
        )
    if q.mode == "apl" and not any(r[9] is not None for r in rows):
        raise NoData("Aucune donnée APL n'est importée pour cette spécialité (voir etl.ingest_apl).")

    supply = (await session.execute(
        text(_SUPPLY_SQL.format(specialty=q.specialty, where=where)), {**scope_params, **projection}
    )).one()
    ages = q.mode != "apl" and (supply[1] > 0 or any(r[8] for r in rows))
    return {"rows": rows, "supply": list(supply), "ages": ages}


def build_map(data: dict, q: MapQuery, threshold: float) -> dict:
    """Applique projection et seuil, puis assemble la réponse de l'API."""
    apl = q.mode == "apl"
    years_ahead = 0 if apl else q.years_ahead
    # Praticiens d'âge inconnu : rétention moyenne de la spécialité.
    default = mean_retention(q.specialty, years_ahead)

    def projected(n: int, n_known: int, known_value: float) -> float:
        return (n - n_known) * default + known_value

    communes = []
    population = desert_population = deserts = without_data = 0
    for insee, name, dep, region, pop, lat, lon, n, n_known, known_value in data["rows"]:
        if apl:
            value = known_value
        else:
            value = round(projected(n, n_known, known_value), 2)
        desert = None if value is None else value < threshold
        if desert is None:
            without_data += 1
        else:
            population += pop
            if desert:
                deserts += 1
                desert_population += pop
        communes.append({
            "insee": insee, "name": name, "departement": dep, "region": region,
            "population": pop, "lat": lat, "lon": lon,
            "count": n, "value": value, "desert": desert,
        })

    return {
        "mode": q.mode,
        "specialty": q.specialty,
        "threshold": threshold,
        "unit": UNIT[q.mode],
        "years_ahead": years_ahead,
        "stats": {
            "communes": len(communes) - without_data,
            "communes_without_data": without_data,
            "desert_communes": deserts,
            "population": population,
            "desert_population": desert_population,
            "coverage_pct": round(100 * (population - desert_population) / population, 1)
            if population else None,
            "practitioners": data["supply"][0],
            "practitioners_projected": round(projected(*data["supply"]), 1),
        },
        "communes": communes,
    }
