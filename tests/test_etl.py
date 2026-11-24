"""Tests des imports. Les services externes (API Géo, géocodeur, Valhalla) sont
simulés d'après leur format documenté ; la base, elle, est réelle."""
import csv
import email
import io
from collections import Counter

import httpx
import pytest
from openpyxl import Workbook
from sqlalchemy import text

from app.database import session_scope
from app.isochrones import fetch_valhalla
from etl import ingest_apl, ingest_communes, ingest_rpps, precompute_isochrones
from tests import data


async def query(sql: str, **params) -> list:
    async with session_scope() as session:
        return (await session.execute(text(sql), params)).all()


def square(lon: float, lat: float, half: float) -> list:
    return [[[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half],
             [lon - half, lat + half], [lon - half, lat - half]]]


# --- Communes --------------------------------------------------------------

def geo_api(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/departements":
        return httpx.Response(200, json=[{"code": "31"}, {"code": "975"}])
    if request.url.path == "/departements/31/communes":
        assert request.url.params["format"] == "geojson"
        return httpx.Response(200, json={"type": "FeatureCollection", "features": [
            {"type": "Feature",
             "properties": {"nom": "Toulouse", "code": "31555", "codeDepartement": "31",
                            "codeRegion": "76", "population": 500000,
                            "centre": {"type": "Point", "coordinates": [1.44, 43.6]}},
             "geometry": {"type": "Polygon", "coordinates": square(1.44, 43.6, 0.1)}},
            # Sans centre ni population : le script doit s'en accommoder.
            {"type": "Feature",
             "properties": {"nom": "L'Union", "code": "31561", "codeDepartement": "31", "codeRegion": "76"},
             "geometry": {"type": "MultiPolygon", "coordinates": [square(1.48, 43.65, 0.01)]}},
        ]})
    # Collectivité d'outre-mer : pas de région, donc ignorée.
    return httpx.Response(200, json={"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"nom": "Miquelon", "code": "97501", "codeDepartement": "975"},
         "geometry": {"type": "Polygon", "coordinates": square(-56.3, 47.1, 0.1)}}]})


def test_ingest_communes(run):
    async def scenario():
        await data.truncate()
        async with httpx.AsyncClient(transport=httpx.MockTransport(geo_api)) as client:
            total = await ingest_communes.ingest(client)
            await ingest_communes.ingest(client)  # rejouable sans doublon
        rows = await query(
            "SELECT insee, name, region, population, GeometryType(geom), ST_IsValid(geom), "
            "ST_Covers(geom, centroid), round(ST_X(centroid)::numeric, 2)::float FROM communes ORDER BY insee")
        return total, rows

    total, rows = run(scenario)
    assert total == 2
    assert [tuple(r) for r in rows] == [
        ("31555", "Toulouse", "76", 500000, "MULTIPOLYGON", True, True, 1.44),
        ("31561", "L'Union", "76", 0, "MULTIPOLYGON", True, True, 1.48),
    ]


# --- RPPS ------------------------------------------------------------------

RPPS_HEADER = [
    "Type d'identifiant PP", "Identifiant PP", "Nom d'exercice", "Prénom d'exercice",
    "Code profession", "Libellé profession", "Code savoir-faire", "Libellé savoir-faire",
    "Numéro Voie (coord. structure)", "Indice répétition voie (coord. structure)",
    "Libellé type de voie (coord. structure)", "Libellé Voie (coord. structure)",
    "Code postal (coord. structure)", "Code commune (coord. structure)",
    "Libellé commune (coord. structure)", "",
]
#        rpps   nom        code prof   savoir-faire                  n°    type    voie          cp       insee    ville
RPPS_ROWS = [
    ("1001", "MARTIN", "10", "SM54", "Médecine générale", "12", "RUE", "DE LA PAIX", "31000", "31001", "ALPHAVILLE"),
    # Même praticien, même adresse, ligne répétée : un seul lieu d'exercice.
    ("1001", "MARTIN", "10", "SM54", "Médecine générale", "12", "RUE", "DE LA PAIX", "31000", "31001", "ALPHAVILLE"),
    # Adresse introuvable : placé au centre de sa commune.
    ("1002", "DURAND", "10", "SM26", "Qualifié en Médecine générale", "", "", "LIEU DIT INTROUVABLE", "31000", "31001", "ALPHAVILLE"),
    # Commune absente du fichier : retrouvée par le géocodeur puis par l'emprise.
    ("1003", "PETIT", "10", "SM40", "Pédiatrie", "3", "AVENUE", "DES LILAS", "69000", "", "GAMMAVILLE"),
    # Savoir-faire non suivi : ignoré, mais signalé dans le bilan.
    ("1004", "LEROY", "10", "SM31", "Neuro-chirurgie", "1", "RUE", "X", "31000", "31001", "ALPHAVILLE"),
    # Autre profession : ignorée en silence.
    ("1005", "MOREAU", "60", "", "", "1", "RUE", "X", "31000", "31001", "ALPHAVILLE"),
    # Ni adresse ni commune connue : écarté.
    ("1006", "ROUX", "10", "SM54", "Médecine générale", "", "", "NULLE PART", "99000", "99999", "INCONNUE"),
]


