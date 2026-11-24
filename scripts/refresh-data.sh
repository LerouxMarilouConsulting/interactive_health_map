#!/usr/bin/env bash
# Met à jour les données sur le serveur : communes, puis praticiens (dernière
# publication de l'ANS). Lancé chaque mois par GitHub Actions (donnees.yml),
# ou à la main :
#
#   scripts/refresh-data.sh
#
# Le site reste en service pendant l'import. Le script se termine en erreur si
# une étape échoue ou si le fichier reçu paraît anormal ; les données en place
# sont alors conservées.
set -uo pipefail

cd "$(dirname "$0")/.."
status=0

run() {
    echo
    echo "== $*"
    # TQDM_DISABLE : pas de barre de progression dans un journal.
    docker compose run --rm --no-deps -T -e TQDM_DISABLE=1 api python -m "$@" || status=1
}

run etl.ingest_communes
run etl.ingest_rpps --download

echo
if ((status)); then
    echo "✗ Mise à jour incomplète : voir les messages ci-dessus." >&2
else
    echo "✓ Données à jour."
fi
exit $status
