"""Importe l'indicateur APL (accessibilité potentielle localisée) de la DREES.

    python -m etl.ingest_apl /chemin/APL_mg.xlsx --year 2023
    python -m etl.ingest_apl fichier.xlsx --year 2023 --sheet "APL 2023" --column "APL aux médecins généralistes"

Données : https://data.drees.solidarites-sante.gouv.fr (jeu « L'accessibilité
potentielle localisée (APL) »). L'APL aux médecins généralistes s'exprime en
consultations accessibles par an et par habitant.

La mise en page des classeurs change d'un millésime à l'autre (lignes de
titre, intitulés). Le script cherche donc la ligne d'en-tête et les colonnes,
puis AFFICHE ce qu'il a retenu : vérifiez-le avant de vous fier à la carte.
Les options --sheet et --column forcent le choix en cas d'erreur.
"""
import argparse
import asyncio
import re
import sys
import unicodedata
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import text

from app.database import engine, session_scope
from app.referentiel import SPECIALTIES
from etl.common import chunked, clear_cache, record_import

SPECIALTY = "generaliste"
_HEADER_SCAN_ROWS = 30


def _plain(value: object) -> str:
    """Minuscules sans accents, pour comparer des intitulés."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


def _is_code_column(label: str) -> bool:
    return bool(re.search(r"code.*(commune|insee)|^insee|^codgeo|^depcom", label))


def _is_apl_column(label: str) -> bool:
    # On écarte les variantes restreintes (« 65 ans et moins », « 62 ans »…).
    return "apl" in label and "generaliste" in label and not re.search(r"\d", label)


def find_columns(rows: list[tuple], column: str | None) -> tuple[int, int, int]:
    """Renvoie (ligne d'en-tête, colonne du code commune, colonne de l'APL)."""
    wanted = _plain(column) if column else None
    for r, row in enumerate(rows[:_HEADER_SCAN_ROWS]):
        labels = [_plain(cell) for cell in row]
        codes = [i for i, label in enumerate(labels) if _is_code_column(label)]
        if wanted:
            apls = [i for i, label in enumerate(labels) if label == wanted]
        else:
            apls = [i for i, label in enumerate(labels) if _is_apl_column(label)]
        if codes and apls:
            return r, codes[0], apls[0]
    raise SystemExit(
        "Impossible de repérer les colonnes « code commune » et « APL » dans les "
        f"{_HEADER_SCAN_ROWS} premières lignes. Précisez --sheet et --column."
    )


def read_scores(path: Path, sheet: str | None, column: str | None) -> tuple[dict[str, float], str]:
    """Renvoie ({code INSEE: APL}, description de ce qui a été lu)."""
    workbook = load_workbook(path, read_only=True, data_only=True)
    if sheet and sheet not in workbook.sheetnames:
        raise SystemExit(f"Onglet « {sheet} » absent. Onglets : {', '.join(workbook.sheetnames)}")
    worksheet = workbook[sheet] if sheet else workbook.worksheets[0]
    rows = list(worksheet.iter_rows(values_only=True))
    header_row, code_col, apl_col = find_columns(rows, column)

    scores: dict[str, float] = {}
    for row in rows[header_row + 1:]:
        code, value = row[code_col], row[apl_col]
        if code is None or value is None:
            continue
        code = str(code).strip().split(".")[0].zfill(5)
        try:
            scores[code] = float(value)
        except (TypeError, ValueError):
            continue
    description = (
        f"onglet « {worksheet.title} », en-tête ligne {header_row + 1}, "
        f"code commune = « {rows[header_row][code_col]} », APL = « {rows[header_row][apl_col]} »"
    )
    return scores, description


async def store(scores: dict[str, float], year: int) -> int:
    """Remplace les scores de ce millésime (les autres sont conservés). Renvoie le nombre de communes retenues."""
    async with session_scope() as session:
        known = set((await session.scalars(text("SELECT insee FROM communes"))).all())
        rows = [
            {"insee": insee, "specialty": SPECIALTY, "apl": apl, "year": year}
            for insee, apl in scores.items() if insee in known
        ]
        await session.execute(text("DELETE FROM access_scores WHERE specialty = :s AND year = :y"),
                              {"s": SPECIALTY, "y": year})
        for batch in chunked(rows, 5000):
            await session.execute(text(
                "INSERT INTO access_scores (insee, specialty, apl, year) "
                "VALUES (:insee, :specialty, CAST(:apl AS float8), CAST(:year AS int))"
            ), batch)
    return len(rows)


async def main(path: Path, year: int, sheet: str | None, column: str | None) -> None:
    scores, description = read_scores(path, sheet, column)
    print(f"Lu : {description}")
    if not scores:
        sys.exit("Aucune valeur lue.")
    values = sorted(scores.values())
    print(f"  {len(scores)} communes, APL médian {values[len(values) // 2]:.2f} "
          f"(min {values[0]:.2f}, max {values[-1]:.2f})")
    kept = await store(scores, year)
    print(f"✓ {kept} scores enregistrés pour « {SPECIALTIES[SPECIALTY].label} », millésime {year}")
    await record_import("apl", kept, details=f"millésime {year}")
    if kept < len(scores):
        print(f"  {len(scores) - kept} codes ignorés car absents de la table des communes "
              "(fusions de communes, ou communes non importées)")
    await clear_cache()
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--year", type=int, required=True, help="millésime des données")
    parser.add_argument("--sheet", help="nom de l'onglet (par défaut : le premier)")
    parser.add_argument("--column", help="intitulé exact de la colonne APL")
    args = parser.parse_args()
    if not args.path.is_file():
        sys.exit(f"Fichier introuvable : {args.path}")
    asyncio.run(main(args.path, args.year, args.sheet, args.column))