def write_rpps(path, rows=RPPS_ROWS):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="|")
        writer.writerow(RPPS_HEADER)
        for rpps, name, prof, code, label, num, kind, street, cp, insee, city in rows:
            writer.writerow(["8", rpps, name, "Camille", prof, "Médecin", code, label,
                             num, "", kind, street, cp, insee, city, ""])


GEOCODED = {  # adresse -> (lat, lon, score, code commune)
    "12 RUE DE LA PAIX": (43.601, 1.441, 0.93, "31001"),
    "3 AVENUE DES LILAS": (45.761, 4.831, 0.88, "69999"),   # code inconnu de notre table
    "LIEU DIT INTROUVABLE": (43.9, 1.9, 0.21, "31001"),     # score trop faible
}
geocoder_calls = Counter()


def geocoder(request: httpx.Request) -> httpx.Response:
    message = email.message_from_bytes(
        b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.content)
    parts = {}
    for part in message.get_payload():
        parts.setdefault(part.get_param("name", header="content-disposition"), []).append(
            part.get_payload(decode=True).decode())
    assert parts["columns"] == ["adresse", "ville"] and parts["citycode"] == ["citycode"]
    geocoder_calls["requests"] += 1

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "adresse", "ville", "citycode", "latitude", "longitude", "result_score", "result_citycode"])
    for line in csv.DictReader(io.StringIO(parts["data"][0])):
        lat, lon, score, code = GEOCODED.get(line["adresse"], ("", "", "", ""))
        writer.writerow([line["id"], line["adresse"], line["ville"], line["citycode"], lat, lon, score, code])
    return httpx.Response(200, text=out.getvalue())


def test_read_sites_maps_specialties_and_reports_the_rest(tmp_path):
    write_rpps(tmp_path / "rpps.txt")
    unmapped = Counter()
    sites = list(ingest_rpps.read_sites(tmp_path / "rpps.txt", unmapped))
    assert [(s["rpps"], s["specialty"]) for s in sites] == [
        ("1001", "generaliste"), ("1002", "generaliste"), ("1003", "pediatrie"), ("1006", "generaliste")]
    assert sites[0]["address"] == "12 RUE DE LA PAIX"
    assert dict(unmapped) == {("SM31", "Neuro-chirurgie"): 1}


def test_read_sites_rejects_a_file_without_the_expected_columns(tmp_path):
    (tmp_path / "autre.txt").write_text("a|b|c\n1|2|3\n")
    with pytest.raises(SystemExit, match="Colonnes absentes"):
        list(ingest_rpps.read_sites(tmp_path / "autre.txt"))


def test_cp1252_files_are_read(tmp_path):
    path = tmp_path / "rpps.txt"
    write_rpps(path, RPPS_ROWS[:1])
    path.write_bytes(path.read_text(encoding="utf-8").encode("cp1252"))
    assert next(ingest_rpps.read_sites(path))["first_name"] == "Camille"


@pytest.mark.parametrize("code,expected", [
    ("75108", "75056"), ("69383", "69123"), ("13205", "13055"), ("31555", "31555"), ("2A004", "2A004"), ("", "")])
def test_arrondissements_are_mapped_to_their_commune(code, expected):
    assert ingest_rpps.normalise_insee(code) == expected


