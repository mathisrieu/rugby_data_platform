"""Configuration partagée par les DAGs qui exécutent les tâches ETL dans des conteneurs sur VM-2.

Module importé par les DAGs (le dossier des DAGs est dans le PYTHONPATH d'Airflow) ; il ne définit
lui-même aucun DAG et est exclu du parsing du scheduler via .airflowignore.
"""

import docker
from airflow.datasets import Dataset
from docker.types import Mount

# ---------------------------------------------------------------------
# Image Docker du worker
# ---------------------------------------------------------------------

IMAGE_NAME = "ghcr.io/mathisrieu/rugby-data-stats"
IMAGE_TAG = "latest"
IMAGE_REFERENCE = f"{IMAGE_NAME}:{IMAGE_TAG}"

DOCKER_URL = "ssh://azureuser@172.16.0.5"

DOCKER_KWARGS = dict(
    image="{{ ti.xcom_pull(task_ids='prepare_docker_image') }}",
    docker_url=DOCKER_URL,
    auto_remove="success",
    mount_tmp_dir=False,
    mem_limit="800m",
    pool="worker_pool",
    force_pull=False,
    mounts=[
        Mount(
            source="/media/projects/rugby_data_platform",
            target="/app/data",
            type="bind",
        ),
    ],
    environment={
        # Compte ADLS où le Gold est publié (PROD uniquement, voir src/utils/adls_sync.py) ; pas un secret :
        # l'authentification passe par l'identité managée de VM-2. Vide si la Variable Airflow n'existe pas.
        "ADLS_ACCOUNT_NAME": "{{ var.value.get('ADLS_ACCOUNT_NAME', '') }}",
    },
)


# ---------------------------------------------------------------------
# Datasets : signaux émis par un DAG quand ses données sont à jour, qui déclenchent d'autres DAGs
# ---------------------------------------------------------------------

# Mis à jour quand la dernière tâche (player_stats.silver_to_gold) d'un DAG stats réussit ;
# déclenche le DAG players_metadata, une fois le pipeline stats terminé.
STATS_PIPELINE_DONE = Dataset("rugby-data://stats_pipeline")

# Mis à jour quand le DAG teams a réécrit silver/teams/teams_rosters.json ;
# déclenche le DAG players_metadata pour recalculer la colonne team du Gold.
TEAMS_ROSTERS_DONE = Dataset("rugby-data://teams_rosters")


# ---------------------------------------------------------------------
# Préparation de l'image Docker sur VM-2
# ---------------------------------------------------------------------

def prepare_docker_image():
    client = docker.DockerClient(base_url=DOCKER_URL, use_ssh_client=True)

    try:
        client.images.pull(IMAGE_NAME, tag=IMAGE_TAG)

        print(f"Image récupérée : {IMAGE_REFERENCE}")

        # Retourne la référence complète.
        # Airflow la stocke automatiquement dans XCom.
        return IMAGE_REFERENCE

    finally:
        client.close()
