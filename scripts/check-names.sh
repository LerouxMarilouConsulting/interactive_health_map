#!/usr/bin/env bash
# Conventions de nommage du dépôt. Source unique, utilisée par les hooks git
# locaux (.githooks/) et par l'intégration continue (.github/workflows/).
#
#   scripts/check-names.sh commit "FEAT: export PDF"
#   scripts/check-names.sh branch feat/export-pdf
#
# Types admis :
#   FEAT      nouvelle fonctionnalité
#   FIX       correction d'un défaut
#   DOCS      documentation seule
#   TEST      ajout ou correction de tests, sans changement du code testé
#   REFACTOR  réorganisation du code sans changement de comportement
#   PERF      amélioration des performances
#   CHORE     maintenance : dépendances, CI, configuration, outillage
# Pour en ajouter un, compléter TYPES : les messages d'erreur suivent.
set -euo pipefail

TYPES="FEAT FIX DOCS TEST REFACTOR PERF CHORE"

upper="${TYPES// /|}"
lower="$(printf '%s' "$upper" | tr '[:upper:]' '[:lower:]')"
COMMIT_RE="^(${upper}): [^[:space:]].*\$"
BRANCH_RE="^(${lower})/[a-z0-9][a-z0-9._-]*\$"

kind="${1:-}"
value="${2:-}"

case "$kind" in
commit)
    subject="${value%%$'\n'*}"
    # Messages générés par git lui-même : fusions et annulations.
    if [[ "$subject" =~ ^(Merge|Revert)[[:space:]] ]]; then exit 0; fi
    if [[ ! "$subject" =~ $COMMIT_RE ]]; then
        echo "✗ Message de commit refusé : « $subject »" >&2
        echo "  Attendu : « TYPE: description », TYPE parmi ${TYPES// /, }." >&2
        exit 1
    fi
    ;;
branch)
    if [[ "$value" == "main" ]]; then exit 0; fi
    if [[ ! "$value" =~ $BRANCH_RE ]]; then
        echo "✗ Nom de branche refusé : « $value »" >&2
        echo "  Attendu : type/description, type parmi ${lower//|/, } (minuscules, chiffres, tirets)." >&2
        echo "  Git interdit « : » et les espaces dans un nom de branche, d'où le « / »." >&2
        exit 1
    fi
    ;;
*)
    echo "Usage : $0 commit <message> | branch <nom>" >&2
    exit 2
    ;;
esac
