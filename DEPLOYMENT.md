# Déploiement sur Scaleway

D'une instance neuve à un service en ligne en HTTPS. Comptez une à deux heures
de manipulations, plus les temps d'import (voir chaque étape).

```
Internet ──▶ Caddy :443 ──┬─ /api/*  ──▶ API (FastAPI) ──▶ PostGIS, Redis
  (certificat automatique) └─ le reste ─▶ portail (Next.js)

Valhalla : démarré seulement le temps de précalculer les isochrones.
```

Tout tourne sur une machine, avec Docker Compose. Un seul nom de domaine.

Ce guide a été vérifié autant que possible sans serveur réel : les fichiers
Compose et le Caddyfile sont validés par leurs outils, et la pile complète
(Caddy, API, portail, PostGIS, Redis) a été lancée et testée en local. La
construction des images Docker et les étapes propres à Scaleway n'ont pas pu
être exécutées : à la première mise en service, lisez les sorties de commande.

## Avant de commencer

- Un compte Scaleway et un moyen de paiement.
- Un nom de domaine dont vous gérez le DNS, par exemple `carte.exemple.fr`.
- Une clé SSH sur votre poste. Pour en créer une :
  `ssh-keygen -t ed25519`, puis `cat ~/.ssh/id_ed25519.pub` pour l'afficher.

## 1. Créer l'instance

Dans la console Scaleway (les intitulés peuvent varier légèrement) :

1. Ajoutez votre clé SSH publique à votre compte (menu du profil, clés SSH).
2. Instances → Créer une instance :
   - zone : Paris (`fr-par-1` ou `fr-par-2`) ;
   - image : **Ubuntu 24.04** ;
   - type : **PRO2-XS** — 4 vCPU, 16 Go de mémoire ;
   - stockage : **60 Go** en stockage bloc (40 Go suffisent sans isochrones).
3. Notez l'adresse IP publique.

Sur la taille : l'API, la base et le portail tiennent sur 8 Go (PRO2-XXS).
Les 16 Go servent surtout à construire le graphe routier de Valhalla pour la
France entière. Si vous ne faites pas d'isochrones, ou sur une seule région,
la plus petite instance suffit.

## 2. Pointer le DNS

Chez votre registraire, créez un enregistrement **A** : `carte.exemple.fr` →
adresse IP de l'instance. Faites-le maintenant : le certificat HTTPS ne pourra
être obtenu qu'une fois ce nom résolu.

```bash
dig +short carte.exemple.fr      # doit afficher l'IP de l'instance
```

Avec Cloudflare, laissez l'enregistrement en « DNS uniquement » (nuage gris) :
derrière le proxy, la validation du certificat par Caddy échoue.

## 3. Sécuriser l'accès SSH

```bash
ssh root@IP_DE_L_INSTANCE

adduser --disabled-password --gecos "" deploy
usermod -aG sudo deploy
echo "deploy ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
install -m 600 -o deploy -g deploy /root/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys
```

Depuis un **second terminal**, vérifiez que `ssh deploy@IP_DE_L_INSTANCE`
fonctionne et que `sudo whoami` répond `root`. Seulement ensuite, dans la
session root, interdisez la connexion directe de root et les mots de passe :

```bash
cat > /etc/ssh/sshd_config.d/10-durcissement.conf <<'EOF'
PermitRootLogin no
PasswordAuthentication no
EOF
systemctl restart ssh
```

Toute la suite se fait avec l'utilisateur `deploy`.

## 4. Installer le projet

```bash
ssh deploy@IP_DE_L_INSTANCE
sudo install -d -o deploy -g deploy /opt/desert-medical
git clone git@github.com:LerouxMarilouConsulting/interactive_health_map.git /opt/desert-medical
cd /opt/desert-medical
sudo bash scripts/bootstrap-scaleway.sh deploy
exit        # puis reconnectez-vous : le groupe docker prend alors effet
```

Pour un dépôt privé, créez sur le serveur une clé de déploiement
(`ssh-keygen -t ed25519`) et ajoutez sa partie publique au dépôt, en lecture
seule. Sans dépôt git, copiez le dossier avec `scp -r`.

Le script installe Docker, ouvre uniquement les ports SSH, 80 et 443, active
fail2ban et crée 4 Go de swap.

## 5. Configurer

```bash
cd /opt/desert-medical
cp .env.production.example .env
chmod 600 .env
openssl rand -hex 32          # mot de passe de la base, à coller ci-dessous
nano .env
```

À renseigner : `DOMAIN` (sans `https://`), `ACME_EMAIL`, `DB_PASSWORD`.
Conservez le mot de passe dans votre gestionnaire de secrets.

Le fichier contient aussi `COMPOSE_FILE=docker-compose.production.yml` : dans
ce dossier, `docker compose` désigne donc toujours la configuration de production.

