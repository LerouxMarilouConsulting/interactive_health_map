"""Tests d'intégration de l'API, exécutés contre une vraie base PostGIS."""
import io
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
import shapefile

from app.projection import mean_retention, retention
from tests import data


@pytest.fixture(scope="module")
def keys(client, run):
    return run(data.seed)


def get(client, path, key=None, **params):
    headers = {"X-API-Key": key} if key else {}
    return client.get(path, params=params, headers=headers)


def communes(response) -> dict:
    assert response.status_code == 200, response.text
    return {c["insee"]: c for c in response.json()["communes"]}


# --- Authentification ------------------------------------------------------

def test_health_is_public(client):
    assert client.get("/api/health").json() == {"status": "ok"}


@pytest.mark.parametrize("key", [None, "nimporte-quoi", "dm_00000000_" + "a" * 43])
def test_missing_or_invalid_key_is_rejected(client, keys, key):
    assert get(client, "/api/me", key).status_code == 401


def test_right_prefix_wrong_secret_is_rejected(client, keys):
    prefix = keys["admin"][:11]
    assert get(client, "/api/me", f"{prefix}_{'b' * 43}").status_code == 401


@pytest.mark.parametrize("name", ["expired", "revoked"])
def test_expired_and_revoked_keys_are_rejected(client, keys, name):
    assert get(client, "/api/me", keys[name]).status_code == 401


def test_me_describes_the_license(client, keys):
    me = get(client, "/api/me", keys["ars76"]).json()
    assert me["plan"] == "ars" and not me["is_admin"]
    assert me["regions"] == [{"code": "76", "label": "Occitanie"}]
    assert set(me["features"]["modes"]) == {"radius", "apl", "isochrone"}
    assert len(get(client, "/api/me", keys["admin"]).json()["regions"]) == 18


# --- Mode rayon ------------------------------------------------------------

def test_radius_counts_practitioners_within_distance(client, keys):
    response = get(client, "/api/deserts", keys["admin"], specialty="generaliste", radius_km=10, region="76")
    result = communes(response)
    assert {k: v["count"] for k, v in result.items()} == {"31001": 3, "31002": 1, "09001": 0}
    assert {k: v["desert"] for k, v in result.items()} == {"31001": False, "31002": True, "09001": True}
    # Sans projection, chaque praticien compte pour un.
    assert result["31001"]["value"] == 3.0

    stats = response.json()["stats"]
    assert stats["desert_communes"] == 2
    assert stats["population"] == 1700 and stats["desert_population"] == 700
    assert stats["coverage_pct"] == 58.8
    assert stats["practitioners"] == 4


def test_larger_radius_reaches_the_neighbouring_commune(client, keys):
    result = communes(get(client, "/api/deserts", keys["admin"],
                          specialty="generaliste", radius_km=25, region="76"))
    assert result["31001"]["count"] == 4 and result["31002"]["count"] == 4


def test_specialties_are_counted_separately(client, keys):
    result = communes(get(client, "/api/deserts", keys["admin"], specialty="pediatrie", region="76"))
    assert result["31001"]["count"] == 1 and result["31002"]["count"] == 0


def test_threshold_changes_status_not_values(client, keys):
    result = communes(get(client, "/api/deserts", keys["admin"],
                          specialty="generaliste", region="76", threshold=1))
    assert result["31002"]["count"] == 1 and result["31002"]["desert"] is False
    assert result["09001"]["desert"] is True


def test_departement_filter(client, keys):
    result = communes(get(client, "/api/deserts", keys["admin"], specialty="generaliste", departement="09"))
    assert list(result) == ["09001"]


def test_projection_matches_the_python_model(client, keys):
    horizon = 10
    result = communes(get(client, "/api/deserts", keys["admin"],
                          specialty="generaliste", region="76", years_ahead=horizon))
    age = date.today().year - 1955
    expected = 2 * mean_retention("generaliste", horizon) + retention(age, horizon)
    assert result["31001"]["count"] == 3
    assert result["31001"]["value"] == pytest.approx(expected, abs=0.006)
    assert result["31001"]["value"] < 3


