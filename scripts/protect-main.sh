#!/usr/bin/env bash
# Protège la branche main : fusion par pull request uniquement, une relecture
# approuvée, tests et conventions au vert.
#
# Sur un dépôt PRIVÉ, GitHub réserve la protection de branche aux offres
# payantes (GitHub Pro pour un compte personnel). Sur l'offre gratuite, l'API
# répond 403 : passer le dépôt en public ou changer d'offre, puis relancer.
#
#   gh auth login            # une fois, avec un compte administrateur du dépôt
#   scripts/protect-main.sh [propriétaire/dépôt]
set -euo pipefail

REPO="${1:-LerouxMarilouConsulting/interactive_health_map}"

gh api --method PUT "repos/$REPO/branches/main/protection" --input - <<'JSON'
{
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews": true,
    "require_code_owner_reviews": false
  },
  "required_status_checks": {
    "strict": true,
    "contexts": [
      "API (ruff + pytest)",
      "Portail (types + build)",
      "Déploiement à blanc (images + mise à jour sans coupure)",
      "Nommage (branche, titre, commits)"
    ]
  },
  "enforce_admins": false,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

echo "✓ Branche main protégée sur $REPO"
echo "  « enforce_admins » est désactivé : un administrateur peut encore fusionner sans"
echo "  relecture. C'est nécessaire tant que vous êtes seul sur le dépôt (GitHub interdit"
echo "  d'approuver sa propre PR). À activer dès qu'un second relecteur existe."