## 6. Démarrer

```bash
scripts/deploy.sh                  # plusieurs minutes la première fois
docker compose ps                  # api, web, db, cache, caddy : « running »
docker compose logs caddy | grep -i -E "certificate obtained|error"
```

`scripts/deploy.sh` construit les images, démarre les services et vérifie que
le site répond. La vérification finale échoue tant que le certificat HTTPS
n'est pas obtenu : c'est attendu si le DNS vient d'être créé.

Puis, depuis votre poste :

```bash
curl https://carte.exemple.fr/api/health        # {"status":"ok"}
```

Si le certificat n'arrive pas : le DNS ne pointe pas encore vers l'instance,
ou le port 80 est fermé. Corrigez puis `docker compose restart caddy`.

## 7. Créer le schéma et la clé administrateur

```bash
docker compose exec api python -m etl.init_db
```

La commande affiche **une seule fois** la clé administrateur. Copiez-la dans
votre gestionnaire de secrets. En cas de perte :

```bash
docker compose exec db psql -U desertmed -c "DELETE FROM audit_log; DELETE FROM licenses;"
docker compose exec api python -m etl.init_db
```

## 8. Importer les données

Les imports longs survivent à une coupure SSH s'ils sont lancés dans `tmux`
(`tmux` pour ouvrir, `Ctrl-b d` pour détacher, `tmux attach` pour revenir).

**Communes** — quelques minutes :

```bash
docker compose exec api python -m etl.ingest_communes
```

**Praticiens** — le script télécharge lui-même la dernière publication de
l'Annuaire Santé sur data.gouv.fr (environ 800 Mo) :

```bash
docker compose exec api python -m etl.ingest_rpps --download
```

Pour importer un fichier précis, déposez-le dans `data/` et indiquez son
chemin : `python -m etl.ingest_rpps /data/rpps.txt`.

La durée dépend du géocodage ; prévoyez plusieurs dizaines de minutes. Lisez
le bilan final : il indique combien de praticiens ont été géocodés à
l'adresse, placés au centre de leur commune ou écartés, et liste les
savoir-faire non suivis. Des effectifs sans rapport avec vos attentes
signalent un fichier ou une table de correspondance à revoir.

