# Déserts médicaux

Carte de l'accès aux soins par commune, vendue par périmètre régional : une
licence ouvre une ou plusieurs régions, et rien d'autre.

- **API** FastAPI + PostgreSQL/PostGIS (`app/`)
- **Imports** des données publiques : communes, praticiens, APL, isochrones (`etl/`)
- **Portail** Next.js : carte, exports, administration des licences (`web/`)
- **Déploiement** Docker Compose derrière Caddy : voir [DEPLOYMENT.md](DEPLOYMENT.md)
- **Démonstration** : [docs/simulation-interface.html](docs/simulation-interface.html), une
  simulation du portail sur données fictives, à ouvrir directement dans un navigateur

Ce dépôt remplace une première version qui n'avait jamais été exécutée contre
une base réelle. Les écarts sont listés dans [CHANGELOG.md](CHANGELOG.md).

## Ce que calcule la carte

Pour chaque commune, une valeur d'offre de soins et un statut : la commune est
un **désert** si la valeur est strictement inférieure au seuil choisi.

| Mode | Valeur | Seuil par défaut | Données nécessaires |
|---|---|---|---|
| `radius` | praticiens à moins de N km à vol d'oiseau du centre de la commune | 2 | communes + RPPS |
| `isochrone` | praticiens atteignables en N minutes (voiture, vélo, marche) | 2 | + isochrones précalculées |
| `apl` | accessibilité potentielle localisée de la DREES (consultations par an et par habitant) | 2,5 | + fichier APL |

Avec un **horizon de projection** (1 à 15 ans), chaque praticien compte pour sa
probabilité d'exercer encore à cette date (`app/projection.py`).

À savoir avant d'interpréter une carte :

- Le point de départ est le centre de la commune, pas le domicile des habitants.
- Un praticien qui exerce à deux adresses compte une fois à chacune. Libéraux
  et salariés sont comptés ensemble ; le temps de travail n'est pas pris en compte.
- Les praticiens hors périmètre mais à portée sont comptés (on consulte de
  l'autre côté d'une limite régionale).
- L'APL n'existe, parmi les spécialités suivies, que pour la médecine générale.
- La projection repose sur des hypothèses : départ en retraite centré sur
  67 ans, et pyramides d'âge par spécialité qui sont des ordres de grandeur.
  Le RPPS public ne donne pas l'âge des praticiens. À recaler sur les données
  DREES avant de s'en servir pour décider.

## Démarrage en local

Prérequis : Docker, Python 3.13, Node 22.

```bash
cp .env.example .env
docker compose up -d                      # PostGIS + Redis
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python -m etl.init_db --demo              # schéma + clés (affichées une seule fois)
python -m etl.ingest_communes             # ≈ 35 000 communes
python -m etl.ingest_rpps --download      # dernière publication de l'ANS, ≈ 800 Mo

uvicorn app.main:app --reload             # API : http://localhost:8000/api/docs
cd web && npm ci && npm run dev           # portail : http://localhost:3000
```

Connectez-vous au portail avec une des clés affichées par `init_db`.

## Données