def test_ingest_rpps(run, tmp_path):
    write_rpps(tmp_path / "rpps.txt")

    async def scenario():
        await data.truncate()
        await data.seed_communes()
        # Un praticien d'un import précédent, absent du nouveau fichier.
        await query("INSERT INTO practitioners (site_key, rpps, last_name, first_name, specialty, rpps_code, "
                    "address, postal_code, city, geom, updated_at) VALUES ('ancien', '999', 'PARTI', 'X', "
                    "'generaliste', 'SM54', 'a', '31000', 'v', ST_SetSRID(ST_MakePoint(1.44, 43.6), 4326), "
                    "now() - interval '30 days') RETURNING id")
        async with httpx.AsyncClient(transport=httpx.MockTransport(geocoder)) as client:
            result = await ingest_rpps.ingest(tmp_path / "rpps.txt", client)
            again = await ingest_rpps.ingest(tmp_path / "rpps.txt", client)
        rows = await query(
            "SELECT rpps, specialty, insee, geocoding_score, round(ST_Y(geom)::numeric, 3)::float "
            "FROM practitioners ORDER BY rpps")
        return result, again, rows

    result, again, rows = run(scenario)
    assert [tuple(r) for r in rows] == [
        ("1001", "generaliste", "31001", 0.93, 43.601),
        ("1002", "generaliste", "31001", 0.0, 43.6),      # centre de la commune
        ("1003", "pediatrie", "69001", 0.88, 45.761),     # commune retrouvée par l'emprise
    ]
    assert result["stats"]["lus"] == 4
    assert result["stats"]["chargés"] == 3
    assert result["stats"]["géocodés à l'adresse"] == 2
    assert result["stats"]["placés au centre de leur commune"] == 1
    assert result["stats"]["retirés (absents du nouveau fichier)"] == 1
    assert list(result["unmapped"]) == [("SM31", "Neuro-chirurgie")]
    # Un second import du même fichier ne change rien.
    assert again["stats"]["chargés"] == 3 and again["stats"]["retirés (absents du nouveau fichier)"] == 0


def test_a_truncated_file_does_not_empty_the_table(run, tmp_path, capsys):
    write_rpps(tmp_path / "petit.txt", RPPS_ROWS[:1])

    async def scenario():
        await data.seed()  # 8 praticiens en base
        async with httpx.AsyncClient(transport=httpx.MockTransport(geocoder)) as client:
            await ingest_rpps.ingest(tmp_path / "petit.txt", client)
        return (await query("SELECT count(*) FROM practitioners"))[0][0]

    assert run(scenario) == 9
    assert "anciennes lignes conservées" in capsys.readouterr().out


# --- APL -------------------------------------------------------------------