# --- Périmètre de la licence -----------------------------------------------

def test_regional_license_only_sees_its_region(client, keys):
    result = communes(get(client, "/api/deserts", keys["ars76"], specialty="generaliste"))
    assert set(result) == {"31001", "31002", "09001"}


def test_region_outside_the_license_is_forbidden(client, keys):
    response = get(client, "/api/deserts", keys["ars76"], specialty="generaliste", region="84")
    assert response.status_code == 403


def test_departement_outside_the_license_returns_nothing(client, keys):
    response = get(client, "/api/deserts", keys["ars76"], specialty="generaliste", departement="69")
    assert response.status_code == 200 and response.json()["communes"] == []


def test_practitioners_are_limited_to_the_license(client, keys):
    world = dict(specialty="generaliste", west=-5, south=41, east=10, north=51)
    assert len(get(client, "/api/practitioners", keys["admin"], **world).json()) == 7
    assert len(get(client, "/api/practitioners", keys["ars76"], **world).json()) == 4
    toulouse = dict(specialty="generaliste", west=1.4, south=43.5, east=1.5, north=43.7)
    assert len(get(client, "/api/practitioners", keys["admin"], **toulouse).json()) == 3


# --- Modes APL et isochrone ------------------------------------------------

def test_apl_mode_reads_official_scores(client, keys):
    response = get(client, "/api/deserts", keys["ars76"], specialty="generaliste", mode="apl")
    result = communes(response)
    assert result["31001"]["value"] == 3.1 and result["31001"]["desert"] is False
    assert result["31002"]["value"] == 2.0 and result["31002"]["desert"] is True
    # Une commune sans donnée n'est ni comptée ni classée désert.
    assert result["09001"]["value"] is None and result["09001"]["desert"] is None
    body = response.json()
    assert body["threshold"] == 2.5
    assert body["stats"]["communes"] == 2 and body["stats"]["communes_without_data"] == 1
    assert body["stats"]["population"] == 1500


def test_apl_without_imported_data_is_404(client, keys):
    response = get(client, "/api/deserts", keys["admin"], specialty="pediatrie", mode="apl")
    assert response.status_code == 404


def test_isochrone_mode_counts_practitioners_in_the_polygon(client, keys):
    result = communes(get(client, "/api/deserts", keys["ars76"], specialty="generaliste",
                          mode="isochrone", transport="driving", minutes=20))
    assert {k: v["count"] for k, v in result.items()} == {"31001": 3, "31002": 1}


def test_isochrone_not_precomputed_is_404(client, keys):
    response = get(client, "/api/deserts", keys["ars76"], specialty="generaliste",
                   mode="isochrone", minutes=45)
    assert response.status_code == 404


@pytest.mark.parametrize("params", [
    dict(specialty="inconnue"), dict(specialty="generaliste", mode="autre"),
    dict(specialty="generaliste", region="99"), dict(specialty="generaliste", mode="isochrone", transport="avion"),
])
def test_invalid_parameters_are_400(client, keys, params):
    assert get(client, "/api/deserts", keys["admin"], **params).status_code == 400


# --- Droits par plan -------------------------------------------------------

@pytest.mark.parametrize("params", [
    dict(specialty="pediatrie"),
    dict(specialty="generaliste", mode="apl"),
    dict(specialty="generaliste", years_ahead=5),
])
def test_free_plan_restrictions(client, keys, params):
    assert get(client, "/api/deserts", keys["free11"], **params).status_code == 403
    assert get(client, "/api/deserts", keys["free11"], specialty="generaliste").status_code == 200


def test_free_plan_has_no_exports_and_pro_has(client, keys):
    assert get(client, "/api/export/deserts.csv", keys["free11"], specialty="generaliste").status_code == 403
    assert get(client, "/api/export/deserts.csv", keys["pro84"], specialty="generaliste").status_code == 200
    assert get(client, "/api/deserts", keys["pro84"], specialty="generaliste", mode="apl").status_code == 403


# --- Exports ---------------------------------------------------------------

