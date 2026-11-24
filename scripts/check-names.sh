#!/usr/bin/env bash
# Conventions de nommage du dépôt. Source unique, utilisée par les hooks git
# locaux (.githooks/) et par l'intégration continue (.github/workflows/).
#
#   scripts/check-names.sh commit "FEAT: export PDF"
#   scripts/check-names.sh branch feat/export-pdf
#
# Pour autoriser d'autres types (DOCS, TEST…), compléter les deux lignes ci-dessous.
set -euo pipefail

COMMIT_RE='^(FEAT|FIX): [^[:space:]].*$'
BRANCH_RE='^(feat|fix)/[a-z0-9][a-z0-9._-]*$'

kind="${1:-}"
value="${2:-}"

case "$kind" in
commit)
    subject="${value%%$'\n'*}"
    # Messages générés par git lui-même : fusions et annulations.
    if [[ "$subject" =~ ^(Merge|Revert)[[:space:]] ]]; then exit 0; fi
    if [[ ! "$subject" =~ $COMMIT_RE ]]; then
        echo "✗ Message de commit refusé : « $subject »" >&2
        echo "  Attendu : « FEAT: description » ou « FIX: description »." >&2
        exit 1
    fi
    ;;
branch)
    if [[ "$value" == "main" ]]; then exit 0; fi
    if [[ ! "$value" =~ $BRANCH_RE ]]; then
        echo "✗ Nom de branche refusé : « $value »" >&2
        echo "  Attendu : feat/description ou fix/description (minuscules, chiffres, tirets)." >&2
        echo "  Git interdit « : » et les espaces dans un nom de branche, d'où le « / »." >&2
        exit 1
    fi
    ;;
*)
    echo "Usage : $0 commit <message> | branch <nom>" >&2
    exit 2
    ;;
esac
