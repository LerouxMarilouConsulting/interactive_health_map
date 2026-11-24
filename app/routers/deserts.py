"""Carte des déserts médicaux, praticiens par emprise et exports."""
import csv
import io
import tempfile
import zipfile
from pathlib import Path

import orjson
import shapefile
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import allowed_regions, check_region, check_specialty, get_license, plan_of
from app.database import get_session
from app.models import License
from app.projection import MAX_HORIZON
from app.referentiel import HISTORY_RADII, MODES, TRANSPORTS
from app.scoring import DEFAULT_THRESHOLD, MapQuery, NoData, build_map, load_map_data

router = APIRouter(prefix="/api", tags=["carte"])

_DEPARTEMENT = r"^(\d{2,3}|2[AB])$"


async def map_request(
    license_: License = Depends(get_license),
    specialty: str = Query(..., description="Identifiant de spécialité, ex. `generaliste`"),
    mode: str = Query("radius", description="`radius`, `isochrone` ou `apl`"),
    radius_km: int = Query(10, ge=1, le=50, description="Mode radius : rayon en km"),
    transport: str = Query("driving", description="Mode isochrone : driving, cycling, walking"),
    minutes: int = Query(20, ge=5, le=60, description="Mode isochrone : durée du trajet"),
    years_ahead: int = Query(0, ge=0, le=MAX_HORIZON, description="Horizon de projection"),
    threshold: float | None = Query(None, gt=0, description="Seuil sous lequel la commune est un désert"),
    region: str | None = Query(None, pattern=r"^\d{2}$"),
    departement: str | None = Query(None, pattern=_DEPARTEMENT),
) -> tuple[MapQuery, float]:
    """Valide les paramètres et les droits de la licence."""
    plan = plan_of(license_)
    if mode not in MODES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Mode inconnu : {mode}")
    if transport not in TRANSPORTS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Transport inconnu : {transport}")
    check_specialty(license_, specialty)
    check_region(license_, region)
    if mode not in plan.modes:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"Le mode {mode} n'est pas inclus dans le plan {plan.label}")
    if years_ahead and not plan.projection:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"La projection n'est pas incluse dans le plan {plan.label}")
    query = MapQuery(
        specialty=specialty, mode=mode, radius_km=radius_km, transport=transport,
        minutes=minutes, years_ahead=years_ahead, region=region, departement=departement,
        allowed_regions=allowed_regions(license_),
    )
    return query, threshold if threshold is not None else DEFAULT_THRESHOLD[mode]


async def compute_map(request: Request, session: AsyncSession, query: MapQuery, threshold: float) -> dict:
    """Carte complète, en s'appuyant sur le cache pour la partie coûteuse.

    Deux clés possibles : sans horizon (cas courant, aucun âge individuel connu :
    le curseur d'horizon ne déclenche alors aucun recalcul) ou avec horizon.
    """
    cache = request.app.state.cache
    static_key = cache.key(*query.cache_parts())
    horizon_key = cache.key(*query.cache_parts(with_horizon=True))
    cached = await cache.get(static_key) or await cache.get(horizon_key)
    if cached is not None:
        data = orjson.loads(cached)
    else:
        try:
            data = await load_map_data(session, query)
        except NoData as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        except DBAPIError as exc:
            if "statement timeout" in str(exc.orig):
                raise HTTPException(
                    status.HTTP_504_GATEWAY_TIMEOUT,
                    "Calcul trop long : réduisez le rayon ou filtrez sur une région.",
                ) from exc
            raise
        await cache.set(horizon_key if data["ages"] else static_key, orjson.dumps(data))
    return build_map(data, query, threshold)


@router.get("/deserts")
async def deserts(
    request: Request,
    params: tuple[MapQuery, float] = Depends(map_request),
    session: AsyncSession = Depends(get_session),
):
    """Pour chaque commune du périmètre : offre accessible et statut de désert."""
    result = await compute_map(request, session, *params)
    return Response(orjson.dumps(result), media_type="application/json")


