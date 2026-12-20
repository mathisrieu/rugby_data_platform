# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Projet ELT de données rugby (scraping RugbyPass / AllRugby → Bronze → Silver → Gold), orchestré par Airflow, transformé avec dbt + DuckDB. Le code, les commentaires et les logs sont en français.

## Commandes

Trois environnements Python **séparés**, car leurs dépendances sont incompatibles :

```bash
# ETL + tests (.venv)
pip install -r requirements-dev.txt          # inclut requirements.txt
pip install -r requirements-lint.txt         # ruff, épinglé à part (contraintes Airflow)

# dbt (venv séparé ; dans l'image : /opt/dbt-venv, lancé en sous-processus)
pip install -r requirements-dbt.txt

# Airflow, uniquement pour les tests d'intégrité des DAGs (.venv-airflow)
pip install -r requirements-airflow.txt \
  --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.1/constraints-3.12.txt"
```

```bash
ruff check src tests airflow/dags scripts

# Tests ETL (comme en CI) : sans les tests qui demandent Airflow ou dbt
pytest --ignore=tests/test_dag_integrity.py --ignore=tests/test_player_stats_silver_to_gold.py

pytest tests/test_dag_integrity.py -v        # dans le venv Airflow
DBT_PROFILES_DIR=dbt dbt parse               # mkdir -p /tmp/dbt avant (chemin DuckDB du profil)
pytest tests/test_player_stats_silver_to_gold.py -v   # nécessite dbt

pytest tests/test_config.py::nom_du_test     # un seul test

docker build -t rugby-data-stats:local .
bash scripts/smoke_test_image.sh rugby-data-stats:local   # réseau coupé
```

`tests/conftest.py` **bloque tout accès réseau** (patch de `socket.connect`) et isole `AIRFLOW_HOME`. Le scraping doit donc être testé avec des fixtures (`tests/fixtures/`), jamais avec de vraies requêtes. Il force aussi `RUGBY_ENV=INT` et `AIRFLOW_VAR_ENV=INT`.

## Architecture

### Tâches ETL
Chaque domaine dans `src/` (`match_calendar`, `players_per_match`, `player_stats`, `players_metadata`, `teams`) a un sous-dossier par étape : `raw_to_bronze/`, `bronze_to_silver/` et `silver_to_gold/`. Chacun expose un `run.py` avec `run(ENV, competition, season)`. Comme `project_task` passe toujours les trois arguments, les étapes qui ne dépendent pas d'une compétition (`players_metadata`, `teams`) les acceptent sans les utiliser.

Point d'entrée unique : `python -m src.utils.project_task <module> <env> <competition> <season>`, qui importe le module et appelle `run(...)`. C'est la commande lancée par les DAGs.

### Métadonnées joueurs (`players_metadata`)
Référentiel des joueurs (nom, âge, taille, poids, photo, nationalité, postes), scrappé sur AllRugby, indépendant des stats :
- **Liste des joueurs** : dérivée des feuilles de match Silver (`silver/players_per_match/<competition>/saison-<season>/<match>/<équipe>.json`), jamais d'une liste manuelle. `raw_to_bronze/run.py` ne scrappe que les joueurs sans fichier Bronze (nouveaux joueurs ; `competition="all"` = toutes les compétitions) ; `raw_to_bronze/refresh_run.py` rescrappe tous les joueurs de la saison (rafraîchissement annuel). Pause de 1,5 s entre deux requêtes.
- **Bronze = HTML brut** : `bronze/players_metadata/<allrugby_player_id>/<id>.html` (fragment titre + `#bio` + postes, avec URL source et date en `<meta>`) + `<id>.flag`. Aucun parsing en Bronze : il est fait dans `bronze_to_silver/transform.py`, pour pouvoir retraiter sans rescrapper.
- **Silver** : `silver/players_metadata/<allrugby_player_id>.json`, champs en anglais. Le poste principal est le poste détaillé le plus joué comme titulaire, ou à défaut le poste du titre de la page (joueur jamais titulaire) ; `nationality`/`country_flag` suivent la cascade nationalité sportive → autre nationalité mentionnée → drapeau du titre.
- **Identifiants** : `allrugby_player_id` (ex. `dany-priso-2557`, calculé par `src/players_metadata/ids.py`), `allrugby_player_url`, `rugbypass_player_id`, `rugbypass_player_url`. La correspondance RugbyPass n'est pas recalculée : elle est reprise des feuilles de match Silver (faite par `players_per_match`), donc `players_metadata` doit tourner **après** `players_per_match/bronze_to_silver`. `rugbypass_player_id` est la clé de jointure avec les stats (dans Power BI, pas dans un fichier fusionné).
- **Anti-scraping** : avec un User-Agent minimal, AllRugby sert des données fausses (taille, poids, âge). Toujours passer par `utils.scrapping_config.config_scrap`.

