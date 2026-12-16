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
Chaque domaine dans `src/` (`match_calendar`, `players_per_match`, `player_stats`, `teams`) a un sous-dossier par étape : `raw_to_bronze/`, `bronze_to_silver/` et `silver_to_gold/`. Chacun expose un `run.py` avec `run(ENV, competition, season)` (seul `teams` prend uniquement `ENV`).

Point d'entrée unique : `python -m src.utils.project_task <module> <env> <competition> <season>`, qui importe le module et appelle `run(...)`. C'est la commande lancée par les DAGs.

### Configuration et stockage
`src/config.py` : `load_config(env)` construit tous les chemins à partir de `RUGBY_DATA_DIR` (obligatoire) et de l'environnement (`DEV`/`INT`/`AP`/`PROD`, via l'argument ou `RUGBY_ENV`) :
`<RUGBY_DATA_DIR>/<ENV>/{context,tmp,logs,errors,data/{bronze,silver,gold}}`.
`context/` contient des référentiels, par exemple `competitions_names.csv` (correspondance des noms AllRugby ↔ RugbyPass).

Les logs vont dans des fichiers sous `LOGS_PATH` (`src/utils/logging.py`), pas dans stdout.

### Enchaînement entre étapes : fichiers flag
Les étapes communiquent par le système de fichiers, sans base de données. Une étape dépose un fichier `.flag` (`to_do.flag` dans un dossier de match, `<joueur>$<équipe>$<compétition>$<saison>.flag` pour les stats joueur) ; l'étape suivante cherche ces flags avec `rglob`, traite les éléments concernés, puis supprime le flag. Pour modifier une étape, il faut conserver ce contrat. Les erreurs de scraping sont écrites dans `ERRORS_PATH` et reprises par `src/recovering/` et `player_stats/raw_to_bronze/recovering_run.py`.

### Gold / dbt
`dbt_project.yml` est à la racine, les modèles dans `dbt/models/`, le profil dans `dbt/profiles.yml` (DuckDB dans `/tmp/dbt/`). Les étapes `silver_to_gold` appellent `src/utils/dbt_run.py`, qui lance `dbt run --select gold --vars {...}` en sous-processus, avec `competition`, `season`, `SILVER_PATH` et `GOLD_PATH`. Le modèle lit les JSON Silver (`read_json_auto`) et écrit un Parquet externe `gold/player_stats/<competition>_<season>.parquet`.

### Airflow
- `airflow/dags/dag-stats-pipeline.py` est le DAG principal. Il génère un DAG `stats_<competition>_<season>` pour chaque entrée de `COMPETITION_SEASONS`. Chaque DAG fait un `prepare_docker_image` (pull de `ghcr.io/.../rugby-data-stats:latest` sur une VM distante via SSH), puis enchaîne les groupes `calendar` → `players_per_match` → `player_stats`, de 3 `DockerOperator` chacun. L'environnement vient de la Variable Airflow `ENV`. `tests/test_dag_integrity.py` vérifie les DAG ids, le nombre de tâches (10) et les commandes exactes : il faut le mettre à jour en même temps que le DAG.
- Les autres `dag-elt-*.py` / `dag-teams-rosters.py` sont d'anciens DAGs basés sur `PythonOperator`, avec des chemins de modules sans le préfixe `src.`. D'où `pythonpath = [".", "src"]` dans pytest et `PYTHONPATH=/app/src:/app` dans l'image. Ils ne sont plus à jour (ils ne passent que `ENV` à `run()`), sont conservés pour l'instant et seront supprimés plus tard : ne pas les corriger ni s'en servir comme modèle.
- Ruff ignore `I001` dans `airflow/dags/` (le dossier `airflow/` local fausse le tri des imports). `other/` contient d'anciens scripts exclus du lint.

### Déploiement : deux VMs sur Azure
- **VM-1 (Airflow)** : Airflow tourne dans son propre conteneur Docker, et les DAGs de `airflow/dags/` sont déployés sur cette VM. Il ne fait qu'orchestrer et n'exécute pas le code ETL. Aujourd'hui la CI/CD ne déploie que l'image du worker ; il est prévu que le CD publie aussi sur GHCR ce dont la VM-1 a besoin (DAGs / image Airflow), et que la VM-1 le récupère depuis GHCR. C'est déjà représenté dans le schéma de `docs/index.html`, mais pas encore implémenté.
- **VM-2 (worker, `DOCKER_URL` dans le DAG)** : exécute chaque tâche dans un conteneur de l'image `rugby-data-stats`.
- **Stockage** : les données (Bronze/Silver/Gold, context, logs, errors) sont sur un **partage de fichiers Azure** (Azure File Share), monté sur VM-2 dans `/media/projects/rugby_data_platform`, puis monté dans chaque conteneur sur `/app/data` (= `RUGBY_DATA_DIR`). Comme c'est un partage réseau, il ne faut pas compter sur les verrous de fichiers ni sur des renommages atomiques.

L'image du `Dockerfile` est donc l'image **worker** : elle contient le code ETL et dbt, mais volontairement pas Airflow.

### CI/CD
- `ci.yml` (PR vers `main`) : jobs lint, tests ETL, tests Airflow et dbt, regroupés par `ci-ok`.
- `deploy.yml` (push sur `main`) : build de l'image, smoke test, publication sur GHCR (`:latest` et `:sha-<sha>`). Les DAGs utilisent l'image `:latest`.
- Le développement se fait sur la branche `dev`.