_PRACTITIONERS_SQL = """
    SELECT p.last_name, p.first_name, p.address, p.postal_code, p.city,
           ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon
    FROM practitioners p
    LEFT JOIN communes c ON c.insee = p.insee
    WHERE p.specialty = '{specialty}'
      AND p.geom && ST_MakeEnvelope(:west, :south, :east, :north, 4326)
      AND {scope}
    LIMIT 2000
"""


@router.get("/practitioners")
async def practitioners(
    specialty: str,
    west: float = Query(..., ge=-180, le=180),
    south: float = Query(..., ge=-90, le=90),
    east: float = Query(..., ge=-180, le=180),
    north: float = Query(..., ge=-90, le=90),
    license_: License = Depends(get_license),
    session: AsyncSession = Depends(get_session),
):
    """Praticiens d'une spécialité dans une emprise (2 000 au plus)."""
    check_specialty(license_, specialty)
    allowed = allowed_regions(license_)
    params = {"west": west, "south": south, "east": east, "north": north}
    scope = "TRUE"
    if allowed is not None:
        scope = "c.region = ANY(CAST(:allowed AS varchar[]))"
        params["allowed"] = list(allowed)
    # `specialty` vient d'être validée contre le référentiel : littéral sûr.
    rows = await session.execute(
        text(_PRACTITIONERS_SQL.format(specialty=specialty, scope=scope)), params)
    return [dict(r._mapping) for r in rows]


# --- Évolution mensuelle ---------------------------------------------------

# Une ligne absente de indicator_history vaut zéro : on part donc des communes
# du périmètre, croisées avec les mois enregistrés.
_HISTORY_SQL = """
    WITH months AS (
        SELECT DISTINCT month FROM indicator_history WHERE specialty = CAST(:specialty AS varchar)
    )
    SELECT m.month,
           count(*) AS communes,
           count(*) FILTER (WHERE coalesce(h.{column}, 0) < :threshold) AS desert_communes,
           coalesce(sum(c.population), 0) AS population,
           coalesce(sum(c.population) FILTER (WHERE coalesce(h.{column}, 0) < :threshold), 0) AS desert_population,
           coalesce(sum(h.local), 0) AS practitioners
    FROM months m
    CROSS JOIN communes c
    LEFT JOIN indicator_history h
      ON h.month = m.month AND h.insee = c.insee AND h.specialty = CAST(:specialty AS varchar)
    WHERE {scope}
    GROUP BY m.month
    ORDER BY m.month
"""


@router.get("/history")
async def history(
    specialty: str = Query(..., description="Identifiant de spécialité, ex. `generaliste`"),
    radius_km: int = Query(10, description="Rayon : 5, 10 ou 20 km"),
    threshold: int = Query(2, ge=1, le=20, description="Seuil sous lequel la commune est un désert"),
    region: str | None = Query(None, pattern=r"^\d{2}$"),
    departement: str | None = Query(None, pattern=_DEPARTEMENT),
    license_: License = Depends(get_license),
    session: AsyncSession = Depends(get_session),
):
    """Évolution mois par mois, sur le périmètre : communes en désert, habitants
    concernés et praticiens installés. Un point par import mensuel du RPPS."""
    plan = plan_of(license_)
    if not plan.history:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"L'historique n'est pas inclus dans le plan {plan.label}")
    if radius_km not in HISTORY_RADII:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Rayons disponibles : {', '.join(map(str, HISTORY_RADII))} km")
    check_specialty(license_, specialty)
    check_region(license_, region)

    clauses, params = ["TRUE"], {"specialty": specialty, "threshold": threshold}
    if region is not None:
        clauses.append("c.region = CAST(:region AS varchar)")
        params["region"] = region
    if departement is not None:
        clauses.append("c.departement = CAST(:departement AS varchar)")
        params["departement"] = departement
    allowed = allowed_regions(license_)
    if allowed is not None:
        clauses.append("c.region = ANY(CAST(:allowed AS varchar[]))")
        params["allowed"] = list(allowed)

    # `radius_km` vient d'être validé contre HISTORY_RADII : nom de colonne sûr.
    sql = _HISTORY_SQL.format(column=f"within_{radius_km}km", scope=" AND ".join(clauses))
    rows = await session.execute(text(sql), params)
    points = []
    for month, communes, deserts, population, desert_population, practitioners in rows:
        points.append({
            "month": month.isoformat()[:7],
            "communes": communes,
            "desert_communes": deserts,
            "desert_population": desert_population,
            "coverage_pct": round(100 * (population - desert_population) / population, 1) if population else None,
            "practitioners": practitioners,
        })
    return {"specialty": specialty, "radius_km": radius_km, "threshold": threshold, "points": points}


