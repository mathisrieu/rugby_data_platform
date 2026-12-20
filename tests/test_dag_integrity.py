"""Les DAGs doivent se charger sans erreur (c'est ce que fait le scheduler Airflow)."""

from pathlib import Path

import pytest
from airflow.models import DagBag

DAGS_FOLDER = Path(__file__).resolve().parents[1] / "airflow" / "dags"


@pytest.fixture(scope="module")
def dagbag() -> DagBag:
    return DagBag(dag_folder=str(DAGS_FOLDER), include_examples=False)


def test_dags_import_without_errors(dagbag: DagBag):
    errors = {
        Path(file).name: message.strip().splitlines()[-1]
        for file, message in dagbag.import_errors.items()
    }
    assert not errors, f"Erreurs d'import de DAG : {errors}"


def test_dags_are_found(dagbag: DagBag):
    assert dagbag.dags, f"Aucun DAG trouvé dans {DAGS_FOLDER}"


def test_every_dag_has_tasks(dagbag: DagBag):
    empty = [dag_id for dag_id, dag in dagbag.dags.items() if not dag.tasks]
    assert not empty, f"DAGs sans tâche : {empty}"


def test_statistics_dag_exists_for_each_configured_competition_season(dagbag: DagBag):
    expected_dag_ids = {
        f"stats_{competition}_2026-2027"
        for competition in (
            "top-14",
            "pro-d2",
            "premiership",
            "champions-cup",
            "challenge-cup",
            "urc",
        )
    }

    assert expected_dag_ids <= set(dagbag.dag_ids)
    assert "player-stats-pipeline" not in dagbag.dag_ids



def test_statistics_dags_share_pipeline_and_use_their_own_parameters(dagbag: DagBag):
    dag = dagbag.dags["stats_top-14_2026-2027"]
    assert dag is not None
    assert len(dag.tasks) == 10

    task = dag.get_task("calendar.raw_to_bronze")

    assert task.command == [
        "python",
        "-m",
        "src.utils.project_task",
        "src.match_calendar.raw_to_bronze.run",
        "{{ var.value.ENV }}",
        "top-14",
        "2026-2027",
    ]



def test_statistics_dag_dependencies_are_visible_in_each_dag(dagbag: DagBag):
    dag = dagbag.dags["stats_top-14_2026-2027"]
    assert dag is not None

    assert dag.get_task("calendar.raw_to_bronze").downstream_task_ids == {
        "calendar.bronze_to_silver"
    }
    assert dag.get_task("calendar.bronze_to_silver").downstream_task_ids == {
        "calendar.silver_to_gold"
    }
    assert dag.get_task("calendar.silver_to_gold").downstream_task_ids == {
        "players_per_match.raw_to_bronze"
    }
    assert dag.get_task("players_per_match.silver_to_gold").downstream_task_ids == {
        "player_stats.raw_to_bronze"
    }


# URI déclarée dans les DAGs, telle que normalisée par Airflow (ajout du "/" final)
STATS_PIPELINE_DONE_URI = "rugby-data://stats_pipeline/"
TEAMS_ROSTERS_DONE_URI = "rugby-data://teams_rosters/"


def test_statistics_dag_emits_dataset_only_at_the_end(dagbag: DagBag):
    dag = dagbag.dags["stats_top-14_2026-2027"]

    emitting_tasks = {task.task_id for task in dag.tasks if task.outlets}
    assert emitting_tasks == {"player_stats.silver_to_gold"}
    assert [outlet.uri for outlet in dag.get_task("player_stats.silver_to_gold").outlets] == [
        STATS_PIPELINE_DONE_URI
    ]


@pytest.mark.parametrize(
    ("dag_id", "raw_to_bronze_module"),
    [
        ("players_metadata", "src.players_metadata.raw_to_bronze.run"),
        ("players_metadata_refresh", "src.players_metadata.raw_to_bronze.refresh_run"),
    ],
)
def test_players_metadata_dags_chain_their_steps(dagbag: DagBag, dag_id: str, raw_to_bronze_module: str):
    dag = dagbag.dags[dag_id]
    assert len(dag.tasks) == 4

    assert dag.get_task("prepare_docker_image").downstream_task_ids == {"raw_to_bronze"}
    assert dag.get_task("raw_to_bronze").downstream_task_ids == {"bronze_to_silver"}
    assert dag.get_task("bronze_to_silver").downstream_task_ids == {"silver_to_gold"}

    assert dag.get_task("raw_to_bronze").command == [
        "python",
        "-m",
        "src.utils.project_task",
        raw_to_bronze_module,
        "{{ var.value.ENV }}",
        "all",
        "2026-2027",
    ]
    assert dag.get_task("silver_to_gold").command[3] == "src.players_metadata.silver_to_gold.run"


def test_players_metadata_dag_is_triggered_by_statistics_pipeline_or_teams_rosters(dagbag: DagBag):
    from airflow.datasets import DatasetAny

    condition = dagbag.dags["players_metadata"].timetable.dataset_condition
    # l'un OU l'autre suffit (une liste attendrait que les deux Datasets soient mis à jour)
    assert isinstance(condition, DatasetAny)
    assert {uri for uri, _ in condition.iter_datasets()} == {STATS_PIPELINE_DONE_URI, TEAMS_ROSTERS_DONE_URI}

    # le rafraîchissement annuel est lancé manuellement
    assert dagbag.dags["players_metadata_refresh"].schedule_interval is None


def test_teams_dag_chains_its_steps_and_emits_dataset_at_the_end(dagbag: DagBag):
    dag = dagbag.dags["teams"]
    assert len(dag.tasks) == 3
    assert dag.schedule_interval is None  # lancé manuellement

    assert dag.get_task("prepare_docker_image").downstream_task_ids == {"raw_to_bronze"}
    assert dag.get_task("raw_to_bronze").downstream_task_ids == {"bronze_to_silver"}

    assert dag.get_task("raw_to_bronze").command == [
        "python",
        "-m",
        "src.utils.project_task",
        "src.teams.raw_to_bronze.run",
        "{{ var.value.ENV }}",
        "all",
        "all",
    ]

    emitting_tasks = {task.task_id for task in dag.tasks if task.outlets}
    assert emitting_tasks == {"bronze_to_silver"}
    assert [outlet.uri for outlet in dag.get_task("bronze_to_silver").outlets] == [TEAMS_ROSTERS_DONE_URI]
