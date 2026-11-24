"""Charge les praticiens depuis l'extraction publique de l'Annuaire Santé (RPPS).

    python -m etl.ingest_rpps --download          # dernière publication de l'ANS
    python -m etl.ingest_rpps /chemin/ps-libreacces-personne-activite.txt

Source : jeu de données « Annuaire Santé — extractions en libre accès » sur
data.gouv.fr (texte, séparateur « | », une ligne par praticien × activité ×
savoir-faire).

Le script ne garde que les spécialités suivies (app.referentiel), géocode les
adresses par lots auprès du service de la Géoplateforme IGN, puis remplace le
contenu de la table : les praticiens absents du nouveau fichier sont retirés.
Quand une adresse n'est pas géocodable, le praticien est placé au centre de
sa commune plutôt qu'écarté.
"""
import argparse
import asyncio
import csv
import hashlib
import io
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import text
from tqdm import tqdm

from app.config import get_settings
from app.database import engine, session_scope
from app.referentiel import RPPS_CODE_TO_SPECIALTY
from etl.common import chunked, clear_cache, get_json, record_import, with_retries
from etl.snapshot import snapshot

BATCH_SIZE = 5000
# En dessous de ce score, le résultat du géocodeur est trop incertain.
MIN_GEOCODING_SCORE = 0.4
PHYSICIAN = "10"  # code profession « Médecin »

# Champ interne → intitulé de colonne dans le fichier de l'ANS.
COLUMNS = {
    "rpps": "Identifiant PP",
    "last_name": "Nom d'exercice",
    "first_name": "Prénom d'exercice",
    "profession": "Code profession",
    "rpps_code": "Code savoir-faire",
    "rpps_label": "Libellé savoir-faire",
    "street_number": "Numéro Voie (coord. structure)",
    "street_suffix": "Indice répétition voie (coord. structure)",
    "street_type": "Libellé type de voie (coord. structure)",
    "street_name": "Libellé Voie (coord. structure)",
    "postal_code": "Code postal (coord. structure)",
    "insee": "Code commune (coord. structure)",
    "city": "Libellé commune (coord. structure)",
    # Présente uniquement dans l'extraction à accès restreint.
    "birth_date": "Date de naissance",
}
REQUIRED = ("rpps", "rpps_code", "postal_code", "city", "street_name")


def normalise_insee(code: str) -> str:
    """Ramène un arrondissement de Paris, Lyon ou Marseille à sa commune."""
    if len(code) == 5 and code.isdigit():
        if "75101" <= code <= "75120":
            return "75056"
        if "69381" <= code <= "69389":
            return "69123"
        if "13201" <= code <= "13216":
            return "13055"
    return code


def column_index(header: list[str]) -> dict[str, int]:
    """Position de chaque champ attendu dans l'en-tête ; s'arrête si une colonne requise manque."""
    labels = [h.strip().lstrip("\ufeff") for h in header]
    index = {field: labels.index(label) for field, label in COLUMNS.items() if label in labels}
    missing = [COLUMNS[f] for f in REQUIRED if f not in index]
    if missing:
        raise SystemExit(f"Colonnes absentes du fichier : {', '.join(missing)}")
    return index


def date_from_filename(name: str) -> date | None:
    """Date d'extraction portée par le nom du fichier (…_AAAAMMJJhhmm.txt), si présente."""
    match = re.search(r"(20\d{2})(\d{2})(\d{2})\d{4}\D*$", name)
    try:
        return date(*map(int, match.groups())) if match else None
    except ValueError:
        return None


# --- Téléchargement depuis data.gouv.fr ---------------------------------------

MIN_FILE_SIZE = 50_000_000  # le fichier complet pèse plusieurs centaines de Mo


async def find_resource(client: httpx.AsyncClient) -> dict:
    """Repère le fichier « personne-activité » dans le jeu de données de l'ANS."""
    dataset = await get_json(client, get_settings().rpps_dataset_url, {})
    for resource in dataset.get("resources", []):
        title = re.sub(r"[^a-z]", "", str(resource.get("title", "")).lower())
        if "personneactivite" in title:
            modified = str(resource.get("last_modified") or "")[:10]
            return {
                "title": resource["title"],
                # « latest » est l'adresse stable ; « url » change à chaque publication.
                "url": resource.get("latest") or resource["url"],
                "size": resource.get("filesize"),
                "date": date.fromisoformat(modified) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", modified) else None,
            }
    raise SystemExit("Fichier « personne-activité » introuvable dans le jeu de données data.gouv.fr "
                     f"({get_settings().rpps_dataset_url}).")


async def download(client: httpx.AsyncClient, url: str, destination: Path) -> int:
    """Télécharge vers un fichier, sans tout charger en mémoire. Renvoie la taille."""
    async def call() -> int:
        size = 0
        async with client.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            with open(destination, "wb") as f:
                async for chunk in response.aiter_bytes(1 << 20):
                    f.write(chunk)
                    size += len(chunk)
            expected = response.headers.get("content-length")
            if expected and "content-encoding" not in response.headers and int(expected) != size:
                raise httpx.TransportError(f"téléchargement tronqué ({size} octets sur {expected})")
        return size

    return await with_retries(call)