**APL** (facultatif) — depuis le jeu de données de la
[DREES](https://data.drees.solidarites-sante.gouv.fr/explore/dataset/530_l-accessibilite-potentielle-localisee-apl/) :

```bash
scp APL_medecins_generalistes.xlsx deploy@IP_DE_L_INSTANCE:/opt/desert-medical/data/apl.xlsx
docker compose exec api python -m etl.ingest_apl /data/apl.xlsx --year 2023
```

Vérifiez la ligne « Lu : … » : elle nomme l'onglet et les colonnes retenus.

### Mise à jour automatique

Une fois le serveur branché à GitHub (étape 12), deux tâches planifiées
tournent sans intervention :

| Tâche | Quand | Ce qu'elle fait |
|---|---|---|
| Mise à jour des données | le 3 de chaque mois, la nuit | réimporte les communes puis les praticiens (`scripts/refresh-data.sh`) |
| Sources de données | chaque lundi | vérifie que le fichier RPPS, l'API Géo et le géocodeur ont toujours le format attendu |

Le site reste en service pendant l'import. Si une tâche échoue, GitHub envoie
un courriel au propriétaire du dépôt, et les données en place sont
conservées : en particulier, un fichier RPPS anormalement petit n'écrase rien.
Les deux tâches se lancent aussi à la main depuis l'onglet Actions.

Le tableau de bord affiche la date des données sur les praticiens ;
`GET /api/sources` donne celle de chaque source.

Chaque import mensuel fait aussi deux choses, pour pouvoir suivre l'évolution
des territoires :

- il enregistre une **photo des indicateurs** dans la base (table
  `indicator_history`) : par commune et par spécialité, les praticiens
  installés et ceux à moins de 5, 10 et 20 km. `GET /api/history` en tire
  l'évolution mois par mois. Compter de l'ordre de 40 Mo par mois, d'après un
  essai sur un jeu de taille nationale. Si des isochrones sont précalculées,
  la photo compte aussi les praticiens atteignables pour chacune (table
  `isochrone_history`) : une isochrone calculée plus tard n'a d'historique
  qu'à partir de son premier mois ;
- il **archive le fichier source**, compressé, dans le bucket des sauvegardes
  (étape 11), sous `rpps/`. Sans cette configuration, le fichier n'est pas
  conservé et l'import se poursuit normalement.

L'APL suit un autre rythme : chaque millésime importé par `etl.ingest_apl`
est conservé à côté des précédents, la carte utilisant le plus récent. Une
base créée par une version antérieure est mise à niveau au démarrage.

L'historique commence au premier import : il ne se reconstitue pas après coup
depuis la base. Pour rattraper un mois, réimportez son fichier archivé puis
lancez `python -m etl.snapshot --month AAAA-MM`.

L'APL et les isochrones ne sont pas automatisés : la mise en page des
classeurs DREES change d'un millésime à l'autre, et le réseau routier évolue
lentement. Un import manuel par an suffit.

## 9. Isochrones (facultatif)

Valhalla télécharge un extrait OpenStreetMap et construit son graphe routier
au premier démarrage. Pour la France entière, comptez plusieurs heures et une
dizaine de Go de mémoire : ce sont des ordres de grandeur, non mesurés ici.
Pour un pilote, limitez-vous à une région en renseignant `VALHALLA_PBF_URL`
dans `.env` (liste des extraits : https://download.geofabrik.de/europe/france.html).

```bash
docker compose --profile isochrones up -d valhalla
docker compose --profile isochrones logs -f valhalla     # Ctrl-C pour quitter

# Valhalla répond-il ?
docker compose exec api python -c \
  "import urllib.request; print(urllib.request.urlopen('http://valhalla:8002/status').read()[:120])"

# Précalcul : par région, ou sans --region pour tout le territoire chargé
docker compose exec api python -m etl.precompute_isochrones --region 76 --minutes 10 20 30

# Terminé : Valhalla n'a plus besoin de tourner
docker compose --profile isochrones stop valhalla
```

Le précalcul est reprenable : interrompu, il repart où il s'était arrêté.

## 10. Vérifier

```bash
CLE="dm_…"       # la clé administrateur
BASE="https://carte.exemple.fr"

curl -s -H "X-API-Key: $CLE" "$BASE/api/me"
curl -s -H "X-API-Key: $CLE" "$BASE/api/deserts?specialty=generaliste&region=76&radius_km=10" | head -c 400
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/api/me"          # 401 sans clé
```

Dans le navigateur : `https://carte.exemple.fr/login`, collez la clé. Vous
arrivez sur la page d'administration ; créez une licence régionale et
vérifiez, en vous connectant avec elle, qu'elle ne voit que sa région.

## 11. Sauvegardes

À sauvegarder en priorité : les tables `licenses` et `audit_log`, qu'aucun
import ne peut reconstituer. Le script sauvegarde toute la base.

1. Console Scaleway → Object Storage → créez un bucket privé (par exemple
   `desertmed-sauvegardes-VOTRE_NOM`, région `fr-par`). Ajoutez-lui une règle
   de cycle de vie supprimant après 30 jours les objets du **préfixe
   `postgres/`** uniquement : le même bucket reçoit aussi, sous `rpps/`, les
   fichiers sources archivés chaque mois, qui doivent être conservés.
2. IAM → créez une application, donnez-lui une politique limitée à Object
   Storage, puis générez sa clé d'API (identifiant et secret).
3. Sur le serveur :

```bash
sudo tee /etc/desertmed-backup.env >/dev/null <<'EOF'
PROJECT_DIR=/opt/desert-medical
SCW_ACCESS_KEY=…
SCW_SECRET_KEY=…
SCW_BUCKET=desertmed-sauvegardes-VOTRE_NOM
SCW_REGION=fr-par
EOF
sudo chmod 600 /etc/desertmed-backup.env

sudo /opt/desert-medical/scripts/backup.sh        # premier essai, à la main

echo "15 3 * * * root /opt/desert-medical/scripts/backup.sh >> /var/log/desertmed-backup.log 2>&1" \
  | sudo tee /etc/cron.d/desertmed-backup
```

Vérifiez dans la console que le fichier est arrivé. **Testez une restauration**
avant d'en avoir besoin :

```bash
docker compose exec -T db pg_restore -U desertmed -d desertmed --clean --if-exists \
  < /var/backups/desertmed/desertmed-AAAAMMJJ-HHMM.dump
```

## 12. Versions et mises à jour automatiques

Chaque commit sur `main` déclenche `.github/workflows/release.yml` :

1. les tests, dont un essai à blanc de la pile de production ;
2. une nouvelle version si les commits depuis la précédente le justifient —
   `FEAT` : version mineure ; `FIX`, `PERF` : version corrective ; les autres
   types ne publient rien ;
3. la mise en service sur le serveur, sans coupure.

**Brancher le serveur** (une fois). Sur votre poste, créez une clé réservée au
déploiement et autorisez-la sur le serveur :

```bash
ssh-keygen -t ed25519 -N "" -C "deploiement-github" -f deploy_key
ssh deploy@IP_DE_L_INSTANCE "cat >> ~/.ssh/authorized_keys" < deploy_key.pub
ssh-keyscan -t ed25519 IP_DE_L_INSTANCE          # empreinte du serveur, pour DEPLOY_KNOWN_HOSTS
```

Puis, dans le dépôt GitHub, Settings → Secrets and variables → Actions :

| Type | Nom | Valeur |
|---|---|---|
| Secret | `DEPLOY_SSH_KEY` | contenu du fichier `deploy_key` (clé privée) |
| Variable | `DEPLOY_HOST` | adresse IP ou nom du serveur |
| Variable | `DEPLOY_KNOWN_HOSTS` | la ligne affichée par `ssh-keyscan` |
| Variable | `DEPLOY_USER` | facultatif, `deploy` par défaut |
| Variable | `DEPLOY_PATH` | facultatif, `/opt/desert-medical` par défaut |

Supprimez ensuite `deploy_key` de votre poste. Tant que `DEPLOY_HOST` est
vide, les versions sont créées mais rien n'est déployé.

À chaque version, GitHub envoie le code sur le serveur (sans toucher à `.env`
ni à `data/`) puis lance `scripts/deploy.sh`. Le serveur n'a donc pas besoin
d'accéder au dépôt après la première installation ; le clone git initial n'y
est plus mis à jour, c'est le fichier `.deployed-version` qui indique la
version en service.

**Sans coupure, comment.** Pour l'API puis pour le portail, un nouveau
conteneur démarre à côté de l'ancien. L'ancien n'est arrêté qu'une fois le
nouveau en bonne santé, après avoir terminé ses requêtes en cours. Si la
nouvelle version ne démarre pas, elle est retirée et l'ancienne reste en
service : le déploiement échoue, le site non.

Ce qui n'est pas couvert :

- Un redémarrage de la base, du cache ou de Caddy (changement de leur image ou
  de leurs réglages dans `docker-compose.production.yml`) interrompt le
  service quelques secondes. `scripts/deploy.sh` ne les redémarre pas : faites-le
  à la main, à une heure creuse (`docker compose up -d db cache caddy`).
- Le schéma : les tables et index nouveaux sont créés automatiquement, mais
  modifier ou supprimer une colonne demande une migration écrite à la main.
  Pendant la bascule, l'ancienne et la nouvelle version tournent ensemble sur
  la même base : un tel changement doit rester compatible avec les deux.

**Revenir en arrière** : onglet Actions → « Version et déploiement » → Run
workflow, en indiquant le tag à remettre en service (par exemple `v1.2.0`).
Le même écran permet de forcer une version `patch`, `minor` ou `major`.

**Mettre à jour à la main**, sans passer par GitHub : placez le code voulu
dans `/opt/desert-medical` puis lancez `scripts/deploy.sh`.

Les données : relancez l'import concerné (étape 8). Le RPPS est republié
régulièrement ; un import mensuel est un bon rythme. Chaque import vide le
cache des cartes.

## 13. Surveiller

- Disponibilité : un service de sonde externe (UptimeRobot, Better Stack…)
  sur `https://carte.exemple.fr/api/health`.
- Journaux : `docker compose logs -f --tail 100 api`. Les requêtes SQL de plus
  de cinq secondes apparaissent dans `docker compose logs db`.
- Disque et mémoire : `df -h /` et `free -h`.

## Dépannage

| Symptôme | Piste |
|---|---|
| Le site ne répond pas | `docker compose ps`, puis `docker compose logs caddy` |
| Erreur de certificat | DNS pas encore propagé, proxy Cloudflare actif, ou port 80 fermé |
| 502 sur `/api/…` | `docker compose logs api` : souvent la base encore en démarrage, ou `DB_PASSWORD` modifié après la création du volume |
| « Clé API invalide » | Espace ou retour à la ligne copié avec la clé |
| 504 sur une carte | Calcul de plus de 60 s : réduire le rayon ou filtrer sur une région |
| 404 en mode isochrone ou APL | Données non importées pour ce périmètre (étapes 8 et 9) |
| Valhalla s'arrête pendant la construction | Mémoire insuffisante : extrait plus petit, ou instance plus grande le temps du calcul |
| Disque plein | `docker system prune -af` supprime les images inutilisées (jamais `--volumes` : les données y sont) |

## Coûts

D'après la grille tarifaire publique de Scaleway consultée en novembre 2026 :
PRO2-XS, 0,11 € de l'heure, soit environ **80 € par mois** ; PRO2-XXS
(2 vCPU, 8 Go), environ 40 €. S'y ajoutent le stockage bloc, l'adresse IP
publique et quelques centimes de stockage objet pour les sauvegardes :
vérifiez les prix en vigueur sur https://www.scaleway.com/fr/tarifs/.

## Pour aller plus loin

- Base de données managée (sauvegardes et haute disponibilité prises en
  charge) : remplacer le service `db` et adapter `DATABASE_URL`.
- Deux instances d'API derrière un répartiteur de charge, pour mettre à jour
  sans coupure.
- Limitation de débit par licence, à ajouter dans l'API.
