# Ce qui a changé depuis la première version

La première version avait été écrite sans jamais être exécutée contre une base
PostGIS : ses « validations » se limitaient à vérifier que le code se chargeait.
Cette version a été testée contre PostgreSQL 16 + PostGIS 3.4, avec un vrai
Redis, Caddy et un navigateur.

## Défauts bloquants corrigés

- **Aucune carte ne pouvait s'afficher.** Les requêtes utilisaient la syntaxe
  `:parametre::type`, que SQLAlchemy ne reconnaît pas comme un paramètre.
  PostgreSQL recevait le texte tel quel et renvoyait une erreur de syntaxe.
- **Huit libellés de spécialité sur dix étaient faux.** Les codes RPPS ne
  correspondaient pas aux libellés affichés : `SM31`, présenté comme
  « gynécologie médicale », est la neurochirurgie ; `SM30` (« ophtalmologie »)
  est la néphrologie, etc. Les codes ont été repris de la nomenclature de l'ANS
  (TRE_R38) et regroupés par discipline (la médecine générale porte trois codes).
- **L'adresse du géocodeur était périmée.** `api-adresse.data.gouv.fr` a été
  transféré à l'IGN, l'ancien domaine n'étant maintenu que jusqu'en janvier
  2026 ; l'import utilise le service de la Géoplateforme.
- **Caddy ne démarrait pas.** Le Caddyfile utilisait `rate_limit`, absent de
  l'image officielle.
- **Le portail en production ne joignait pas l'API** (appels relatifs `/api/…`
  qui restaient sur le serveur Next.js). Caddy route désormais `/api/*` vers
  l'API sur le même domaine, ce qui supprime aussi toute configuration CORS.
- **L'image du portail ne se construisait pas** : `npm ci` sans fichier de
  verrouillage, et copie d'un dossier `public/` inexistant.
- **Le réglage PostgreSQL n'était pas lu** : le fichier était monté à un
  emplacement que l'image ignore.
- **Les fichiers à importer n'étaient pas visibles du conteneur** : le guide les
  faisait déposer dans un dossier qui n'était pas monté.
- **Next.js 15.0.3** comportait des failles de sécurité connues ; passage à
  Next.js 16 (`npm audit` ne signale plus aucune alerte).

## Résultats faux ou trompeurs corrigés

- **La carte « aujourd'hui » sous-comptait les praticiens.** Le modèle de
  retraite s'appliquait même sans projection : un quart des gynécologues en
  exercice étaient comptés comme déjà partis. La projection est maintenant
  conditionnelle (exercer dans N ans sachant qu'on exerce aujourd'hui).
- **Un praticien n'avait qu'un lieu d'exercice** : les suivants écrasaient le
  premier. Une ligne par praticien et par adresse désormais.
- **Le type de voie manquait dans les adresses** (« 12 REPUBLIQUE »), ce qui
  dégradait le géocodage.
- **Les praticiens partis restaient en base** indéfiniment après un nouvel import.
- **En mode APL, une commune sans donnée passait pour un désert** (valeur 0), et
  des seuils APL avaient été inventés pour des spécialités que la DREES ne
  couvre pas. L'import APL ne reconnaissait pas les intitulés réels des colonnes.
- **Les isochrones pouvaient être attribuées à la mauvaise durée** : le code
  supposait un ordre des contours que Valhalla ne garantit pas.
- **Le total « praticiens »** additionnait les praticiens de chaque rayon, donc
  les comptait plusieurs fois. Il donne maintenant ceux du territoire.
- **Le tirage aléatoire de la projection changeait à chaque démarrage** ;
  remplacé par un calcul exact.
- **La rotation de clé** annonçait une expiration de l'ancienne clé sous 24 h
  sans jamais la programmer.
- **Les départements corses** (2A, 2B) étaient refusés par le filtre.
- Documentation : il y a 18 ARS, pas 17 ; l'instance Scaleway recommandée
  coûte environ 80 € par mois, pas 50 (le modèle cité, PRO2-S, en coûte 160
  et n'a pas les caractéristiques annoncées) ; le tarif « National » différait
  entre le README et la page Tarifs.
- La page Tarifs promettait des fonctions qui n'existent pas (simulateur
  d'implantation, tableaux de bord par EPCI, engagement de disponibilité,
  données quotidiennes). Elle ne liste plus que ce que le produit fait.

## Performances

- La requête d'origine, une fois sa syntaxe corrigée, parcourait toute la table
  des praticiens pour chaque commune : 11,8 s pour 100 communes sur le jeu
  d'essai, soit plus de trois minutes pour une région. La même carte régionale
  se calcule maintenant en 0,07 s (index spatial par spécialité, distance
  calculée sur des coordonnées numériques, précision vérifiée à 0,1 % près).
- Le seuil et, sauf âges individuels connus, l'horizon ne relancent plus aucun calcul.
- La carte dessine sur un canvas : 35 000 communes restent fluides. Les
  curseurs n'émettent plus une requête par pixel.
- Les exports ne bloquent plus le serveur, et l'image de l'API n'embarque plus
  GDAL, geopandas ni pandas.

## Choix revus

- **Empreinte des clés : SHA-256 au lieu de bcrypt.** bcrypt ralentit l'attaque
  de mots de passe faibles ; il n'apporte rien à un secret de 256 bits tiré au
  hasard. Il coûtait 280 ms par vérification, bloquait le serveur, et imposait
  un cache qui retardait les révocations d'une minute. Elles sont immédiates.
- **Clé du portail dans un cookie httpOnly** au lieu du `localStorage`.
- **Valhalla ne tourne plus en permanence** : il ne sert qu'au précalcul.
  L'image `gis-ops/docker-valhalla`, archivée, est remplacée par l'image
  officielle.
- **Les plans sont appliqués par l'API** (spécialités, modes, projection,
  exports), et plus seulement décrits sur la page Tarifs.
- **Licences de démonstration** créées seulement avec `--demo`, plus par défaut
  en production.
- Les exports couvrent les trois modes et ajoutent le CSV.

## Retiré

- L'ancienne interface statique (`static/index.html`), doublon du portail.
- La route `/api/transit/isochrone`, qui ne faisait que répondre « non
  implémenté ». Les transports en commun restent une piste (voir README).
- Le compteur de requêtes par licence, jamais alimenté.
