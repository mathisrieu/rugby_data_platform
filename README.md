# Rugby Data Platform

[![CI](https://github.com/mathisrieu/rugby_data_platform/actions/workflows/ci.yml/badge.svg)](https://github.com/mathisrieu/rugby_data_platform/actions/workflows/ci.yml)
[![Deploy](https://github.com/mathisrieu/rugby_data_platform/actions/workflows/deploy.yml/badge.svg)](https://github.com/mathisrieu/rugby_data_platform/actions/workflows/deploy.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Airflow 2.10](https://img.shields.io/badge/airflow-2.10-017CEE?logo=apacheairflow&logoColor=white)
![dbt + DuckDB](https://img.shields.io/badge/dbt-DuckDB-FF694B?logo=dbt&logoColor=white)

Plateforme ELT de bout en bout qui collecte des statistiques de rugby sur le web, les transforme selon une architecture médaillon (Bronze → Silver → Gold) et les met à disposition d'un rapport Power BI. Le pipeline est orchestré par Apache Airflow, modélisé avec dbt et DuckDB, et déployé sur Azure.

- **Page du projet** : [mathisrieu.github.io/rugby_data_platform](https://mathisrieu.github.io/rugby_data_platform/), avec l'architecture détaillée et un aperçu du rapport
- **Rapport Power BI** : [`rugby_data_analytics.pbix`](docs/assets/rugby_data_analytics.pbix), à ouvrir dans Power BI Desktop

## Sommaire

- [Architecture](#architecture)
- [Périmètre des données](#périmètre-des-données)
- [Orchestration](#orchestration)
- [Principes de conception](#principes-de-conception)
- [Infrastructure et déploiement](#infrastructure-et-déploiement)
- [Démarrage en local](#démarrage-en-local)
- [Tests et qualité](#tests-et-qualité)
- [Structure du dépôt](#structure-du-dépôt)
- [Données et utilisation](#données-et-utilisation)

## Architecture

```mermaid
flowchart LR
    S["RugbyPass<br/>AllRugby"] --> B["Bronze<br/>données brutes"]
    B --> SI["Silver<br/>JSON nettoyés"]
    SI --> G["Gold<br/>Parquet"]
    G --> L["Azure Data Lake<br/>Storage Gen2"]
    L --> P["Power BI"]

    PY["Python<br/>Requests, BeautifulSoup, pandas"] -. collecte et nettoyage .-> B
    PY -.-> SI
    DBT["dbt + DuckDB"] -. modélisation .-> G
    AF["Apache Airflow"] -. orchestre .-> PY
    AF -. orchestre .-> DBT
```

| Couche | Contenu | Traitement |
|---|---|---|
| **Bronze** | Données brutes telles que collectées (JSON, HTML) | Python : scraping |
| **Silver** | Données nettoyées et structurées, un fichier JSON par entité | Python : parsing, normalisation, rapprochement des sources |
| **Gold** | Tables analytiques au format Parquet | dbt + DuckDB |

Chaque domaine fonctionnel est découpé en étapes (`raw_to_bronze`, `bronze_to_silver`, `silver_to_gold`), lancées par un point d'entrée unique, identique en local et dans Airflow.

## Périmètre des données

| Domaine | Contenu | Source |
|---|---|---|
| `match_calendar` | Calendriers et résultats des compétitions | AllRugby |
| `players_per_match` | Feuilles de match : joueurs alignés, titulaires et remplaçants | AllRugby |
| `player_stats` | Statistiques individuelles des joueurs par compétition et par saison | RugbyPass |
| `teams` | Effectifs des équipes | RugbyPass |
| `players_metadata` | Référentiel des joueurs : âge, taille, poids, photo, nationalité, postes | AllRugby |

Compétitions couvertes : Top 14, Pro D2, Premiership, United Rugby Championship (URC), Champions Cup et Challenge Cup.

Les deux sources nomment différemment les équipes et les joueurs. Le rapprochement se fait une seule fois, dans la couche Silver, à l'aide d'un référentiel d'alias. L'identifiant RugbyPass du joueur sert ensuite de clé de jointure entre les statistiques et les métadonnées.

## Orchestration

Les DAGs Airflow lancent chaque étape dans un conteneur Docker sur une machine dédiée (`DockerOperator`).

| DAG | Rôle | Déclenchement |
|---|---|---|
| `stats_<compétition>_<saison>` | Calendrier → feuilles de match → statistiques des joueurs (10 tâches) | Manuel |
| `teams` | Effectifs des équipes, prérequis des DAGs de statistiques | Manuel, quelques fois par saison |
| `players_metadata` | Métadonnées des nouveaux joueurs | Automatique, par Dataset Airflow, après un DAG de statistiques ou une mise à jour des effectifs |
| `players_metadata_refresh` | Rafraîchissement de tous les joueurs de la saison | Manuel, une fois par an |

Un DAG de statistiques est généré pour chaque couple compétition/saison déclaré dans [`airflow/dags/dag-stats-pipeline.py`](airflow/dags/dag-stats-pipeline.py). Les tâches et leurs dépendances sont définies une seule fois, et chaque DAG garde ses propres statuts et logs.

## Principes de conception

- **Aucun faux succès.** Une étape qui n'a pas fait son travail échoue au lieu de se terminer en succès avec des données vides. Pour le scraping des statistiques, les erreurs techniques sont reprises automatiquement, puis la tâche échoue au-delà de 10 % d'erreurs ou de 50 % de pages sans statistiques, signe probable d'un changement de format du site.
- **Bronze rejouable.** Les pages HTML sont conservées brutes et le parsing n'a lieu qu'en Silver : une correction de parsing se rejoue sans nouvelle collecte.
- **Enchaînement par fichiers flag.** Chaque étape dépose un marqueur pour les éléments à traiter. L'étape suivante ne traite que ceux-là, puis supprime le marqueur. Le pipeline est donc incrémental et reprend là où il s'est arrêté, sans base de données.
- **Mode strict sur les référentiels.** Un match dont une équipe est inconnue des effectifs échoue sans rien écrire, plutôt que de produire des jointures incomplètes.
- **Publication idempotente.** La synchronisation du Gold vers ADLS compare les empreintes MD5, n'envoie que les fichiers modifiés et écrit par renommage, sans jamais exposer de fichier partiel à Power BI.
- **Collecte incrémentale.** Seuls les éléments nouveaux sont collectés, par exemple les joueurs absents du référentiel, avec une pause entre deux requêtes.

## Infrastructure et déploiement

```mermaid
flowchart LR
    GH["GitHub Actions"] -- "build, test, push" --> R["GHCR<br/>image worker"]
    A["VM Airflow"] -- "DockerOperator (SSH)" --> W["VM worker<br/>conteneurs ETL + dbt"]
    R -- "pull" --> W
    W <--> F["Azure Files<br/>Bronze / Silver / Gold"]
    W -- "synchronisation Gold" --> L["ADLS Gen2"]
    L --> P["Power BI"]
```

| Composant | Rôle |
|---|---|
| VM Airflow | Héberge Apache Airflow dans un conteneur Docker. Orchestre les DAGs sans exécuter le code métier. |
| VM worker | Exécute chaque tâche dans un conteneur de l'image `rugby-data-stats` (code ETL et dbt, sans Airflow). |
| Azure Files | Espace de travail du pipeline : Bronze, Silver, Gold, référentiels et logs. Monté dans chaque conteneur sur `/app/data`. |
| Azure Data Lake Storage Gen2 | Copie de référence de la couche Gold (production uniquement), lue par Power BI. Accès par identité managée, sans secret. |

**CI/CD.**
- Chaque pull request lance le lint, les tests Python, les tests des DAGs Airflow et la validation des modèles dbt.
- Chaque push sur `main` construit l'image du worker, la soumet à un smoke test sans réseau puis la publie sur GitHub Container Registry (`:latest` et `:sha-<commit>`).
- Chaque exécution de DAG récupère la dernière image avant de démarrer.

**Environnements.** Les données sont isolées par environnement (`DEV`, `INT`, `AP`, `PROD`), choisi par la Variable Airflow `ENV` ou par la variable `RUGBY_ENV`. Tous les chemins sont construits dans [`src/config.py`](src/config.py).

## Démarrage en local

### Prérequis

- Python 3.12
- Docker (facultatif, pour exécuter l'image du worker)
- Des fichiers de référence dans `<RUGBY_DATA_DIR>/<ENV>/context/` : `competitions_names.csv`, `teams.csv` et `team_aliases.csv`. Ils ne sont pas versionnés.

### Installation

Le projet utilise des environnements virtuels séparés, car les dépendances d'Airflow, de dbt et du code ETL sont incompatibles entre elles.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt -r requirements-lint.txt
```

dbt s'installe dans un environnement à part (`requirements-dbt.txt`) et doit être accessible dans le `PATH` pour les étapes `silver_to_gold`.

### Exécuter une étape

Chaque étape se lance sans Airflow, avec la même commande que celle des DAGs : `python -m src.utils.project_task <module> <env> <compétition> <saison>`.

```bash
export RUGBY_DATA_DIR="$PWD/data"
python -m src.utils.project_task src.match_calendar.raw_to_bronze.run DEV top-14 2026-2027
```

Ou dans l'image Docker :

```bash
docker build -t rugby-data-stats:local .
docker run --rm -v "$PWD/data:/app/data" rugby-data-stats:local \
  python -m src.utils.project_task src.match_calendar.raw_to_bronze.run DEV top-14 2026-2027
```

Le dossier `data/` est ignoré par Git et par Docker : en production, les données résident sur Azure Files.

## Tests et qualité

Les tests bloquent tout accès réseau : le scraping est testé sur des pages HTML enregistrées dans `tests/fixtures/`.

| Contrôle | Environnement | Commande |
|---|---|---|
| Lint | `.venv` | `ruff check src tests airflow/dags scripts` |
| Tests ETL | `.venv` | `pytest --ignore=tests/test_dag_integrity.py --ignore=tests/test_player_stats_silver_to_gold.py` |
| Intégrité des DAGs | venv Airflow (`requirements-airflow.txt`) | `pytest tests/test_dag_integrity.py` |
| Modèles dbt | venv dbt (`requirements-dbt.txt`) | `DBT_PROFILES_DIR=dbt dbt parse` puis `pytest tests/test_player_stats_silver_to_gold.py` |
| Image Docker | Docker | `bash scripts/smoke_test_image.sh rugby-data-stats:local` |

L'environnement Airflow s'installe avec les contraintes officielles :

```bash
pip install -r requirements-airflow.txt \
  --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.1/constraints-3.12.txt"
```

Le profil dbt écrit sa base DuckDB dans `/tmp/dbt/` : créez ce dossier avant `dbt parse`.

## Structure du dépôt

```text
.
├── airflow/dags/     DAGs Airflow et configuration partagée
├── dbt/              Profil et modèles dbt de la couche Gold
├── docs/             Page du projet (GitHub Pages) et rapport Power BI
├── scripts/          Smoke test de l'image et vérification des DAGs
├── src/              Code ETL, un dossier par domaine
│   └── <domaine>/
│       ├── raw_to_bronze/
│       ├── bronze_to_silver/
│       └── silver_to_gold/   (sauf teams)
├── tests/            Tests automatisés et fixtures HTML
├── Dockerfile        Image du worker (ETL + dbt)
└── dbt_project.yml
```

## Données et utilisation

Ce dépôt contient le code du pipeline, **pas les données collectées**. Celles-ci restent la propriété de leurs sources, notamment RugbyPass et AllRugby. Avant toute collecte ou réutilisation, il appartient à chacun de vérifier les conditions d'utilisation des sites concernés et de respecter les droits applicables.

Ce projet est réalisé à des fins d'apprentissage et de portfolio. Il ne constitue ni une API de données ni une autorisation de redistribuer les contenus collectés.
