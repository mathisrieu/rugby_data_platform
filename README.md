# Rugby Data Platform

> Une plateforme de data engineering pour collecter, transformer et préparer des données statistiques de rugby à l'aide de Python, Apache Airflow, dbt et DuckDB.

Ce projet personnel explore la construction d'un pipeline de données de bout en bout autour de plusieurs compétitions de rugby. Il couvre la récupération des calendriers, des effectifs et des joueurs par match, puis la préparation de statistiques exploitables selon une architecture médaillon, jusqu'à leur exploitation dans un rapport Power BI.

- **Page du projet** : [mathisrieu.github.io/rugby_data_platform](https://mathisrieu.github.io/rugby_data_platform/) (architecture détaillée et aperçu du rapport)
- **Rapport Power BI** : [`rugby_data_analytics.pbix`](docs/assets/rugby_data_analytics.pbix), à ouvrir dans Power BI Desktop

## Vue d'ensemble

Les traitements sont organisés en étapes distinctes : Airflow orchestre les tâches, Python collecte et prépare les données, puis dbt et DuckDB contribuent à leur transformation et à leur agrégation.

```mermaid
flowchart LR
    S["Sources web"] --> A["Collecte Python"]
    A --> B["Bronze<br/>données brutes"]
    B --> C["Silver<br/>données nettoyées et structurées"]
    C --> D["Gold<br/>données agrégées"]
    D --> P["Power BI"]
    O["Apache Airflow"] -. orchestre .-> A
    O -. orchestre .-> C
    T["dbt + DuckDB"] --> D
```

### Étapes du pipeline

1. **Collecter** les calendriers, les effectifs et les données de joueurs et de matchs depuis des sources web.
2. **Conserver** les données récupérées dans la zone Bronze.
3. **Nettoyer et structurer** les données dans la zone Silver avec des traitements Python.
4. **Transformer et agréger** les données avec dbt et DuckDB pour préparer la zone Gold (fichiers Parquet).
5. **Publier** la zone Gold sur Azure Data Lake Storage, où elle est lue par Power BI.
6. **Orchestrer** les traitements et leurs dépendances avec des DAGs Apache Airflow.

Les dossiers de données sont séparés par environnement (`DEV`, `INT`, `AP`, `PROD`). Les chemins sont définis dans `src/config.py` et peuvent être sélectionnés avec la variable `RUGBY_ENV` dans les traitements Python.

## Périmètre fonctionnel

Le dépôt contient des traitements autour de plusieurs sujets :

- calendriers de compétitions ;
- effectifs des équipes ;
- joueurs associés aux matchs ;
- statistiques individuelles de joueurs ;
- métadonnées des joueurs (âge, taille, poids, photo, nationalité, postes) ;
- transformations Bronze → Silver → Gold.

Les données proviennent de deux sources, RugbyPass (statistiques, effectifs) et AllRugby (calendriers, feuilles de match, métadonnées des joueurs), dont les noms d'équipes sont rapprochés par un référentiel d'alias.

Les DAGs de statistiques prévoient notamment les compétitions suivantes : Top 14, Pro D2, Premiership, Champions Cup, Challenge Cup et United Rugby Championship (URC). Un DAG complet est généré pour chaque couple compétition/saison configuré dans `airflow/dags/dag-stats-pipeline.py` ; les tâches et leurs dépendances sont définies une seule fois puis réutilisées. Chaque DAG peut être déclenché manuellement et dispose de ses propres statuts et logs de tâches.

| DAG | Rôle | Déclenchement |
|---|---|---|
| `stats_<compétition>_<saison>` | Calendrier → joueurs par match → statistiques des joueurs | Manuel |
| `teams` | Effectifs des équipes, prérequis des DAGs de statistiques | Manuel, quelques fois par saison |
| `players_metadata` | Métadonnées des nouveaux joueurs | Automatique, après un DAG de statistiques ou une mise à jour des effectifs (Datasets Airflow) |
| `players_metadata_refresh` | Rafraîchissement de tous les joueurs de la saison | Manuel, une fois par an |

## Technologies

| Domaine | Outils |
|---|---|
| Langage et transformations | Python, pandas |
| Collecte web | Requests, Beautiful Soup |
| Orchestration | Apache Airflow |
| Modélisation analytique | dbt Core, dbt-duckdb, DuckDB |
| Qualité du code et tests | Ruff, pytest |
| Exécution reproductible | Docker, GitHub Actions |
| Cloud | Azure (VMs, Azure Files, Data Lake Storage Gen2) |
| Restitution | Microsoft Power BI |

## Déploiement

Le pipeline tourne sur Azure, réparti sur deux machines virtuelles :

| Composant | Rôle |
|---|---|
| VM Airflow | Héberge Apache Airflow dans un conteneur Docker. Orchestre les DAGs, n'exécute pas le code métier. |
| VM worker | Exécute chaque tâche dans un conteneur de l'image `rugby-data-stats`, lancé à distance par Airflow (`DockerOperator`). |
| Partage de fichiers Azure | Stocke toutes les données (Bronze, Silver, Gold, référentiels, logs). Monté sur la VM worker, puis dans chaque conteneur sur `/app/data`. |
| Azure Data Lake Storage Gen2 | Reçoit une copie de la zone Gold (production uniquement), lue par Power BI. |

```mermaid
flowchart LR
    G["GitHub Actions"] -- "image Docker" --> R["GHCR"]
    A["VM Airflow<br/>Apache Airflow"] -- "DockerOperator (SSH)" --> W["VM worker<br/>conteneurs ETL + dbt"]
    R -- "pull" --> W
    W <--> F["Azure File Share<br/>Bronze / Silver / Gold"]
    W -- "synchronisation Gold" --> L["ADLS Gen2"]
    L --> P["Power BI"]
```

L'image construite par le `Dockerfile` est l'image du worker : elle contient le code ETL et dbt, mais pas Airflow. À chaque push sur `main`, GitHub Actions la construit, la teste puis la publie sur GHCR. Au début de chaque exécution, le DAG fait un pull de la dernière version sur la VM worker.

Power BI ne sachant pas lire Azure Files, chaque étape `silver_to_gold` synchronise ses fichiers Gold vers ADLS : seuls les fichiers nouveaux ou modifiés sont envoyés, sans fichier à moitié écrit côté Power BI. L'authentification passe par l'identité managée de la VM worker, sans secret.

L'environnement (`DEV`, `INT`, `AP`, `PROD`) est choisi avec la Variable Airflow `ENV`.

## Exécuter une tâche en local

Chaque étape peut être lancée sans Airflow, avec le même point d'entrée que celui utilisé par les DAGs :

```bash
export RUGBY_DATA_DIR="$PWD/data"
python -m src.utils.project_task src.match_calendar.raw_to_bronze.run DEV top-14 2026-2027
```

Ou à travers l'image Docker :

```bash
docker build -t rugby-data-stats:local .
docker run --rm -v "$PWD/data:/app/data" rugby-data-stats:local \
  python -m src.utils.project_task src.match_calendar.raw_to_bronze.run DEV top-14 2026-2027
```

Le dossier `data/` local est ignoré par Git et par Docker : les données de production sont sur le partage de fichiers Azure, jamais dans le dépôt.

Les étapes `silver_to_gold` demandent `dbt` dans le `PATH` (voir `requirements-dbt.txt`, à installer dans un environnement séparé).

## Tests et contrôles

L'intégration continue vérifie le lint, les tests Python, l'analyse dbt et la construction ainsi que le smoke test de l'image Docker.

Pour exécuter les tests Python dans un environnement de développement :

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pip install -r requirements-lint.txt
pytest --ignore=tests/test_dag_integrity.py --ignore=tests/test_player_stats_silver_to_gold.py
ruff check src tests airflow/dags scripts
```

Les tests d'intégrité des DAGs demandent Airflow (`requirements-airflow.txt`, avec les contraintes Airflow) et les tests du Gold demandent dbt, chacun dans son propre environnement virtuel. Les tests bloquent tout accès réseau : le scraping est testé sur des fixtures HTML.

Pour construire l'image et vérifier son fonctionnement de base :

```bash
docker build -t rugby-data .
bash scripts/smoke_test_image.sh rugby-data
```

Le smoke test vérifie notamment les dépendances, le parsing dbt et le chargement des DAGs Airflow sans accès réseau.

## Structure du dépôt

```text
airflow/dags/   Orchestration des pipelines
dbt/models/     Modèles analytiques Gold
docs/           Page du projet (GitHub Pages) et rapport Power BI
scripts/        Vérifications et smoke tests
src/            Collecte, transformations et utilitaires Python
tests/          Tests automatisés
```

## Données et utilisation

Ce dépôt contient le code du pipeline, **pas les jeux de données extraits**. Les données collectées restent la propriété de leurs sources, notamment RugbyPass et AllRugby. Avant toute collecte ou réutilisation, il appartient à l'utilisateur de vérifier les conditions d'utilisation des sites concernés et de respecter les droits applicables.

Ce projet est présenté à des fins d'apprentissage et de portfolio. Il ne constitue ni une API de données ni une autorisation de redistribuer les contenus collectés.