def write_apl(path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "APL 2023"
    sheet.append(["Accessibilité potentielle localisée (APL) aux médecins généralistes"])
    sheet.append(["Source : SNDS, calculs DREES"])
    sheet.append([])
    sheet.append(["Code commune INSEE", "Commune", "APL aux médecins généralistes",
                  "APL aux médecins généralistes de 65 ans et moins", "Population standardisée"])
    sheet.append(["31001", "Alphaville", 3.42, 3.1, 1012.5])
    sheet.append([9001, "Deltaville", 1.8, 1.2, 190.0])      # code lu comme un nombre par le tableur
    sheet.append(["31002", "Betaville", None, None, 480.0])  # valeur absente
    sheet.append(["99999", "Ailleurs", 5.0, 5.0, 10.0])      # commune inconnue de la base
    workbook.save(path)


def test_ingest_apl(run, tmp_path):
    write_apl(tmp_path / "apl.xlsx")
    scores, description = ingest_apl.read_scores(tmp_path / "apl.xlsx", None, None)
    assert scores == {"31001": 3.42, "09001": 1.8, "99999": 5.0}
    assert "ligne 4" in description and "« APL aux médecins généralistes »" in description

    async def scenario():
        await data.seed()  # contient d'anciens scores, à remplacer
        kept = await ingest_apl.store(scores, 2023)
        return kept, await query("SELECT insee, apl, year FROM access_scores ORDER BY insee")

    kept, rows = run(scenario)
    assert kept == 2
    assert [tuple(r) for r in rows] == [("09001", 1.8, 2023), ("31001", 3.42, 2023)]


def test_apl_vintages_are_kept_side_by_side(run):
    async def scenario():
        await data.seed()                                   # scores 2023
        await ingest_apl.store({"31001": 2.9}, 2022)
        await ingest_apl.store({"31001": 2.8}, 2022)        # même millésime : remplacé
        return await query("SELECT year, count(*) FROM access_scores GROUP BY year ORDER BY year")

    assert [tuple(r) for r in run(scenario)] == [(2022, 1), (2023, 2)]


def test_apl_column_can_be_forced(tmp_path):
    write_apl(tmp_path / "apl.xlsx")
    scores, _ = ingest_apl.read_scores(
        tmp_path / "apl.xlsx", "APL 2023", "APL aux médecins généralistes de 65 ans et moins")
    assert scores["31001"] == 3.1
    with pytest.raises(SystemExit, match="Onglet"):
        ingest_apl.read_scores(tmp_path / "apl.xlsx", "Absent", None)


# --- Isochrones ------------------------------------------------------------

valhalla_calls = Counter()


def valhalla(request: httpx.Request) -> httpx.Response:
    import json
    body = json.loads(request.content)
    location = body["locations"][0]
    valhalla_calls[round(location["lat"], 2)] += 1
    assert body["costing"] == "auto" and body["polygons"] is True
    if round(location["lat"], 2) == 42.6:  # Deltaville : aucune route à proximité
        return httpx.Response(400, json={"error_code": 171, "error": "No suitable edges near location"})
    minutes = [c["time"] for c in body["contours"]]
    # Valhalla renvoie les contours du plus grand au plus petit.
    features = [
        {"type": "Feature", "properties": {"contour": m, "metric": "time"},
         "geometry": {"type": "Polygon", "coordinates": square(location["lon"], location["lat"], m / 1000)}}
        for m in sorted(minutes, reverse=True)
    ]
    return httpx.Response(200, json={"type": "FeatureCollection", "features": features})


def test_precompute_isochrones(run):
    async def scenario():
        await data.truncate()
        await data.seed_communes()
        async with httpx.AsyncClient(transport=httpx.MockTransport(valhalla)) as client:
            first = await precompute_isochrones.precompute(
                client, fetch_valhalla, "76", [10, 20, 30], "driving", concurrency=2, force=False)
            second = await precompute_isochrones.precompute(
                client, fetch_valhalla, "76", [10, 20, 30], "driving", concurrency=2, force=False)
        rows = await query(
            "SELECT insee, minutes, GeometryType(geom), round((ST_XMax(geom) - ST_XMin(geom))::numeric, 3)::float "
            "FROM commune_isochrones ORDER BY insee, minutes")
        return first, second, rows

    first, second, rows = run(scenario)
    assert first == {"pending": 3, "done": 2, "failed": 1}
    # Chaque durée a reçu SON contour, malgré l'ordre inversé de la réponse.
    assert [tuple(r) for r in rows] == [
        (insee, m, "MULTIPOLYGON", m * 2 / 1000) for insee in ("31001", "31002") for m in (10, 20, 30)]
    # Reprise : seule la commune en échec est retentée.
    assert second == {"pending": 1, "done": 0, "failed": 1}
    assert valhalla_calls[43.6] == 2  # une requête par commune réussie, pas de recalcul


# --- Téléchargement du RPPS et suivi de fraîcheur --------------------------

def data_gouv(file_content: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/1/datasets/") and "/r/" not in request.url.path:
            return httpx.Response(200, json={"resources": [
                {"title": "ps-libreacces-savoirfaire.txt", "url": "https://static.example/savoirfaire.txt"},
                {"title": "ps-libreacces-personne-activite.txt", "url": "https://static.example/horodate.txt",
                 "latest": "https://www.data.gouv.fr/api/1/datasets/r/stable", "filesize": 794_100_000,
                 "last_modified": "2026-11-22T12:42:10+00:00"},
            ]})
        if request.url.path == "/api/1/datasets/r/stable":
            return httpx.Response(302, headers={"location": "https://static.example/horodate.txt"})
        assert str(request.url) == "https://static.example/horodate.txt"
        return httpx.Response(200, content=file_content)
    return handler


def test_latest_rpps_file_is_found_and_downloaded(run, tmp_path):
    from datetime import date
    write_rpps(tmp_path / "source.txt")
    content = (tmp_path / "source.txt").read_bytes()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(data_gouv(content))) as client:
            resource = await ingest_rpps.find_resource(client)
            size = await ingest_rpps.download(client, resource["url"], tmp_path / "recu.txt")
        return resource, size

    resource, size = run(scenario)
    assert resource["title"] == "ps-libreacces-personne-activite.txt"
    assert resource["url"].endswith("/r/stable") and resource["date"] == date(2026, 11, 22)
    assert size == len(content) and (tmp_path / "recu.txt").read_bytes() == content
    # Le fichier reçu est lisible par l'import.
    assert len(list(ingest_rpps.read_sites(tmp_path / "recu.txt"))) == 4


async def exit_message(call) -> str:
    """Message du SystemExit levé par `call` (attrapé ici : il arrêterait la boucle de test)."""
    try:
        await call()
    except SystemExit as exc:
        return str(exc)
    return ""


def test_missing_rpps_resource_is_an_explicit_error(run):
    async def scenario():
        transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"resources": [{"title": "autre.txt", "url": "x"}]}))
        async with httpx.AsyncClient(transport=transport) as client:
            return await exit_message(lambda: ingest_rpps.find_resource(client))

    assert "introuvable" in run(scenario)


