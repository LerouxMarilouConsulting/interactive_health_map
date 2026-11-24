"""Clients des services d'isochrones : Valhalla (auto-hébergé) ou OpenRouteService.

Les deux exposent la même fonction : pour un point et une liste de durées,
renvoyer une géométrie GeoJSON par durée. Le calcul est fait une fois par
commune, hors ligne (etl.precompute_isochrones), puis stocké en base.
"""
from collections.abc import Awaitable, Callable

import httpx

from app.config import get_settings

# (client, lon, lat, minutes, transport) -> {minutes: géométrie GeoJSON}
Fetcher = Callable[[httpx.AsyncClient, float, float, list[int], str], Awaitable[dict[int, dict]]]

_VALHALLA_COSTING = {"driving": "auto", "cycling": "bicycle", "walking": "pedestrian"}
_ORS_PROFILE = {"driving": "driving-car", "cycling": "cycling-regular", "walking": "foot-walking"}

# Valhalla refuse par défaut plus de quatre contours par requête.
MAX_CONTOURS = 4


async def fetch_valhalla(client: httpx.AsyncClient, lon: float, lat: float,
                         minutes: list[int], transport: str) -> dict[int, dict]:
    response = await client.post(f"{get_settings().valhalla_url}/isochrone", json={
        "locations": [{"lat": lat, "lon": lon}],
        "costing": _VALHALLA_COSTING[transport],
        "contours": [{"time": m} for m in minutes],
        "polygons": True,
        "denoise": 0.5,     # écarte les îlots plus petits que la moitié du principal
        "generalize": 50,   # simplification à 50 m : polygones plus légers
    })
    response.raise_for_status()
    # L'ordre des contours dans la réponse n'est pas garanti : on lit la durée
    # dans les propriétés de chaque entité.
    return {int(f["properties"]["contour"]): f["geometry"] for f in response.json()["features"]}


async def fetch_ors(client: httpx.AsyncClient, lon: float, lat: float,
                    minutes: list[int], transport: str) -> dict[int, dict]:
    settings = get_settings()
    response = await client.post(
        f"{settings.ors_base_url}/v2/isochrones/{_ORS_PROFILE[transport]}",
        headers={"Authorization": settings.ors_api_key},
        json={"locations": [[lon, lat]], "range": [m * 60 for m in minutes], "range_type": "time"},
    )
    response.raise_for_status()
    return {round(f["properties"]["value"] / 60): f["geometry"] for f in response.json()["features"]}


def get_fetcher() -> Fetcher:
    settings = get_settings()
    if settings.isochrone_provider == "valhalla":
        return fetch_valhalla
    if settings.isochrone_provider == "ors":
        if not settings.ors_api_key:
            raise SystemExit("ORS_API_KEY est requis quand ISOCHRONE_PROVIDER=ors")
        return fetch_ors
    raise SystemExit(f"ISOCHRONE_PROVIDER inconnu : {settings.isochrone_provider}")
