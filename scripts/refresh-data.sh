#!/usr/bin/env bash
# Met à jour les données sur le serveur : communes, puis praticiens (dernière
# publication de l'ANS), photo mensuelle des indicateurs, et archivage du
# fichier source. Lancé chaque mois par GitHub Actions (donnees.yml), ou à la main :
#
#   scripts/refresh-data.sh
#
# Le site reste en service pendant l'import. Le script se termine en erreur si
# une étape échoue ou si le fichier reçu paraît anormal ; les données en place
# sont alors conservées.
#
# Archivage : si /etc/desertmed-backup.env existe (voir scripts/backup.sh), le
# fichier importé est envoyé, compressé, dans le même bucket, sous rpps/.
set -uo pipefail

cd "$(dirname "$0")/.."
status=0
WORK=data/tmp
FILE="$WORK/rpps.txt"

run() {
    echo
    echo "== $*"
    # TQDM_DISABLE : pas de barre de progression dans un journal.
    docker compose run --rm --no-deps -T -e TQDM_DISABLE=1 "${RUN_OPTIONS[@]}" api python -m "$@"
}

archive() {
    local config=/etc/desertmed-backup.env settings name
    # Le fichier de configuration appartient à root : lecture directe, sinon par sudo.
    settings="$(cat "$config" 2>/dev/null || sudo -n cat "$config" 2>/dev/null)" || {
        echo "Archivage non configuré ($config absent ou illisible) : fichier source non conservé."
        return 0
    }
    # shellcheck disable=SC1090
    source <(printf '%s\n' "$settings")
    : "${SCW_ACCESS_KEY:?}" "${SCW_SECRET_KEY:?}" "${SCW_BUCKET:?}"
    name="ps-libreacces-personne-activite-$(date -u +%Y-%m).txt.gz"
    gzip -f "$FILE" || return 1
    docker run --rm \
        -e AWS_ACCESS_KEY_ID="$SCW_ACCESS_KEY" \
        -e AWS_SECRET_ACCESS_KEY="$SCW_SECRET_KEY" \
        -e AWS_REQUEST_CHECKSUM_CALCULATION=when_required \
        -e AWS_RESPONSE_CHECKSUM_VALIDATION=when_required \
        -v "$PWD/$WORK:/work:ro" \
        amazon/aws-cli s3 cp "/work/rpps.txt.gz" "s3://$SCW_BUCKET/rpps/$name" \
        --endpoint-url "https://s3.${SCW_REGION:-fr-par}.scw.cloud" --region "${SCW_REGION:-fr-par}" \
        --only-show-errors || return 1
    echo "✓ Fichier source archivé : s3://$SCW_BUCKET/rpps/$name"
}

mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT

RUN_OPTIONS=()
run etl.ingest_communes || status=1

# Le fichier est téléchargé dans data/tmp pour pouvoir être archivé ensuite. Le
# conteneur tourne ici avec l'utilisateur courant, propriétaire de ce dossier.
RUN_OPTIONS=(--user "$(id -u):$(id -g)" -v "$PWD/$WORK:/work")
if run etl.ingest_rpps --download --keep /work/rpps.txt; then
    echo
    echo "== Archivage du fichier source"
    archive || { echo "✗ Archivage en échec." >&2; status=1; }
else
    status=1
fi

echo
if ((status)); then
    echo "✗ Mise à jour incomplète : voir les messages ci-dessus." >&2
else
    echo "✓ Données à jour."
fi
exit $status
