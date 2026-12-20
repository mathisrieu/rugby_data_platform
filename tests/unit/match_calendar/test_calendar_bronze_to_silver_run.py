import pytest

from src.match_calendar.bronze_to_silver import run as calendar_run


def test_run_fails_when_match_selection_fails(tmp_path, monkeypatch):
    """Une erreur ne doit plus être convertie en "No match to add" (tâche verte)."""
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))

    def failing_define_match_to_load(*args):
        raise OSError("partage indisponible")

    monkeypatch.setattr(calendar_run, "define_match_to_load", failing_define_match_to_load)

    with pytest.raises(OSError, match="partage indisponible"):
        calendar_run.run("INT", "top-14", "2026-2027")


def test_run_creates_tmp_folder_on_a_new_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    seen = {}

    def fake_define_match_to_load(bronze, silver, match_to_add_filepath, competition, season):
        seen["tmp_exists"] = match_to_add_filepath.parent.is_dir()

    monkeypatch.setattr(calendar_run, "define_match_to_load", fake_define_match_to_load)

    with pytest.raises(SystemExit):  # aucun match à ajouter : sortie normale
        calendar_run.run("INT", "top-14", "2026-2027")

    assert seen == {"tmp_exists": True}
