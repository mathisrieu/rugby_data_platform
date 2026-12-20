import json

import pytest

from src.players_per_match.bronze_to_silver import run as ppm_run
from src.players_per_match.bronze_to_silver.transform_players_per_match import (
    transform_players_per_match,
)

SEASON_DIR = "players_per_match/top-14/saison-2026-2027"


def _bronze_match(bronze_path, match_name):
    match_folder = bronze_path / SEASON_DIR / match_name
    match_folder.mkdir(parents=True)
    players = [{"name": "Damian PENAUD", "url": "https://www.allrugby.com/joueurs/damian-penaud-1234.html"}]
    (match_folder / "bordeaux.json").write_text(json.dumps(players), encoding="utf-8")
    (match_folder / "to_do.flag").touch()
    return match_folder


def test_transform_writes_silver_flag_only_after_success(tmp_path):
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    match_folder = _bronze_match(bronze, "bordeaux-toulouse")
    (silver / "teams").mkdir(parents=True)
    roster = [{"team": "bordeaux", "players": [{
        "player_name": "damian-penaud",
        "player_url": "https://www.rugbypass.com/players/damian-penaud/",
    }]}]
    (silver / "teams/teams_rosters.json").write_text(json.dumps(roster), encoding="utf-8")

    transform_players_per_match(match_folder, bronze, silver)

    silver_match = silver / SEASON_DIR / "bordeaux-toulouse"
    assert (silver_match / "to_do.flag").is_file()
    [player] = json.loads((silver_match / "bordeaux.json").read_text(encoding="utf-8"))
    assert player["rugbypass_player_id"] == "damian-penaud"
    assert player["rugbypass_player_url"] == "https://www.rugbypass.com/players/damian-penaud/"


def test_transform_without_rosters_fails_and_leaves_no_silver_flag(tmp_path):
    """Sans effectifs (DAG teams jamais lancé), aucun match vide ne doit être signalé à player_stats."""
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    match_folder = _bronze_match(bronze, "bordeaux-toulouse")

    with pytest.raises(Exception):  # noqa: B017
        transform_players_per_match(match_folder, bronze, silver)

    assert not (silver / SEASON_DIR / "bordeaux-toulouse" / "to_do.flag").exists()


def test_run_processes_other_matches_then_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    bronze = tmp_path / "INT" / "data" / "bronze"
    ok_match = _bronze_match(bronze, "bordeaux-toulouse")
    ko_match = _bronze_match(bronze, "castres-vannes")

    def fake_transform(match_folder, *args):
        if match_folder.name == "castres-vannes":
            raise ValueError("effectifs absents")

    monkeypatch.setattr(ppm_run, "transform_players_per_match", fake_transform)

    with pytest.raises(RuntimeError, match="castres-vannes"):
        ppm_run.run("INT", "top-14", "2026-2027")

    assert not (ok_match / "to_do.flag").exists()  # traité
    assert (ko_match / "to_do.flag").exists()      # sera retraité au prochain passage


def _roster(silver, teams):
    (silver / "teams").mkdir(parents=True, exist_ok=True)
    roster = [{"team": team, "players": [{
        "player_name": "damian-penaud",
        "player_url": "https://www.rugbypass.com/players/damian-penaud/",
    }]} for team in teams]
    (silver / "teams/teams_rosters.json").write_text(json.dumps(roster), encoding="utf-8")


def _bronze_team_file(match_folder, team):
    players = [{"name": "Damian PENAUD", "url": "https://www.allrugby.com/joueurs/damian-penaud-1234.html"}]
    (match_folder / f"{team}.json").write_text(json.dumps(players), encoding="utf-8")


def test_transform_uses_alias_to_find_rugbypass_team(tmp_path):
    """AllRugby "paris" = RugbyPass "stade-francais" ; le fichier Silver garde le libellé AllRugby."""
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    match_folder = _bronze_match(bronze, "bordeaux-paris")
    _bronze_team_file(match_folder, "paris")
    _roster(silver, ["bordeaux", "stade-francais"])

    transform_players_per_match(match_folder, bronze, silver, {"paris": "stade-francais"})

    silver_match = silver / SEASON_DIR / "bordeaux-paris"
    assert (silver_match / "to_do.flag").is_file()
    [player] = json.loads((silver_match / "paris.json").read_text(encoding="utf-8"))
    assert player["rugbypass_player_url"] == "https://www.rugbypass.com/players/damian-penaud/"


def test_transform_fails_before_writing_when_a_team_is_missing_from_rosters(tmp_path):
    """Mode strict : une équipe inconnue fait échouer le match, sans rien écrire (pas même l'autre équipe)."""
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    match_folder = _bronze_match(bronze, "bordeaux-paris")
    _bronze_team_file(match_folder, "paris")
    _roster(silver, ["bordeaux", "stade-francais"])

    with pytest.raises(ValueError, match="'paris': 'paris'"):
        transform_players_per_match(match_folder, bronze, silver, {})

    assert not (silver / SEASON_DIR / "bordeaux-paris").exists()


def test_transform_without_rosters_asks_to_run_teams_dag(tmp_path):
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    match_folder = _bronze_match(bronze, "bordeaux-toulouse")

    with pytest.raises(FileNotFoundError, match="DAG teams"):
        transform_players_per_match(match_folder, bronze, silver)