def _encoding(path: Path) -> str:
    with open(path, "rb") as f:
        sample = f.read(200_000)
    try:
        sample.decode("utf-8")
        return "utf-8-sig"
    except UnicodeDecodeError as exc:
        # Un caractère coupé en fin d'échantillon n'est pas une erreur d'encodage.
        return "utf-8-sig" if exc.start > len(sample) - 4 else "cp1252"


def read_sites(path: Path, unmapped: Counter | None = None) -> Iterator[dict]:
    """Parcourt le fichier et renvoie un lieu d'exercice par (praticien, spécialité, adresse)."""
    csv.field_size_limit(10_000_000)
    seen: set[str] = set()
    with open(path, encoding=_encoding(path), newline="") as f:
        reader = csv.reader(f, delimiter="|")
        index = column_index(next(reader))

        def get(row: list[str], field: str) -> str:
            i = index.get(field)
            return row[i].strip() if i is not None and i < len(row) else ""

        for row in reader:
            code = get(row, "rpps_code")
            specialty = RPPS_CODE_TO_SPECIALTY.get(code)
            if specialty is None:
                if unmapped is not None and code and get(row, "profession") == PHYSICIAN:
                    unmapped[(code, get(row, "rpps_label"))] += 1
                continue
            rpps, postal_code = get(row, "rpps"), get(row, "postal_code")
            if not rpps or not postal_code:
                continue
            address = " ".join(filter(None, (
                get(row, "street_number"), get(row, "street_suffix"),
                get(row, "street_type"), get(row, "street_name"),
            )))
            site_key = hashlib.md5(
                f"{rpps}|{specialty}|{postal_code}|{address.lower()}".encode()
            ).hexdigest()
            if site_key in seen:
                continue
            seen.add(site_key)
            birth = get(row, "birth_date")
            yield {
                "site_key": site_key,
                "rpps": rpps[:20],
                "last_name": get(row, "last_name")[:100],
                "first_name": get(row, "first_name")[:100],
                "specialty": specialty,
                "rpps_code": code,
                "address": address[:300],
                "postal_code": postal_code[:5],
                "city": get(row, "city")[:150],
                "insee": normalise_insee(get(row, "insee")) or None,
                "birth_year": int(birth[:4]) if birth[:4].isdigit() and 1900 < int(birth[:4]) < 2010 else None,
            }


async def geocode(client: httpx.AsyncClient, rows: list[dict]) -> None:
    """Complète chaque ligne avec lon, lat et geocoding_score (None si échec)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "adresse", "ville", "citycode"])
    for i, row in enumerate(rows):
        writer.writerow([i, row["address"], f"{row['postal_code']} {row['city']}", row["insee"] or ""])

    async def call() -> httpx.Response:
        response = await client.post(
            get_settings().geocoder_csv_url,
            files={"data": ("adresses.csv", buffer.getvalue().encode(), "text/csv")},
            data={
                "columns": ["adresse", "ville"],
                "citycode": "citycode",
                "result_columns": ["latitude", "longitude", "result_score", "result_citycode"],
            },
        )
        response.raise_for_status()
        return response

    response = await with_retries(call)
    for row in rows:
        row.update(lon=None, lat=None, geocoding_score=0.0)
    for line in csv.DictReader(io.StringIO(response.text)):
        try:
            row = rows[int(line["id"])]
            score = float(line.get("result_score") or 0)
            lat, lon = float(line["latitude"]), float(line["longitude"])
        except (KeyError, ValueError, IndexError):
            continue
        if score >= MIN_GEOCODING_SCORE:
            row.update(lon=lon, lat=lat, geocoding_score=score)
            row["insee"] = row["insee"] or normalise_insee(line.get("result_citycode") or "") or None


# Le point géocodé, à défaut le centre de la commune. Sans l'un ni l'autre,
# la ligne n'est pas insérée.
UPSERT = text("""
    INSERT INTO practitioners
        (site_key, rpps, last_name, first_name, specialty, rpps_code, address,
         postal_code, city, insee, geom, geocoding_score, birth_year, updated_at)
    SELECT :site_key, :rpps, :last_name, :first_name, :specialty, :rpps_code, :address,
           :postal_code, :city, c.insee,
           COALESCE(ST_SetSRID(ST_MakePoint(CAST(:lon AS float8), CAST(:lat AS float8)), 4326),
                    c.centroid),
           CAST(:geocoding_score AS float8), CAST(:birth_year AS int), now()
    FROM (SELECT 1) one
    LEFT JOIN communes c ON c.insee = CAST(:insee AS varchar)
    WHERE CAST(:lon AS float8) IS NOT NULL OR c.insee IS NOT NULL
    ON CONFLICT (site_key) DO UPDATE SET
        last_name = EXCLUDED.last_name, first_name = EXCLUDED.first_name,
        rpps_code = EXCLUDED.rpps_code, city = EXCLUDED.city, insee = EXCLUDED.insee,
        geom = EXCLUDED.geom, geocoding_score = EXCLUDED.geocoding_score,
        birth_year = COALESCE(EXCLUDED.birth_year, practitioners.birth_year),
        updated_at = now()
