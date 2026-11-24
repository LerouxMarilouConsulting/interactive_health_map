#!/usr/bin/env bash
# Sauvegarde PostgreSQL vers Scaleway Object Storage (compatible S3).
#
# Sauvegarde les tables qu'on ne peut pas reconstruire (licences, journal
# d'audit) et, par défaut, toute la base. Les données importées (communes,
# praticiens, APL, isochrones) peuvent aussi être rejouées depuis leurs sources.
#
# Configuration dans /etc/desertmed-backup.env (chmod 600) :
#   PROJECT_DIR=/opt/desert-medical
#   SCW_ACCESS_KEY=...      SCW_SECRET_KEY=...
#   SCW_BUCKET=...          SCW_REGION=fr-par
#
# Restauration : voir DEPLOYMENT.md.
set -euo pipefail

source /etc/desertmed-backup.env
: "${PROJECT_DIR:?}" "${SCW_ACCESS_KEY:?}" "${SCW_SECRET_KEY:?}" "${SCW_BUCKET:?}"
SCW_REGION="${SCW_REGION:-fr-par}"

BACKUP_DIR=/var/backups/desertmed
FILE="desertmed-$(date -u +%Y%m%d-%H%M).dump"
mkdir -p "$BACKUP_DIR"
cd "$PROJECT_DIR"

# Format « custom » de pg_dump : compressé, restaurable table par table.
docker compose exec -T db pg_dump -U desertmed -Fc desertmed > "$BACKUP_DIR/$FILE"
# Un dump tronqué (base arrêtée, disque plein) ne doit pas passer pour une sauvegarde.
if [ "$(stat -c %s "$BACKUP_DIR/$FILE")" -lt 10000 ]; then
    echo "Sauvegarde anormalement petite : abandon." >&2
    exit 1
fi

# Envoi avec l'image officielle de l'AWS CLI : rien à installer sur le serveur.
# Les deux variables *_CHECKSUM_* désactivent des contrôles d'intégrité récents
# de l'AWS CLI que les stockages compatibles S3 ne prennent pas tous en charge.
docker run --rm \
    -e AWS_ACCESS_KEY_ID="$SCW_ACCESS_KEY" \
    -e AWS_SECRET_ACCESS_KEY="$SCW_SECRET_KEY" \
    -e AWS_REQUEST_CHECKSUM_CALCULATION=when_required \
    -e AWS_RESPONSE_CHECKSUM_VALIDATION=when_required \
    -v "$BACKUP_DIR:/backup:ro" \
    amazon/aws-cli s3 cp "/backup/$FILE" "s3://$SCW_BUCKET/postgres/$FILE" \
    --endpoint-url "https://s3.$SCW_REGION.scw.cloud" --region "$SCW_REGION" --only-show-errors

# Sur le serveur, on ne garde que 7 jours ; la rétention longue se règle sur le bucket.
find "$BACKUP_DIR" -name 'desertmed-*.dump' -mtime +7 -delete
echo "Sauvegarde envoyée : s3://$SCW_BUCKET/postgres/$FILE ($(du -h "$BACKUP_DIR/$FILE" | cut -f1))"