def test_geojson_export(client, keys):
    response = get(client, "/api/export/deserts.geojson", keys["ars76"], specialty="generaliste")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    body = response.json()
    assert len(body["features"]) == 3
    feature = next(f for f in body["features"] if f["properties"]["insee"] == "31001")
    assert feature["geometry"] == {"type": "Point", "coordinates": [1.44, 43.6]}
    assert feature["properties"]["count"] == 3


def test_csv_export(client, keys):
    response = get(client, "/api/export/deserts.csv", keys["ars76"], specialty="generaliste", mode="apl")
    lines = response.text.lstrip("﻿").strip().splitlines()
    assert lines[0].startswith("insee;name;departement")
    assert len(lines) == 4


def test_shapefile_export_is_readable(client, keys):
    response = get(client, "/api/export/deserts.shp.zip", keys["ars76"], specialty="generaliste")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = {n.rsplit(".", 1)[1] for n in archive.namelist()}
    assert names == {"shp", "shx", "dbf", "prj", "cpg"}
    stem = archive.namelist()[0].rsplit(".", 1)[0]
    reader = shapefile.Reader(
        shp=io.BytesIO(archive.read(f"{stem}.shp")),
        shx=io.BytesIO(archive.read(f"{stem}.shx")),
        dbf=io.BytesIO(archive.read(f"{stem}.dbf")),
        encoding="utf-8",
    )
    records = {r["insee"]: r for r in reader.records()}
    assert len(records) == 3 and records["31001"]["count"] == 3 and records["09001"]["desert"] == 1


# --- Session du portail ----------------------------------------------------

def test_session_cookie_flow(client, keys):
    client.cookies.clear()
    assert client.post("/api/session", json={"api_key": "faux"}).status_code == 401
    opened = client.post("/api/session", json={"api_key": keys["admin"]})
    assert opened.status_code == 200 and opened.json()["is_admin"]
    cookie = opened.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    # La clé n'est plus envoyée par le client : le cookie suffit.
    assert client.get("/api/me").status_code == 200

    payload = {"label": "Via cookie", "plan": "pro", "allowed_regions": ["53"]}
    # Une écriture par cookie exige l'en-tête que seul le portail peut poser.
    assert client.post("/api/admin/licenses", json=payload).status_code == 403
    assert client.post("/api/admin/licenses", json=payload,
                       headers={"X-Requested-With": "fetch"}).status_code == 201

    assert client.delete("/api/session", headers={"X-Requested-With": "fetch"}).status_code == 204
    client.cookies.clear()
    assert client.get("/api/me").status_code == 401


# --- Administration --------------------------------------------------------

def test_admin_routes_require_the_admin_plan(client, keys):
    assert get(client, "/api/admin/licenses", keys["ars76"]).status_code == 403
    assert get(client, "/api/admin/audit", keys["ars76"]).status_code == 403


