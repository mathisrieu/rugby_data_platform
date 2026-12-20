
from datetime import datetime

from airflow import DAG
from airflow.datasets import Dataset
from airflow.operators.python import PythonOperator
from airflow.providers.docker.operators.docker import DockerOperator
from airflow.utils.task_group import TaskGroup

# configuration Docker, préparation de l'image et Dataset partagés avec dag-players-metadata.py
from common_config import DOCKER_KWARGS, STATS_PIPELINE_DONE, prepare_docker_image


# ---------------------------------------------------------------------
# Compétitions et saisons
# ---------------------------------------------------------------------

COMPETITION_SEASONS = {
    "top-14": ("2026-2027",),
    "pro-d2": ("2026-2027",),
    "premiership": ("2026-2027",),
    "champions-cup": ("2026-2027",),
    "challenge-cup": ("2026-2027",),
    "urc": ("2026-2027",),
}


# ---------------------------------------------------------------------
# Étapes ETL
# ---------------------------------------------------------------------

TASK_GROUPS = {
    "calendar": (
        ("raw_to_bronze", "src.match_calendar.raw_to_bronze.run"),
        ("bronze_to_silver", "src.match_calendar.bronze_to_silver.run"),
        ("silver_to_gold", "src.match_calendar.silver_to_gold.run"),
    ),
    "players_per_match": (
        ("raw_to_bronze", "src.players_per_match.raw_to_bronze.run"),
        ("bronze_to_silver", "src.players_per_match.bronze_to_silver.run"),
        ("silver_to_gold", "src.players_per_match.silver_to_gold.run"),
    ),
    "player_stats": (
        ("raw_to_bronze", "src.player_stats.raw_to_bronze.run"),
        ("bronze_to_silver", "src.player_stats.bronze_to_silver.run"),
        ("silver_to_gold", "src.player_stats.silver_to_gold.run"),
    ),
}


# ---------------------------------------------------------------------
# Création des groupes de tâches
# ---------------------------------------------------------------------

def create_task_group(
    group_id: str,
    steps: tuple[tuple[str, str], ...],
    competition: str,
    season: str,
    final_outlets: list[Dataset] | None = None,
) -> TaskGroup:

    with TaskGroup(group_id=group_id) as task_group:

        previous_task = None

        for index, (task_id, module_path) in enumerate(steps):

            is_last_step = index == len(steps) - 1

            task = DockerOperator(
                task_id=task_id,
                command=[
                    "python",
                    "-m",
                    "src.utils.project_task",
                    module_path,
                    "{{ var.value.ENV }}",
                    competition,
                    season,
                ],
                outlets=(final_outlets or []) if is_last_step else [],
                **DOCKER_KWARGS,
            )

            if previous_task is not None:
                previous_task >> task

            previous_task = task

    return task_group


# ---------------------------------------------------------------------
# Création des DAGs
# ---------------------------------------------------------------------

def create_competition_season_dag(
    competition: str,
    season: str,
) -> DAG:

    dag_id = f"stats_{competition}_{season}"

    with DAG(
        dag_id=dag_id,
        start_date=datetime(2025, 1, 1),
        schedule=None,
        catchup=False,
        max_active_runs=1,
        tags=["stats", competition, season],
    ) as dag:

        # 1. Téléchargement de l'image sur VM-2
        prepare_image = PythonOperator(
            task_id="prepare_docker_image",
            python_callable=prepare_docker_image,
        )

        # 2. Création des groupes ETL
        groups = {
            group_id: create_task_group(
                group_id,
                steps,
                competition,
                season,
                # fin du pipeline stats : signale au DAG players_metadata qu'il peut démarrer
                final_outlets=[STATS_PIPELINE_DONE] if group_id == "player_stats" else None,
            )
            for group_id, steps in TASK_GROUPS.items()
        }

        # 3. Ordonnancement
        prepare_image >> groups["calendar"]

        groups["calendar"] >> groups["players_per_match"]
        groups["players_per_match"] >> groups["player_stats"]

    return dag


# ---------------------------------------------------------------------
# Instanciation des DAGs
# ---------------------------------------------------------------------

for competition, seasons in COMPETITION_SEASONS.items():

    for season in seasons:

        competition_dag = create_competition_season_dag(
            competition,
            season,
        )

        globals()[competition_dag.dag_id] = competition_dag