""")

ATTACH_COMMUNES = text("""
    UPDATE practitioners p SET insee = c.insee
    FROM communes c
    WHERE p.insee IS NULL AND ST_Covers(c.geom, p.geom)
""")


async def ingest(path: Path, client: httpx.AsyncClient, keep_stale: bool = False) -> dict:
    started = datetime.now(timezone.utc)
    unmapped: Counter = Counter()
    stats = Counter()

    async with session_scope() as session:
        before = await session.scalar(text("SELECT count(*) FROM practitioners"))

    progress = tqdm(desc="Lieux d'exercice", unit="")
    for batch in chunked(read_sites(path, unmapped), BATCH_SIZE):
        await geocode(client, batch)
        async with session_scope() as session:
            await session.execute(UPSERT, batch)
        stats["lus"] += len(batch)
        stats["géocodés à l'adresse"] += sum(r["lon"] is not None for r in batch)
        progress.update(len(batch))
    progress.close()

    async with session_scope() as session:
        await session.execute(ATTACH_COMMUNES)
        loaded = await session.scalar(
            text("SELECT count(*) FROM practitioners WHERE updated_at >= :t"), {"t": started})
        stats["chargés"] = loaded
        stats["écartés (ni adresse ni commune reconnue)"] = stats["lus"] - loaded
        stats["placés au centre de leur commune"] = loaded - stats["géocodés à l'adresse"]

        # Garde-fou : un fichier tronqué ou erroné ne doit pas vider la base.
        suspicious = not keep_stale and loaded < before * 0.5
        if keep_stale:
            pass
        elif suspicious:
            print(f"⚠ Le fichier ne contient que {loaded} lieux contre {before} en base : "
                  "anciennes lignes conservées. Vérifiez le fichier.")
        else:
            removed = await session.execute(
                text("DELETE FROM practitioners WHERE updated_at < :t"), {"t": started})
            stats["retirés (absents du nouveau fichier)"] = removed.rowcount

    return {"stats": dict(stats), "unmapped": unmapped, "suspicious": suspicious}


def report(result: dict) -> None:
    print("\nBilan")
    for label, value in result["stats"].items():
        print(f"  {value:>8}  {label}")
    if result["unmapped"]:
        print("\nSavoir-faire de médecins non suivis (les 15 plus fréquents).")
        print("Pour en suivre un, ajoutez son code dans app/referentiel.py :")
        for (code, label), n in result["unmapped"].most_common(15):
            print(f"  {n:>8}  {code}  {label}")


async def main(path: Path | None, keep_stale: bool, keep: Path | None = None) -> None:
    """Importe `path`, ou la dernière publication de l'ANS si `path` est None.

    `keep` : où conserver le fichier téléchargé (pour l'archiver), au lieu de le jeter.
    """
    async with httpx.AsyncClient(timeout=300) as client:
        with tempfile.TemporaryDirectory() as tmp:
            if path is None:
                resource = await find_resource(client)
                path = keep or Path(tmp) / "rpps.txt"
                print(f"Téléchargement de « {resource['title']} » (publié le {resource['date'] or '?'})…")
                size = await download(client, resource["url"], path)
                print(f"  {size / 1e6:.0f} Mo")
                if size < MIN_FILE_SIZE:
                    sys.exit("Fichier anormalement petit : import abandonné, données inchangées.")
                source_date, origin = resource["date"], "téléchargé depuis data.gouv.fr"
            else:
                source_date, origin = date_from_filename(path.name), f"fichier {path.name}"
            result = await ingest(path, client, keep_stale)
    report(result)
    await clear_cache()
    if result["suspicious"]:
        # Code de sortie non nul : une exécution planifiée doit signaler l'anomalie.
        await engine.dispose()
        sys.exit(1)
    await record_import("rpps", result["stats"]["chargés"], source_date, origin)
    # Photo mensuelle : c'est elle qui permet de suivre l'évolution des territoires.
    month = source_date or date.today()
    rows = await snapshot(month)
    print(f"✓ Photo des indicateurs de {month:%m/%Y} enregistrée ({rows} lignes)")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, nargs="?", help="fichier déjà téléchargé")
    parser.add_argument("--download", action="store_true",
                        help="télécharger la dernière publication depuis data.gouv.fr")
    parser.add_argument("--keep", type=Path, metavar="FICHIER",
                        help="avec --download : conserver le fichier téléchargé à cet emplacement")
    parser.add_argument("--keep-stale", action="store_true",
                        help="ne pas retirer les praticiens absents du fichier")
    args = parser.parse_args()
    if bool(args.path) == args.download:
        parser.error("indiquer soit un fichier, soit --download")
    if args.keep and not args.download:
        parser.error("--keep ne s'utilise qu'avec --download")
    if args.path and not args.path.is_file():
        sys.exit(f"Fichier introuvable : {args.path}")
    asyncio.run(main(args.path, args.keep_stale, args.keep))