# --- Exports ---------------------------------------------------------------

async def export_request(
    request: Request,
    params: tuple[MapQuery, float] = Depends(map_request),
    license_: License = Depends(get_license),
    session: AsyncSession = Depends(get_session),
) -> dict:
    plan = plan_of(license_)
    if not plan.exports:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"Les exports ne sont pas inclus dans le plan {plan.label}")
    result = await compute_map(request, session, *params)
    if not result["communes"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucune commune dans le périmètre")
    return result


def _attachment(result: dict, extension: str) -> dict:
    name = f"deserts_{result['specialty']}_{result['mode']}.{extension}"
    return {"Content-Disposition": f'attachment; filename="{name}"'}


_EXPORT_FIELDS = ("insee", "name", "departement", "region", "population", "count", "value", "desert")


@router.get("/export/deserts.geojson")
async def export_geojson(result: dict = Depends(export_request)):
    """Une entité ponctuelle par commune (centre), lisible dans QGIS ou ArcGIS."""
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
            "properties": {k: c[k] for k in _EXPORT_FIELDS},
        }
        for c in result["communes"]
    ]
    body = orjson.dumps({
        "type": "FeatureCollection",
        "metadata": {k: result[k] for k in ("mode", "specialty", "threshold", "unit", "years_ahead")},
        "features": features,
    })
    return Response(body, media_type="application/geo+json", headers=_attachment(result, "geojson"))


@router.get("/export/deserts.csv")
async def export_csv(result: dict = Depends(export_request)):
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow([*_EXPORT_FIELDS, "lat", "lon"])
    for c in result["communes"]:
        writer.writerow([*(c[k] for k in _EXPORT_FIELDS), c["lat"], c["lon"]])
    # BOM : Excel ouvre alors le fichier en UTF-8 sans réglage.
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers=_attachment(result, "csv"))


def _write_shapefile_zip(result: dict) -> bytes:
    stem = f"deserts_{result['specialty']}_{result['mode']}"
    with tempfile.TemporaryDirectory() as tmp:
        with shapefile.Writer(str(Path(tmp) / stem), shapeType=shapefile.POINT, encoding="utf-8") as w:
            w.field("insee", "C", 5)
            w.field("name", "C", 150)
            w.field("dep", "C", 3)
            w.field("region", "C", 2)
            w.field("pop", "N", 10, 0)
            w.field("count", "N", 10, 0)
            w.field("value", "N", 12, 3)
            w.field("desert", "N", 1, 0)
            for c in result["communes"]:
                w.point(c["lon"], c["lat"])
                w.record(c["insee"], c["name"], c["departement"], c["region"], c["population"],
                         c["count"], c["value"], None if c["desert"] is None else int(c["desert"]))
        (Path(tmp) / f"{stem}.prj").write_text(
            'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
            'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]'
        )
        (Path(tmp) / f"{stem}.cpg").write_text("UTF-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(Path(tmp).iterdir()):
                archive.write(file, arcname=file.name)
        return buffer.getvalue()


@router.get("/export/deserts.shp.zip")
async def export_shapefile(result: dict = Depends(export_request)):
    """Shapefile ESRI (points), archive contenant .shp .shx .dbf .prj .cpg."""
    body = await run_in_threadpool(_write_shapefile_zip, result)
    return Response(body, media_type="application/zip", headers=_attachment(result, "shp.zip"))
