from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.providers.docker.operators.docker import DockerOperator

# configuration Docker, préparation de l'image et Datasets partagés avec les autres DAGs
from common_config import DOCKER_KWARGS, TEAMS_ROSTERS_DONE, prepare_docker_image

# ---------------------------------------------------------------------
# Paramètres
# ---------------------------------------------------------------------

# Les effectifs ne dépendent ni d'une compétition ni d'une saison (liste des équipes dans context/teams.csv) ;
# project_task attend quand même ces deux arguments, que les étapes teams ignorent.
ALL = "all"

TEAMS_STEPS = (
    ("raw_to_bronze", "src.teams.raw_to_bronze.run"),
    ("bronze_to_silver", "src.teams.bronze_to_silver.run"),
)


# ---------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------

# Effectifs des équipes (RugbyPass) : lancé manuellement, deux ou trois fois par saison (mercato, jokers).
# La dernière étape émet TEAMS_ROSTERS_DONE, qui déclenche players_metadata pour mettre à jour la colonne team.
with DAG(
    dag_id="teams",
    start_date=datetime(2025, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    tags=["teams"],
) as dag:

    previous_task = PythonOperator(
        task_id="prepare_docker_image",
        python_callable=prepare_docker_image,
    )

    for task_id, module_path in TEAMS_STEPS:
        is_last_step = task_id == TEAMS_STEPS[-1][0]
        task = DockerOperator(
            task_id=task_id,
            command=[
                "python",
                "-m",
                "src.utils.project_task",
                module_path,
                "{{ var.value.ENV }}",
                ALL,
                ALL,
            ],
            outlets=[TEAMS_ROSTERS_DONE] if is_last_step else [],
            **DOCKER_KWARGS,
        )
        previous_task >> task
        previous_task = task