@pytest.mark.parametrize("name,expected", [
    ("PS_LibreAcces_Personne_activite_202611221242.txt", (2026, 11, 22)),
    ("ps-libreacces-personne-activite.txt", None), ("rpps_209913991242.txt", None),
])
def test_date_from_filename(name, expected):
    from datetime import date
    assert ingest_rpps.date_from_filename(name) == (date(*expected) if expected else None)


def test_a_suspicious_import_is_flagged(run, tmp_path):
    write_rpps(tmp_path / "petit.txt", RPPS_ROWS[:1])

    async def scenario():
        await data.seed()
        async with httpx.AsyncClient(transport=httpx.MockTransport(geocoder)) as client:
            small = await ingest_rpps.ingest(tmp_path / "petit.txt", client)
            forced = await ingest_rpps.ingest(tmp_path / "petit.txt", client, keep_stale=True)
        return small, forced

    small, forced = run(scenario)
    assert small["suspicious"] is True and forced["suspicious"] is False


def test_imports_are_recorded_and_listed(client, run):
    from datetime import date

    from etl.common import record_import

    async def scenario():
        keys = await data.seed()
        await record_import("rpps", 100, date(2026, 10, 1), "premier import")
        await record_import("rpps", 250, date(2026, 11, 22), "téléchargé depuis data.gouv.fr")
        await record_import("communes", 34900, details="API Géo")
        return keys

    keys = run(scenario)
    assert client.get("/api/sources").status_code == 401
    sources = {s["name"]: s for s in client.get("/api/sources", headers={"X-API-Key": keys["free11"]}).json()}
    assert set(sources) == {"communes", "rpps"}
    # Un nouvel import remplace le précédent.
    assert sources["rpps"]["rows"] == 250 and sources["rpps"]["source_date"] == "2026-11-22"
    assert sources["communes"]["source_date"] is None and sources["communes"]["imported_at"]


# --- Contrôle des sources externes -----------------------------------------

def test_check_sources_accepts_the_expected_formats(run, tmp_path):
    from etl import check_sources
    write_rpps(tmp_path / "source.txt")
    GEOCODED["14 AVENUE DUQUESNE"] = (48.8507, 2.3094, 0.97, "75107")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(data_gouv((tmp_path / "source.txt").read_bytes()))) as c:
            rpps = await check_sources.check_rpps(c)
        async with httpx.AsyncClient(transport=httpx.MockTransport(geocoder)) as c:
            located = await check_sources.check_geocoder(c)
        return rpps, located

    rpps, located = run(scenario)
    assert "2026-11-22" in rpps and "colonnes reconnues" in rpps and "score 0.97" in located


def test_check_sources_detects_a_changed_file_format(run):
    from etl import check_sources

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(data_gouv(b"id|nom|prenom\n1|A|B\n"))) as c:
            return await exit_message(lambda: check_sources.check_rpps(c))

    assert "Colonnes absentes" in run(scenario)


def test_check_sources_detects_a_wrong_geocoding(run):
    from etl import check_sources
    GEOCODED["14 AVENUE DUQUESNE"] = (43.6, 1.44, 0.9, "31555")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(geocoder)) as c:
            return await exit_message(lambda: check_sources.check_geocoder(c))

    assert "mal localisée" in run(scenario)


def test_schema_upgrade_adds_year_to_apl_key(run):
    """Une base créée avant l'historique de l'APL est mise à niveau par init_schema."""
    from app.database import engine, init_schema

    async def scenario():
        async with engine.begin() as conn:
            await conn.execute(text("ALTER TABLE access_scores DROP CONSTRAINT access_scores_pkey"))
            await conn.execute(text("ALTER TABLE access_scores ADD PRIMARY KEY (insee, specialty)"))
        await init_schema()
        await init_schema()  # rejouable sans erreur
        async with engine.connect() as conn:
            return (await conn.execute(text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'access_scores'::regclass AND contype = 'p'"))).scalar_one()

    assert run(scenario) == "PRIMARY KEY (insee, specialty, year)"
