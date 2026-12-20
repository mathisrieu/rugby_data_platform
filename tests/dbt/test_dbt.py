import shutil
import subprocess

import pytest


def test_dbt_project_exposes_expected_gold_models():
    """Ensure the expected Gold models are the only discovered models."""
    if shutil.which("dbt") is None:
        pytest.skip("dbt is not installed in this environment")

    result = subprocess.run(
        [
            "dbt",
            "ls",
            "--project-dir",
            ".",
            "--profiles-dir",
            "dbt",
            "--resource-type",
            "model",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    models = {
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip().startswith("rugby_data.")
    }

    assert models == {
        "rugby_data.gold.dbt-competition-stats",
        "rugby_data.gold.players_metadata",
    }