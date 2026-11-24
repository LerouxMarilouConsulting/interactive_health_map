#!/usr/bin/env bash
# Calcule le prochain numéro de version à partir des commits depuis la dernière.
#
#   git log --format=%s v1.2.0..HEAD | scripts/next-version.sh v1.2.0
#
# Lit les titres de commit sur l'entrée standard et affiche le nouveau tag,
# ou rien s'il n'y a pas lieu de publier :
#   FEAT                    → version mineure     v1.2.0 → v1.3.0
#   FIX, PERF, Revert       → version corrective  v1.2.0 → v1.2.1
#   DOCS, TEST, REFACTOR, CHORE → pas de version
# Le niveau le plus élevé l'emporte. Second argument facultatif pour forcer :
# major, minor ou patch. Sans version précédente, la première est v1.0.0.
set -euo pipefail

latest="${1:-}"
bump="${2:-}"

if [[ -z "$bump" ]]; then
    while IFS= read -r subject; do
        case "$subject" in
        FEAT:*) bump=minor ;;
        FIX:* | PERF:* | "Revert "*) [[ "$bump" == minor ]] || bump=patch ;;
        esac
    done
fi

[[ -n "$bump" ]] || exit 0
if [[ -z "$latest" ]]; then
    echo "v1.0.0"
    exit 0
fi
if [[ ! "$latest" =~ ^v([0-9]+)\.([0-9]+)\.([0-9]+)$ ]]; then
    echo "Version précédente illisible : $latest" >&2
    exit 1
fi
major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}" patch="${BASH_REMATCH[3]}"
case "$bump" in
major) echo "v$((major + 1)).0.0" ;;
minor) echo "v${major}.$((minor + 1)).0" ;;
patch) echo "v${major}.${minor}.$((patch + 1))" ;;
*) echo "Niveau inconnu : $bump (major, minor ou patch)" >&2; exit 1 ;;
esac