### Configuration et stockage
`src/config.py` : `load_config(env)` construit tous les chemins à partir de `RUGBY_DATA_DIR` (obligatoire) et de l'environnement (`DEV`/`INT`/`AP`/`PROD`, via l'argument ou `RUGBY_ENV`) :
`<RUGBY_DATA_DIR>/<ENV>/{context,tmp,logs,errors,data/{bronze,silver,gold}}`.
`context/` contient des référentiels, par exemple `competitions_names.csv` (correspondance des noms AllRugby ↔ RugbyPass).

### Noms d'équipe : AllRugby ≠ RugbyPass
Deux nommages coexistent. Les feuilles de match, les dossiers Bronze `player_stats` et les flags utilisent le **libellé AllRugby** du calendrier (ex. `paris`, `cardiff`, `northamtp.` : un libellé d'affichage, parfois abrégé). Les effectifs (`context/teams.csv`, `teams_rosters.json`) et la colonne `team` du Gold `players_metadata` utilisent le **slug RugbyPass** (`stade-francais`, `cardiff-blues`, `northampton`). Le `team_id` du Gold stats est l'identifiant numérique RugbyPass. Les deux nommages ne se rencontrent que dans `players_per_match/bronze_to_silver` et `recovering`, qui passent par `context/team_aliases.csv` (`allrugby_label;rugbypass_team`, uniquement les écarts, plusieurs libellés possibles par équipe ; `src/teams/team_aliases.py`). Ne jamais renommer à la main `teams_rosters.json` : le DAG `teams` le réécrit.

**Mode strict** : les effectifs sont un prérequis. Le DAG `teams` doit avoir tourné avant le premier pipeline stats d'une compétition, et chaque équipe des feuilles de match doit s'y trouver (directement ou par alias). Sinon le match échoue sans rien écrire, et la tâche échoue à la fin (les autres matchs sont traités, le flag Bronze est conservé pour un retraitement). Nouvelle équipe ou nouvelle compétition : compléter `teams.csv` (et l'alias si besoin), puis relancer `teams`.

Les logs vont dans des fichiers sous `LOGS_PATH` (`src/utils/logging.py`), pas dans stdout.

### Enchaînement entre étapes : fichiers flag
Les étapes communiquent par le système de fichiers, sans base de données. Une étape dépose un fichier `.flag` (`to_do.flag` dans un dossier de match, `<joueur>$<équipe>$<compétition>$<saison>.flag` pour les stats joueur, `<allrugby_player_id>.flag` pour les métadonnées joueurs) ; l'étape suivante cherche ces flags avec `rglob`, traite les éléments concernés, puis supprime le flag. Pour modifier une étape, il faut conserver ce contrat. Pour `players_metadata`, `bronze_to_silver` dépose en plus `silver/players_metadata/to_gold.flag` dès qu'un joueur est écrit : sans ce flag, `silver_to_gold` ne lance pas dbt (rien n'a changé), et le flag n'est supprimé qu'après un dbt réussi. Les erreurs de scraping sont écrites dans `ERRORS_PATH` et reprises par `src/recovering/` et `player_stats/raw_to_bronze/recovering_run.py`.

**Pas de faux succès** : une étape qui n'a pas fait son travail doit échouer (exception relancée), jamais sortir en code 0. Sinon Airflow affiche du vert et les étapes suivantes consomment des données vides. Pour `player_stats/raw_to_bronze`, deux cas sont comptés à part, sur les joueurs distincts (un joueur présent dans plusieurs matchs compte une fois), et vérifiés après `recovering` :
- **erreur technique** (404, balise absente, URL vide, réseau) : écrite dans `ERRORS_PATH` et reprise par `recovering` ; la tâche échoue au-delà de 10 % (`MAX_TECHNICAL_ERROR_RATE`) ;
- **page sans stats** pour la compétition et la saison (`NoStatsForSeason` : remplaçant non entré, joueur sans stats sur RugbyPass, environ 13 % en temps normal) : simple WARNING, pas d'écriture dans `ERRORS_PATH` (`recovering` n'y peut rien) ; la tâche échoue au-delà de 50 % (`MAX_NO_STATS_RATE`), signe d'un changement de format du site.

**Saison RugbyPass** : reconnue par ses années (`competition.season.years`), jamais par son libellé, qui est passé de `2026/2027` à `2026/27` en cours de saison. Le Silver reconstruit `competition.season` à partir des années, donc toujours au format `2026/2027`.

### Gold / dbt
`dbt_project.yml` est à la racine, les modèles dans `dbt/models/`, le profil dans `dbt/profiles.yml` (DuckDB dans `/tmp/dbt/`). Les étapes `silver_to_gold` appellent `src/utils/dbt_run.py`, qui lance `dbt run --select <modèle> --vars {...}` en sous-processus. Chaque étape sélectionne **son propre modèle**, jamais tout le dossier (`--select gold` lancerait tous les modèles Gold) :
- `dbt-competition-stats` (stats, vars `competition`, `season`, `SILVER_PATH`, `GOLD_PATH`) : lit les JSON Silver (`read_json_auto`) et écrit `gold/player_stats/<competition>_<season>.parquet` ;
- `players_metadata` (vars `SILVER_PATH`, `GOLD_PATH`) : écrit `gold/players_metadata/players_metadata.parquet`, un joueur par ligne, avec un schéma déclaré explicitement (un champ absent du JSON devient silencieusement `null`). La colonne `team` (équipe actuelle) et `rugbypass_player_url` viennent d'une jointure avec `silver/teams/teams_rosters.json` sur `rugbypass_player_id`, plus à jour que la correspondance figée dans les feuilles de match. `team` reste `null` si le slug est absent des effectifs ou présent dans plusieurs (homonymes) ; l'URL reprend celle des feuilles de match si le joueur est absent des effectifs. Le fichier d'effectifs doit exister, sinon dbt échoue.

`tests/dbt/test_dbt.py` vérifie la liste exacte des modèles : à mettre à jour avec tout nouveau modèle.

**Publication sur ADLS** : Power BI ne sait pas lire Azure Files, donc le Gold de référence est dans le conteneur `gold` d'un Azure Data Lake Storage Gen2 (PROD uniquement ; Azure Files n'est que l'espace de travail de dbt). Chaque étape `silver_to_gold` qui produit des fichiers finit par `sync_gold_to_adls(config, env, "<dossier gold>")` (`src/utils/adls_sync.py`), qui synchronise `gold/<dossier>/` vers le préfixe `<dossier>/` :
- comparaison par MD5 : fichiers nouveaux ou modifiés envoyés, fichiers disparus supprimés, rien si rien n'a changé. La synchronisation est idempotente et tourne à chaque passage, même sans dbt, ce qui rattrape un échec précédent ;
- envoi vers un nom temporaire puis renommage (atomique sur ADLS), donc pas de fichier à moitié écrit pour Power BI ;
- refus de synchroniser si le dossier local est absent ou vide (partage non monté), pour ne rien supprimer dans ADLS ;
- hors PROD, rien n'est fait. En PROD, la variable `ADLS_ACCOUNT_NAME` (Variable Airflow du même nom, transmise par `DOCKER_KWARGS`) est obligatoire. Authentification par `DefaultAzureCredential` : identité managée de VM-2 (rôle « Storage Blob Data Contributor » sur le compte), aucun secret.

### Airflow
- `airflow/dags/common_config.py` regroupe ce que partagent les DAGs : configuration Docker (`DOCKER_KWARGS`, `DOCKER_URL`), `prepare_docker_image` et les Datasets `STATS_PIPELINE_DONE` et `TEAMS_ROSTERS_DONE`. Il ne définit aucun DAG et est exclu du parsing par `airflow/dags/.airflowignore` ; il est importé directement (`from common_config import ...`), d'où `airflow/dags` dans le `pythonpath` pytest. Il doit être déployé sur VM-1 avec les DAGs.
- `airflow/dags/dag-stats-pipeline.py` est le DAG principal. Il génère un DAG `stats_<competition>_<season>` pour chaque entrée de `COMPETITION_SEASONS`. Chaque DAG fait un `prepare_docker_image` (pull de `ghcr.io/.../rugby-data-stats:latest` sur une VM distante via SSH), puis enchaîne les groupes `calendar` → `players_per_match` → `player_stats`, de 3 `DockerOperator` chacun. L'environnement vient de la Variable Airflow `ENV`. La dernière tâche (`player_stats.silver_to_gold`) émet le Dataset `STATS_PIPELINE_DONE` quand elle réussit.
- `airflow/dags/dag-players-metadata.py` définit `players_metadata` (nouveaux joueurs, déclenché par `STATS_PIPELINE_DONE | TEAMS_ROSTERS_DONE`, c'est-à-dire après la fin d'un DAG stats, jamais en parallèle de ses étapes, ou après une mise à jour des effectifs ; `|` = l'un ou l'autre, une liste attendrait les deux) et `players_metadata_refresh` (rafraîchissement annuel, lancé manuellement). Ils couvrent toutes les compétitions (`all`) pour la saison `SEASON`, à mettre à jour en même temps que `COMPETITION_SEASONS`.
- `airflow/dags/dag-teams.py` définit `teams` (effectifs RugbyPass, lancé manuellement deux ou trois fois par saison) : `raw_to_bronze` → `bronze_to_silver`, qui réécrit `silver/teams/teams_rosters.json`, dépose `silver/players_metadata/to_gold.flag` (la colonne `team` du Gold en dépend) et émet `TEAMS_ROSTERS_DONE`. Prérequis des DAGs stats (voir « Noms d'équipe »).
- `tests/test_dag_integrity.py` vérifie les DAG ids, le nombre de tâches (10 pour les stats, 4 pour les métadonnées, 3 pour `teams`), les commandes exactes et le déclenchement par Dataset : il faut le mettre à jour en même temps que les DAGs.
- Les autres `dag-elt-*.py` / `dag-teams-rosters.py` sont d'anciens DAGs basés sur `PythonOperator`, avec des chemins de modules sans le préfixe `src.`. D'où `pythonpath = [".", "src"]` dans pytest et `PYTHONPATH=/app/src:/app` dans l'image. Ils ne sont plus à jour (ils ne passent que `ENV` à `run()`), sont conservés pour l'instant et seront supprimés plus tard : ne pas les corriger ni s'en servir comme modèle.
- Ruff ignore `I001` dans `airflow/dags/` (le dossier `airflow/` local fausse le tri des imports). `other/` contient d'anciens scripts exclus du lint.

### Déploiement : deux VMs sur Azure
- **VM-1 (Airflow)** : Airflow tourne dans son propre conteneur Docker, et les DAGs de `airflow/dags/` sont déployés sur cette VM. Il ne fait qu'orchestrer et n'exécute pas le code ETL. Aujourd'hui la CI/CD ne déploie que l'image du worker ; il est prévu que le CD publie aussi sur GHCR ce dont la VM-1 a besoin (DAGs / image Airflow), et que la VM-1 le récupère depuis GHCR. C'est déjà représenté dans le schéma de `docs/index.html`, mais pas encore implémenté.
- **VM-2 (worker, `DOCKER_URL` dans `airflow/dags/common_config.py`)** : exécute chaque tâche dans un conteneur de l'image `rugby-data-stats`.
- **Stockage** : les données (Bronze/Silver/Gold, context, logs, errors) sont sur un **partage de fichiers Azure** (Azure File Share), monté sur VM-2 dans `/media/projects/rugby_data_platform`, puis monté dans chaque conteneur sur `/app/data` (= `RUGBY_DATA_DIR`). Comme c'est un partage réseau, il ne faut pas compter sur les verrous de fichiers ni sur des renommages atomiques.

L'image du `Dockerfile` est donc l'image **worker** : elle contient le code ETL et dbt, mais volontairement pas Airflow.

### CI/CD
- `ci.yml` (PR vers `main`) : jobs lint, tests ETL, tests Airflow et dbt, regroupés par `ci-ok`.
- `deploy.yml` (push sur `main`) : build de l'image, smoke test, publication sur GHCR (`:latest` et `:sha-<sha>`). Les DAGs utilisent l'image `:latest`.
- Le développement se fait sur la branche `dev`.
