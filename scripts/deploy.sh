#!/usr/bin/env bash
# Met en service la version du code présente dans ce dossier, sans coupure.
#
#   scripts/deploy.sh
#
# À lancer sur le serveur, depuis n'importe où. Sert aussi bien à la première
# installation qu'aux mises à jour. Déroulé :
#   1. construction des nouvelles images (l'ancienne version continue de servir) ;
#   2. base et cache démarrés si besoin, tables et index nouveaux créés ;
#   3. pour l'API puis le portail : un nouveau conteneur démarre À CÔTÉ de
#      l'ancien ; l'ancien n'est arrêté qu'une fois le nouveau en bonne santé ;
#   4. vérification finale à travers Caddy.
# Si la nouvelle version ne démarre pas, elle est retirée et l'ancienne reste
# en service : le script échoue sans interrompre le site.
set -euo pipefail

cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "Fichier .env absent (voir .env.production.example)." >&2; exit 1; }
DOMAIN="$(grep -E '^DOMAIN=' .env | tail -n1 | cut -d= -f2-)"
[[ -n "$DOMAIN" ]] || { echo "DOMAIN n'est pas renseigné dans .env." >&2; exit 1; }

HEALTH_TIMEOUT=180   # secondes laissées à un conteneur pour devenir sain

step() { printf '\n== %s\n' "$*"; }

health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}sans-controle{{end}}' "$1" 2>/dev/null || echo absent; }

wait_healthy() {
    local id="$1" waited=0
    until [[ "$(health "$id")" == healthy ]]; do
        if [[ "$(health "$id")" == absent ]] || ((waited >= HEALTH_TIMEOUT)); then return 1; fi
        sleep 2
        waited=$((waited + 2))
    done
}

rollout() {
    local service="$1" id new="" old=()
    mapfile -t old < <(docker compose ps -q "$service")

    step "$service : démarrage de la nouvelle version"
    docker compose up -d --no-deps --no-recreate --scale "$service=$((${#old[@]} + 1))" "$service"
    for id in $(docker compose ps -q "$service"); do
        [[ " ${old[*]} " == *" $id "* ]] || new="$id"
    done
    [[ -n "$new" ]] || { echo "Nouveau conteneur $service introuvable." >&2; return 1; }

    if ! wait_healthy "$new"; then
        echo "✗ $service : la nouvelle version n'est pas saine. Derniers journaux :" >&2
        docker logs --tail 40 "$new" >&2 || true
        docker rm -f "$new" >/dev/null
        echo "  Nouvelle version retirée ; l'ancienne reste en service." >&2
        return 1
    fi

    if ((${#old[@]})); then
        # Caddy redemande les adresses toutes les 2 s : on lui laisse le temps de
        # voir le nouveau conteneur avant d'arrêter l'ancien.
        sleep 5
        step "$service : arrêt de l'ancienne version (les requêtes en cours se terminent)"
        docker stop "${old[@]}" >/dev/null
        docker rm "${old[@]}" >/dev/null
    fi
    echo "✓ $service à jour"
}

check() {
    local path="$1" url attempt
    if [[ "$DOMAIN" == http://* ]]; then
        url=(--url "$DOMAIN$path")
    else
        # On interroge Caddy sur cette machine, avec le vrai nom pour le certificat.
        url=(--resolve "$DOMAIN:443:127.0.0.1" --url "https://$DOMAIN$path")
    fi
    for attempt in $(seq 1 30); do
        if curl -fsS -o /dev/null -m 10 "${url[@]}"; then return 0; fi
        sleep 2
    done
    echo "✗ $path ne répond pas à travers Caddy." >&2
    return 1
}

mkdir -p data

step "Construction des images"
docker compose build api web

step "Base de données et cache"
docker compose up -d --wait db cache
docker compose run --rm --no-deps -T api python -m etl.init_db --schema-only

rollout api
rollout web

step "Caddy"
docker compose up -d --no-deps --no-recreate caddy
# Recharge la configuration sans couper les connexions. Elle est passée par
# l'entrée standard : le fichier vu par le conteneur peut dater du démarrage.
docker compose exec -T caddy caddy reload --config /dev/stdin --adapter caddyfile < Caddyfile \
    || echo "  (rechargement de Caddy impossible : la configuration précédente reste active)" >&2

step "Vérification"
check /api/health
check /
docker image prune -f >/dev/null
echo "✓ Déploiement terminé : $DOMAIN"
