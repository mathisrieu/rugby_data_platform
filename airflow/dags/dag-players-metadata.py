from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.providers.docker.operators.docker import DockerOperator

# configuration Docker, préparation de l'image et Dataset partagés avec dag-stats-pipeline.py
from common_config import DOCKER_KWARGS, STATS_PIPELINE_DONE, TEAMS_ROSTERS_DONE, prepare_docker_image

# ---------------------------------------------------------------------
# Déclenchement et paramètres
# ---------------------------------------------------------------------

# Saison en cours : les nouveaux joueurs sont cherchés sur ses feuilles de match, toutes compétitions confondues.
SEASON = "2026-2027"
ALL_COMPETITIONS = "all"


# ---------------------------------------------------------------------
# Étapes ETL
# ---------------------------------------------------------------------

NEW_PLAYERS_STEPS = (
    ("raw_to_bronze", "src.players_metadata.raw_to_bronze.run"),
    ("bronze_to_silver", "src.players_metadata.bronze_to_silver.run"),
    ("silver_to_gold", "src.players_metadata.silver_to_gold.run"),
)

REFRESH_STEPS = (
    ("raw_to_bronze", "src.players_metadata.raw_to_bronze.refresh_run"),
    ("bronze_to_silver", "src.players_metadata.bronze_to_silver.run"),
    ("silver_to_gold", "src.players_metadata.silver_to_gold.run"),
)


# ---------------------------------------------------------------------
# Création des DAGs
# ---------------------------------------------------------------------

def create_players_metadata_dag(dag_id: str, steps: tuple[tuple[str, str], ...], schedule, tags: list[str]) -> DAG:

    with DAG(
        dag_id=dag_id,
        start_date=datetime(2025, 1, 1),
        schedule=schedule,
        catchup=False,
        max_active_runs=1,
        tags=["players_metadata", *tags],
    ) as dag:

        previous_task = PythonOperator(
            task_id="prepare_docker_image",
            python_callable=prepare_docker_image,
        )

        for task_id, module_path in steps:
            task = DockerOperator(
                task_id=task_id,
                command=[
                    "python",
                    "-m",
                    "src.utils.project_task",
                    module_path,
                    "{{ var.value.ENV }}",
                    ALL_COMPETITIONS,
                    SEASON,
                ],
                **DOCKER_KWARGS,
            )
            previous_task >> task
            previous_task = task

    return dag


# Nouveaux joueurs : déclenché à la fin d'un DAG stats (jamais en parallèle de ses étapes),
# ou après une mise à jour des effectifs (DAG teams), pour recalculer la colonne team du Gold.
# "|" = l'un OU l'autre (une liste [A, B] attendrait que les deux soient mis à jour).
players_metadata_dag = create_players_metadata_dag(
    dag_id="players_metadata",
    steps=NEW_PLAYERS_STEPS,
    schedule=(STATS_PIPELINE_DONE | TEAMS_ROSTERS_DONE),
    tags=["new_players"],
)

# Rafraîchissement de tous les joueurs de la saison : lancé manuellement, une fois par saison.
players_metadata_refresh_dag = create_players_metadata_dag(
    dag_id="players_metadata_refresh",
    steps=REFRESH_STEPS,
    schedule=None,
    tags=["refresh"],
)
