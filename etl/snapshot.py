"""Enregistre la photo mensuelle des indicateurs (table indicator_history).

    python -m etl.snapshot                  # mois en cours
    python -m etl.snapshot --month 2026-11

Appelé automatiquement à la fin de chaque import du RPPS. Pour chaque commune
et chaque spécialité : praticiens installés dans la commune, praticiens à
moins de 5, 10 et 20 km, et praticiens atteignables dans chaque isochrone
précalculée. Relancé pour un même mois, il remplace la photo.

L'APL n'a pas besoin de photo : chaque millésime importé est conservé.

L'historique ne se reconstitue pas après coup depuis la base : il s'accumule
à partir du premier import. Pour rattraper un mois manqué, réimporter le
fichier archivé de ce mois puis lancer ce script avec --month.
"""
import argparse
import asyncio
from datetime import date

from sqlalchemy import text

from app.database import engine, session_scope
from app.referentiel import HISTORY_RADII, SPECIALTIES
from app.scoring import _COMMUNES, _DX, _DY

_FAR = max(HISTORY_RADII) * 1000
_COUNTS = ", ".join(
    f"count(*) FILTER (WHERE q.d2 <= {(km * 1000) ** 2}) AS n{km}" for km in HISTORY_RADII
)

# Même recherche que la carte en mode rayon (app.scoring), faite une seule fois
# au plus grand rayon ; les rayons inférieurs en sont des sous-ensembles.
_COLUMNS = ", ".join(f"within_{km}km" for km in HISTORY_RADII)
_VALUES = ", ".join(f"s.n{km}" for km in HISTORY_RADII)
_SNAPSHOT_SQL = f"""
    INSERT INTO indicator_history (month, insee, specialty, local, {_COLUMNS})
    {_COMMUNES.format(where="TRUE")}
    SELECT CAST(:month AS date), c.insee, '{{specialty}}', coalesce(l.n, 0), {_VALUES}
    FROM c
    CROSS JOIN LATERAL (
        SELECT {_COUNTS}
        FROM (
            SELECT {_DX} * {_DX} + {_DY} * {_DY} AS d2
            FROM practitioners p
            WHERE p.specialty = '{{specialty}}'
              AND p.geom && ST_MakeEnvelope(
                      c.lon - 1.02 * {_FAR} / c.kx, c.lat - 1.02 * {_FAR} / c.ky,
                      c.lon + 1.02 * {_FAR} / c.kx, c.lat + 1.02 * {_FAR} / c.ky, 4326)
        ) q
    ) s
    LEFT JOIN (
        SELECT insee, count(*) AS n FROM practitioners WHERE specialty = '{{specialty}}' GROUP BY insee
    ) l ON l.insee = c.insee
    WHERE s.n{max(HISTORY_RADII)} > 0
"""


# Temps de trajet : pour chaque isochrone précalculée, quels que soient le
# transport et la durée, le nombre de praticiens qu'elle contient.
_ISOCHRONE_SQL = """
    INSERT INTO isochrone_history (month, insee, specialty, transport, minutes, reachable)
    SELECT CAST(:month AS date), i.insee, '{specialty}', i.transport, i.minutes, s.n
    FROM commune_isochrones i
    CROSS JOIN LATERAL (
        SELECT count(*) AS n FROM practitioners p
        WHERE p.specialty = '{specialty}' AND ST_Intersects(i.geom, p.geom)
    ) s
    WHERE s.n > 0
"""


def first_of_month(day: date) -> date:
    return day.replace(day=1)


async def snapshot(month: date) -> int:
    """Remplace la photo du mois donné. Renvoie le nombre de lignes écrites."""
    month = first_of_month(month)
    total = 0
    for specialty in SPECIALTIES:
        async with session_scope() as session:
            await session.execute(
                text("DELETE FROM indicator_history WHERE month = :month AND specialty = :specialty"),
                {"month": month, "specialty": specialty},
            )
            result = await session.execute(text(_SNAPSHOT_SQL.format(specialty=specialty)), {"month": month})
            total += result.rowcount
            await session.execute(
                text("DELETE FROM isochrone_history WHERE month = :month AND specialty = :specialty"),
                {"month": month, "specialty": specialty},
            )
            result = await session.execute(text(_ISOCHRONE_SQL.format(specialty=specialty)), {"month": month})
            total += result.rowcount
    return total


async def main(month: date) -> None:
    rows = await snapshot(month)
    print(f"✓ Photo des indicateurs de {month:%m/%Y} enregistrée ({rows} lignes)")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--month", help="mois à enregistrer, au format AAAA-MM (défaut : mois en cours)")
    args = parser.parse_args()
    asyncio.run(main(date.fromisoformat(f"{args.month}-01") if args.month else date.today()))