def test_license_lifecycle(client, keys):
    admin = {"X-API-Key": keys["admin"]}

    created = client.post("/api/admin/licenses", headers=admin, json={
        "label": "ARS Bretagne", "plan": "ars", "allowed_regions": ["53"],
        "contact_email": "contact@example.org"})
    assert created.status_code == 201
    key, prefix = created.json()["api_key"], created.json()["license"]["key_prefix"]
    assert key.startswith(prefix) and get(client, "/api/me", key).status_code == 200

    # La liste ne contient ni la clé ni son empreinte.
    listing = client.get("/api/admin/licenses", headers=admin).text
    assert prefix in listing and key not in listing and "key_hash" not in listing

    updated = client.patch(f"/api/admin/licenses/{prefix}", headers=admin, json={"allowed_regions": ["53", "52"]})
    assert updated.json()["allowed_regions"] == ["52", "53"]
    assert len(get(client, "/api/me", key).json()["regions"]) == 2

    rotated = client.post(f"/api/admin/licenses/{prefix}/rotate", headers=admin)
    assert rotated.status_code == 201
    new_key, new_prefix = rotated.json()["api_key"], rotated.json()["license"]["key_prefix"]
    assert rotated.json()["license"]["rotated_from"] == prefix
    assert get(client, "/api/me", new_key).status_code == 200
    # L'ancienne clé fonctionne encore, mais expire sous 24 h.
    old = get(client, "/api/me", key)
    assert old.status_code == 200
    expires = datetime.fromisoformat(old.json()["expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(timezone.utc) <= timedelta(hours=24)

    # Révocation : effet immédiat.
    assert client.delete(f"/api/admin/licenses/{new_prefix}", headers=admin).status_code == 204
    assert get(client, "/api/me", new_key).status_code == 401

    actions = [(e["action"], e["target"]) for e in client.get("/api/admin/audit", headers=admin).json()]
    assert actions[:4] == [("revoke", new_prefix), ("rotate", prefix), ("update", prefix), ("create", prefix)]


def test_invalid_license_payloads_are_rejected(client, keys):
    admin = {"X-API-Key": keys["admin"]}
    for payload in (
        {"label": "x", "plan": "premium", "allowed_regions": ["53"]},
        {"label": "x", "plan": "pro", "allowed_regions": ["00"]},
        {"label": "x", "plan": "pro", "allowed_regions": []},
    ):
        assert client.post("/api/admin/licenses", headers=admin, json=payload).status_code == 422
    assert client.patch("/api/admin/licenses/dm_inconnu0", headers=admin, json={"label": "y"}).status_code == 404


def test_last_admin_cannot_be_revoked_or_downgraded(client, keys):
    admin = {"X-API-Key": keys["admin"]}
    prefix = keys["admin"][:11]
    assert client.delete(f"/api/admin/licenses/{prefix}", headers=admin).status_code == 409
    assert client.patch(f"/api/admin/licenses/{prefix}", headers=admin, json={"plan": "pro"}).status_code == 409
    assert get(client, "/api/me", keys["admin"]).status_code == 200


# --- Précision du calcul de distance ---------------------------------------

def test_distance_formula_stays_close_to_the_geodesic(run):
    """La distance simplifiée du mode rayon, comparée à la géodésique de PostGIS
    sur 20 000 couples de points (métropole, La Réunion, Guyane), jusqu'à 60 km."""
    from sqlalchemy import text

    from app.database import session_scope
    from app.scoring import _DX, _DY, _SCALE

    sql = f"""
        WITH origins AS (
            SELECT (ARRAY[-4.5 + random() * 12, 55.2 + random() * 0.6, -54.4 + random() * 2.5])[zone] AS lon,
                   (ARRAY[42.0 + random() * 9, -21.4 + random() * 0.5, 2.2 + random() * 3.5])[zone] AS lat
            FROM (SELECT 1 + (i % 10 >= 8)::int + (i % 10 >= 9)::int AS zone
                  FROM generate_series(1, 20000) i) z
        ),
        d AS (
            SELECT sqrt({_DX} * {_DX} + {_DY} * {_DY}) AS approx,
                   ST_Distance(ST_MakePoint(c.lon, c.lat)::geography, ST_MakePoint(p.lon, p.lat)::geography) AS exact
            FROM (SELECT xy.lon, xy.lat, {_SCALE} FROM origins xy) c
            CROSS JOIN LATERAL (SELECT c.lon + (random() - 0.5) * 1.4 AS lon,
                                       c.lat + (random() - 0.5) * 1.0 AS lat) p
        )
        SELECT count(*), max(abs(approx - exact) / exact) FROM d WHERE exact BETWEEN 500 AND 60000
    """

    async def measure():
        async with session_scope() as session:
            return (await session.execute(text(sql))).one()

    count, worst = run(measure)
    assert count > 5000
    print(f"écart maximal {worst:.4%} sur {count} couples")
    assert worst < 0.001, f"écart maximal {worst:.4%}"


# --- Historique mensuel ----------------------------------------------------

def test_monthly_snapshot_and_history(client, run):
    from datetime import date

    from sqlalchemy import text

    from app.database import session_scope
    from etl.snapshot import snapshot

    async def scenario():
        keys = await data.seed()
        october = await snapshot(date(2026, 10, 17))        # ramené au 1er du mois
        async with session_scope() as session:
            rows = (await session.execute(text(
                "SELECT insee, local, within_5km, within_10km, within_20km FROM indicator_history "
                "WHERE specialty = 'generaliste' AND month = '2026-10-01' ORDER BY insee"))).all()
        # Novembre : un généraliste quitte Alphaville, puis nouvelle photo.
        async with session_scope() as session:
            await session.execute(text("DELETE FROM practitioners WHERE site_key IN ('site0', 'site1')"))
        await snapshot(date(2026, 11, 3))
        again = await snapshot(date(2026, 11, 20))          # même mois : remplace, sans doublon
        async with session_scope() as session:
            months = (await session.execute(text(
                "SELECT month, (SELECT count(*) FROM indicator_history h WHERE h.month = m.month) "
                "+ (SELECT count(*) FROM isochrone_history i WHERE i.month = m.month) "
                "FROM (SELECT DISTINCT month FROM indicator_history) m ORDER BY month"))).all()
            reachable = (await session.execute(text(
                "SELECT month::text, insee, reachable FROM isochrone_history WHERE specialty = 'generaliste' "
                "AND transport = 'driving' AND minutes = 20 ORDER BY month, insee"))).all()
        return keys, october, rows, again, months, reachable

    keys, october, rows, again, months, reachable = run(scenario)
    # Temps de trajet : les isochrones de test couvrent Alphaville (3 puis 1) et Betaville (1).
    assert [tuple(r) for r in reachable] == [
        ("2026-10-01", "31001", 3), ("2026-10-01", "31002", 1), ("2026-11-01", "31001", 1), ("2026-11-01", "31002", 1)]
    # Alphaville : 3 généralistes sur place, un 4e à 24 km. Betaville : 1 sur place, et un
    # des trois d'Alphaville à 19,95 km (les deux autres sont à un peu plus de 20 km).
    # Deltaville, sans praticien à 20 km, n'a pas de ligne.
    assert [tuple(r) for r in rows] == [
        ("31001", 3, 3, 3, 3), ("31002", 1, 1, 1, 2), ("69001", 2, 2, 2, 2), ("75001", 1, 1, 1, 1)]
    assert october == 5 + 3                                 # + le pédiatre d'Alphaville, + 3 lignes en temps de trajet
    assert [str(m) for m, _ in months] == ["2026-10-01", "2026-11-01"] and months[1][1] == again

    def points(key, **params):
        response = client.get("/api/history", params={"specialty": "generaliste", **params}, headers={"X-API-Key": key})
        assert response.status_code == 200, response.text
        return response.json()["points"]

    occitanie = points(keys["ars76"])
    assert [p["period"] for p in occitanie] == ["2026-10", "2026-11"]
    # Octobre : Betaville et Deltaville sous le seuil de 2. Novembre : Alphaville aussi.
    assert [(p["communes"], p["desert_communes"], p["desert_population"], p["practitioners"]) for p in occitanie] == [
        (3, 2, 700, 4), (3, 3, 1700, 2)]
    assert occitanie[0]["coverage_pct"] == 58.8 and occitanie[1]["coverage_pct"] == 0.0
    # Le seuil s'applique à la lecture : pas besoin de recalculer les photos.
    assert [p["desert_communes"] for p in points(keys["ars76"], threshold=1)] == [1, 1]
    # Périmètre de la licence : l'administrateur voit les cinq communes.
    assert [p["communes"] for p in points(keys["admin"])] == [5, 5]
    assert points(keys["ars76"], departement="09")[0]["communes"] == 1

    # Temps de trajet : seules les deux communes dotées d'une isochrone comptent.
    driving = points(keys["ars76"], mode="isochrone", transport="driving", minutes=20)
    assert [(p["period"], p["communes"], p["desert_communes"], p["practitioners"]) for p in driving] == [
        ("2026-10", 2, 1, 4), ("2026-11", 2, 2, 2)]
    assert points(keys["ars76"], mode="isochrone", minutes=45) == []    # isochrone non précalculée


def test_apl_history_keeps_one_point_per_vintage(client, run):
    from etl import ingest_apl

    async def scenario():
        keys = await data.seed()                                         # scores 2023 : 3,1 et 2,0
        await ingest_apl.store({"31001": 2.4, "31002": 1.9, "09001": 2.2}, 2021)
        return keys

    keys = run(scenario)
    response = client.get("/api/history", params={"specialty": "generaliste", "mode": "apl"},
                          headers={"X-API-Key": keys["ars76"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["threshold"] == 2.5
    assert [(p["period"], p["communes"], p["desert_communes"], p["desert_population"], p["practitioners"])
            for p in body["points"]] == [("2021", 3, 3, 1700, None), ("2023", 2, 1, 500, None)]
    # La carte, elle, lit le millésime le plus récent.
    latest = client.get("/api/deserts", params={"specialty": "generaliste", "mode": "apl"},
                        headers={"X-API-Key": keys["ars76"]}).json()
    assert {c["insee"]: c["value"] for c in latest["communes"]} == {"31001": 3.1, "31002": 2.0, "09001": None}


def test_history_access_rules(client, run):
    keys = run(data.seed)

    def status_of(key, **params):
        return client.get("/api/history", params={"specialty": "generaliste", **params},
                          headers={"X-API-Key": key}).status_code

    assert status_of(keys["free11"]) == 403                 # plan gratuit
    assert status_of(keys["ars76"], region="84") == 403     # hors périmètre
    assert status_of(keys["ars76"], radius_km=15) == 400    # rayon non conservé
    assert status_of(keys["pro84"]) == 200
    assert status_of(keys["pro84"], mode="apl") == 403      # mode hors plan
    assert status_of(keys["admin"], mode="autre") == 400
    # Aucune photo encore : série vide, pas une erreur.
    assert client.get("/api/history", params={"specialty": "generaliste"},
                      headers={"X-API-Key": keys["admin"]}).json()["points"] == []


# --- Exploration -----------------------------------------------------------

def test_explore_by_commune_departement_and_region(client, run):
    keys = run(data.seed)

    def rows(key, **params):
        response = client.get("/api/explore", params={"specialty": "generaliste", **params},
                              headers={"X-API-Key": key})
        assert response.status_code == 200, response.text
        return {r["code"]: r for r in response.json()["rows"]}

    communes = rows(keys["ars76"])
    assert set(communes) == {"31001", "31002", "09001"}
    alpha = communes["31001"]
    assert (alpha["name"], alpha["population"], alpha["practitioners"], alpha["value"], alpha["desert"]) == (
        "Alphaville", 1000, 3, 3.0, False)
    assert alpha["density"] == 300.0                       # 3 praticiens pour 1 000 habitants
    assert communes["09001"]["practitioners"] == 0 and communes["09001"]["density"] == 0.0

    departements = rows(keys["ars76"], level="departement")
    assert departements["31"] == {
        "code": "31", "name": "31", "communes": 2, "desert_communes": 1, "population": 1500,
        "desert_population": 500, "practitioners": 4, "density": 266.7, "desert_population_pct": 33.3}
    assert departements["09"]["desert_communes"] == 1 and departements["09"]["practitioners"] == 0

    regions = rows(keys["admin"], level="region")
    assert set(regions) == {"76", "84", "11"}
    assert regions["76"]["name"] == "Occitanie" and regions["76"]["communes"] == 3
    assert regions["84"]["practitioners"] == 2
    # Périmètre de la licence, et mêmes règles d'accès que la carte.
    assert set(rows(keys["ars76"], level="region")) == {"76"}
    headers = {"X-API-Key": keys["ars76"]}
    assert client.get("/api/explore", params={"specialty": "generaliste", "region": "84"}, headers=headers).status_code == 403
    assert client.get("/api/explore", params={"specialty": "generaliste", "level": "pays"}, headers=headers).status_code == 400
    assert client.get("/api/explore", params={"specialty": "pediatrie"},
                      headers={"X-API-Key": keys["free11"]}).status_code == 403
