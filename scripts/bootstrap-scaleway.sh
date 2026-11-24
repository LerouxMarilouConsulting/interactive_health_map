#!/usr/bin/env bash
# Prépare une instance Ubuntu 24.04 neuve : mises à jour, Docker, pare-feu,
# fail2ban, swap. À lancer une fois, en root. Peut être relancé sans risque.
#
#   sudo bash scripts/bootstrap-scaleway.sh [utilisateur]
#
# L'utilisateur indiqué (défaut : deploy) est ajouté au groupe docker.
set -euo pipefail

DEPLOY_USER="${1:-deploy}"
export DEBIAN_FRONTEND=noninteractive

echo "== Mises à jour système"
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q ca-certificates curl git rsync tmux ufw fail2ban unattended-upgrades

echo "== Docker"
if ! command -v docker >/dev/null; then
    curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker
if id "$DEPLOY_USER" >/dev/null 2>&1; then
    usermod -aG docker "$DEPLOY_USER"
fi

echo "== Pare-feu : SSH, HTTP et HTTPS uniquement"
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

echo "== fail2ban (blocage des tentatives SSH répétées)"
systemctl enable --now fail2ban

echo "== Swap de 4 Go (amortit les pics mémoire des imports)"
if ! swapon --show | grep -q /swapfile; then
    fallocate -l 4G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
    swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo
echo "Terminé. Reconnectez-vous pour que l'appartenance au groupe docker prenne effet,"
echo "puis poursuivez avec DEPLOYMENT.md."