| Donnée | Source | Commande |
|---|---|---|
| Communes (contours, population) | [API Géo](https://geo.api.gouv.fr) | `python -m etl.ingest_communes` |
| Praticiens | [Annuaire Santé, extractions en libre accès](https://www.data.gouv.fr/datasets/annuaire-sante-extractions-des-donnees-en-libre-acces-des-professionnels-intervenant-dans-le-systeme-de-sante-rpps) | `python -m etl.ingest_rpps --download` |
| APL médecins généralistes | [DREES](https://data.drees.solidarites-sante.gouv.fr/explore/dataset/530_l-accessibilite-potentielle-localisee-apl/) | `python -m etl.ingest_apl <fichier.xlsx> --year 2023` |
| Isochrones | Valhalla (OpenStreetMap) ou OpenRouteService | `python -m etl.precompute_isochrones --region 76` |

Les communes d'abord, les praticiens ensuite ; l'APL et les isochrones sont
facultatifs. Chaque import peut être rejoué, et vide le cache des cartes.

En production, communes et praticiens sont réimportés chaque mois, et le
format des sources externes est contrôlé chaque semaine
(`python -m etl.check_sources`) : voir [DEPLOYMENT.md](DEPLOYMENT.md), étape 8.
La date des données est affichée dans le tableau de bord.

Chaque import du RPPS enregistre une photo mensuelle des indicateurs (script
`etl.snapshot`), car l'import remplace les praticiens : c'est cette photo qui
permet de suivre un territoire dans le temps. Les trois modes sont suivis :

| Mode | Ce qui est conservé | Rythme |
|---|---|---|
| Rayon | praticiens installés et à moins de 5, 10 et 20 km (`indicator_history`) | chaque mois |
| Temps de trajet | praticiens atteignables, pour chaque isochrone précalculée (`isochrone_history`) | chaque mois |
| APL | les scores de chaque millésime de la DREES (`access_scores`) | à chaque millésime importé |

L'historique commence au premier import et ne se reconstitue pas après coup.
Il est réservé aux plans payants.

- **RPPS** — seules les spécialités de `app/referentiel.py` sont chargées. Le
  bilan de fin d'import liste les savoir-faire de médecins non suivis, avec
  leurs effectifs : c'est le moyen de vérifier la table de correspondance des
  codes sur le vrai fichier. Les adresses sont géocodées par la Géoplateforme
  IGN ; à défaut, le praticien est placé au centre de sa commune. Un nouvel
  import retire les praticiens absents du fichier, sauf si celui-ci est
  anormalement petit.
- **APL** — la mise en page des classeurs DREES varie selon les millésimes. Le
  script cherche l'en-tête et les colonnes puis affiche ce qu'il a retenu ;
  `--sheet` et `--column` forcent le choix.
- **Isochrones** — traitement reprenable : relancé, il ne calcule que ce qui
  manque. Avec Valhalla, lancer d'abord le service
  (`docker compose --profile isochrones up -d`). L'API ne l'appelle jamais :
  Valhalla peut être arrêté une fois le précalcul terminé.

## API

Authentification par l'en-tête `X-API-Key`. Documentation interactive : `/api/docs`.

```bash
curl -H "X-API-Key: dm_…" \
  "http://localhost:8000/api/deserts?specialty=generaliste&region=76&radius_km=15&years_ahead=10"
```

| Route | Rôle |
|---|---|
| `GET /api/health` | État du service (publique) |
| `GET /api/me` | Périmètre, plan et fonctionnalités de la licence |
| `GET /api/sources` | Date du dernier import de chaque source de données |
| `GET /api/history` | Évolution sur le périmètre : communes en désert, habitants concernés, praticiens. `mode` = `radius` (`radius_km` = 5, 10 ou 20), `isochrone` (`transport`, `minutes`) ou `apl` ; un point par mois, ou par millésime pour l'APL. Plans payants |
| `GET /api/explore` | Les indicateurs en tableau, par `level` = `commune`, `departement` ou `region`, avec les praticiens installés et leur densité. Mêmes paramètres que `/api/deserts` |
| `POST` · `DELETE /api/session` | Ouverture et fermeture de session du portail |
| `GET /api/deserts` | La carte : `specialty`, `mode`, `radius_km`, `transport`, `minutes`, `years_ahead`, `threshold`, `region`, `departement` |
| `GET /api/practitioners` | Praticiens dans une emprise (2 000 au plus) |
| `GET /api/export/deserts.{csv,geojson,shp.zip}` | Mêmes paramètres que `/api/deserts` |
| `GET` · `POST /api/admin/licenses` | Liste et création |
| `PATCH` · `DELETE /api/admin/licenses/{préfixe}` | Modification, révocation |
| `POST /api/admin/licenses/{préfixe}/rotate` | Nouvelle clé ; l'ancienne expire sous 24 h |
| `GET /api/admin/audit` | Journal des actions d'administration |

## Licences et plans

Le périmètre d'une licence est appliqué **dans la requête SQL** de la carte,
des exports et de la liste des praticiens. Demander explicitement une région
hors périmètre renvoie une erreur 403.

| Plan | Régions | Spécialités | Modes | Projection | Exports |
|---|---|---|---|---|---|
| `free` Gratuit | 1 | médecine générale | rayon | — | — |
| `pro` Pro régional | 1 | toutes | rayon | oui | oui |
| `ars` ARS régionale | 1 | toutes | rayon, isochrone, APL | oui | oui |
| `multi` Multi-régions | plusieurs | toutes | tous | oui | oui |
| `national` National | toutes | toutes | tous | oui | oui |
| `admin` Administrateur | toutes | toutes | tous + administration | oui | oui |

L'historique (`/api/history`) est ouvert à tous les plans sauf le plan
gratuit, dans la limite des modes du plan : un plan Pro suit le rayon, les
plans ARS et au-delà suivent aussi le temps de trajet et l'APL. La page
**Explorer** du portail présente le tableau des indicateurs (tous les plans)
et la courbe d'évolution (plans payants).

Ce que chaque plan autorise est défini dans `app/referentiel.py` et contrôlé
par l'API. La page Tarifs du portail (`web/lib/referentiel.ts`) en est une
copie à tenir à jour à la main. Le nombre de régions n'est pas imposé par le
plan : il se choisit à la création de la licence.

## Sécurité

- **Clés** de la forme `dm_<8 hex>_<secret>`. Seule l'empreinte SHA-256 du
  secret est stockée ; la clé complète n'apparaît qu'à la création ou à la
  rotation. Une révocation prend effet à la requête suivante.
- **Portail** : la clé est placée dans un cookie `httpOnly`, `SameSite=Strict`,
  illisible par le JavaScript de la page. Les écritures authentifiées par
  cookie exigent en plus l'en-tête `X-Requested-With`.
- Le dernier administrateur actif ne peut être ni révoqué ni rétrogradé.
- Le RPPS contient des données nominatives de professionnels, publiques mais
  soumises au RGPD. Aucune donnée de patient n'est traitée.

Non couvert : quotas de requêtes par licence, limitation de débit, comptes
utilisateurs nominatifs (une licence = une clé partagée par son titulaire).

## Performances

Mesures sur un jeu **synthétique** de taille nationale (35 000 communes,
94 000 généralistes, 148 000 praticiens), PostgreSQL 16 sur 2 cœurs, sans cache :

| Carte | Calcul |
|---|---|
| Une région (1 600 communes), généralistes à 10 km | 0,07 s |
| Une région, généralistes à 30 km | 0,15 s |
| France entière, généralistes à 10 km | 2,9 s |
| France entière, généralistes à 20 km | 5,3 s |
| France entière, pédiatres à 30 km | 1,5 s |

Ces chiffres donnent un ordre de grandeur, pas une garantie : la répartition
réelle des praticiens diffère du jeu d'essai. Le temps croît avec le nombre de
couples commune × praticien, donc avec le rayon et la densité. Au-delà de
60 secondes, l'API coupe la requête et répond 504 en invitant à filtrer.

Le résultat brut est ensuite mis en cache (Redis, 24 heures, vidé à chaque
import). Changer le seuil ne relance jamais le calcul ; changer l'horizon non
plus tant qu'aucun âge individuel n'est connu, ce qui est le cas avec le RPPS
public. Une carte nationale en cache est servie en 0,1 s (5,6 Mo de JSON,
0,9 Mo compressés).

## Tests

```bash
docker compose exec db createdb -U desertmed desertmed_test    # une fois
pytest
ruff check app etl tests
cd web && npm run typecheck && npm run build
```

Les tests d'intégration tournent contre une vraie base PostGIS, dont le nom
doit finir par `_test` (ses tables sont recréées à chaque session). Le cache
est testé si un Redis local répond. Les services externes — API Géo,
géocodeur, Valhalla — sont simulés d'après leur format documenté.

## Contribuer

Une fois par clone, activer les hooks du dépôt :

```bash
git config core.hooksPath .githooks
```

| Règle | Forme attendue | Vérifiée par |
|---|---|---|
| Message de commit | `TYPE: description`, par exemple `FEAT: export PDF` | hook `commit-msg`, puis CI sur la PR |
| Nom de branche | `type/description`, par exemple `feat/export-pdf` | hook `pre-push`, puis CI sur la PR |
| Titre de pull request | comme un message de commit | CI sur la PR |

| Type | Usage |
|---|---|
| `FEAT` | nouvelle fonctionnalité |
| `FIX` | correction d'un défaut |
| `DOCS` | documentation seule |
| `TEST` | ajout ou correction de tests, sans changement du code testé |
| `REFACTOR` | réorganisation du code sans changement de comportement |
| `PERF` | amélioration des performances |
| `CHORE` | maintenance : dépendances, CI, configuration, outillage |

Git interdit `:` et les espaces dans un nom de branche : le type s'y écrit
donc en minuscules, suivi de `/`. Les règles sont définies à un seul endroit,
`scripts/check-names.sh`.

À chaque commit poussé, GitHub Actions lance le lint et les tests de l'API
(contre PostGIS et Redis) ainsi que la vérification des types et la
construction du portail (`.github/workflows/`).

Chaque commit sur `main` passe les tests, puis crée une version si les
commits le justifient (`FEAT` : mineure ; `FIX`, `PERF` : corrective) et la
met en service sans coupure : voir [DEPLOYMENT.md](DEPLOYMENT.md), étape 12.
Fusionnez les pull requests en « squash » : le commit sur `main` porte alors
le titre de la PR.

La branche `main` se protège avec `scripts/protect-main.sh` : fusion par
pull request, une relecture approuvée, tests au vert. Sur un dépôt privé,
GitHub réserve cette protection aux offres payantes.

## Organisation du code

```
app/
  referentiel.py   régions, spécialités (codes RPPS), plans
  scoring.py       les trois modes de calcul et l'assemblage de la carte
  projection.py    modèle de départ en retraite
  auth.py          clé API, session, contrôle du périmètre
  security.py      format et empreinte des clés
  cache.py         cache Redis facultatif
  isochrones.py    clients Valhalla et OpenRouteService
  models.py        tables            database.py   connexion, schéma, index
  routers/         meta (session, licence) · deserts (carte, exports) · admin
etl/               init_db · ingest_communes · ingest_rpps · ingest_apl · precompute_isochrones
                   snapshot (photo mensuelle) · check_sources (contrôle des sources)
tests/             unitaires, API, imports, cache
web/               portail Next.js (app/, components/, lib/)
scripts/           déploiement, préparation du serveur, sauvegarde, conventions et versions
```

Le schéma est créé par `etl.init_db` (`CREATE … IF NOT EXISTS`). Il n'y a pas
d'outil de migration : une modification de colonne sur une base en service
devra être écrite à la main, ou confiée à Alembic.

## Pistes

- Paiement et ouverture de licence en ligne (Stripe).
- Quotas et suivi de consommation par licence.
- Transports en commun : isochrones à partir des GTFS de transport.data.gouv.fr
  (OpenTripPlanner).
- Aide à l'implantation : où ouvrir une maison de santé pour couvrir le plus
  d'habitants.
- Distinguer libéraux et salariés ; pondérer par le temps d'activité.
