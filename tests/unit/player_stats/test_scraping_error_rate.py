import pytest

from src.player_stats.raw_to_bronze.run import check_scraping_error_rate
from src.player_stats.raw_to_bronze.scrap_player_stats import NoStatsForSeason


@pytest.mark.parametrize(("players", "failed"), [(0, 0), (100, 0), (100, 10), (9, 0)])
def test_rate_up_to_threshold_is_accepted(players, failed):
    check_scraping_error_rate(players, failed, 0.10, "erreur technique")


@pytest.mark.parametrize(("players", "failed"), [(100, 11), (10, 2), (5, 5)])
def test_rate_above_threshold_fails(players, failed):
    with pytest.raises(RuntimeError, match="en erreur technique, au-delà du seuil de 10%"):
        check_scraping_error_rate(players, failed, 0.10, "erreur technique")


def _run(tmp_path, monkeypatch, outcomes, matches=1):
    """outcomes : joueur -> "ok", "technique" ou "sans_stats" (10 joueurs, rejoués dans chaque match)."""
    from src.player_stats.raw_to_bronze import run as stats_run

    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    (tmp_path / "INT/context").mkdir(parents=True)
    (tmp_path / "INT/context/competitions_names.csv").write_text("all_rugby_name;rugbypass_name\ntop-14;TOP 14\n", encoding="utf-8")
    season_dir = tmp_path / "INT/data/silver/players_per_match/top-14/saison-2026-2027"
    match_folders = []
    for i in range(matches):
        match = season_dir / f"match-{i}"
        match.mkdir(parents=True)
        (match / "to_do.flag").touch()
        match_folders.append(match)

    players = [{"player_name": f"joueur-{i}", "team_name": "bordeaux", "player_url": "u"} for i in range(10)]

    def fake_scrap(player, *args):
        if outcomes.get(player) == "technique":
            raise RuntimeError("404")
        if outcomes.get(player) == "sans_stats":
            raise NoStatsForSeason("Aucune stat")

    error_file = []
    recovered = []
    monkeypatch.setattr(stats_run, "define_matches_to_process", lambda *args: match_folders)
    monkeypatch.setattr(stats_run, "define_players_to_process", lambda *args: players)
    monkeypatch.setattr(stats_run, "scrap_player_stats", fake_scrap)
    monkeypatch.setattr(stats_run, "write_error_file", lambda player, *args: error_file.append(player))
    monkeypatch.setattr(stats_run, "update_calendar", lambda *args: None)
    monkeypatch.setattr(stats_run, "recovering_run", lambda env: recovered.append(env))

    return stats_run, error_file, recovered


def test_one_technical_error_out_of_ten_is_accepted_and_sent_to_recovering(tmp_path, monkeypatch):
    stats_run, error_file, recovered = _run(tmp_path, monkeypatch, {"joueur-0": "technique"})

    stats_run.run("INT", "top-14", "2026-2027")

    assert error_file == ["joueur-0"]
    assert recovered == ["INT"]


def test_two_technical_errors_out_of_ten_fail_after_recovering(tmp_path, monkeypatch):
    stats_run, _, recovered = _run(tmp_path, monkeypatch, {"joueur-0": "technique", "joueur-1": "technique"})

    with pytest.raises(RuntimeError, match="2 joueurs sur 10 .* en erreur technique"):
        stats_run.run("INT", "top-14", "2026-2027")

    assert recovered == ["INT"]


def test_players_are_counted_once_even_if_present_in_several_matches(tmp_path, monkeypatch):
    stats_run, error_file, _ = _run(tmp_path, monkeypatch, {"joueur-0": "technique"}, matches=3)

    stats_run.run("INT", "top-14", "2026-2027")  # 1 joueur sur 10, pas 3 erreurs sur 30... ni 3 sur 10

    assert error_file == ["joueur-0"] * 3


def test_pages_without_stats_are_accepted_up_to_half_and_not_sent_to_recovering(tmp_path, monkeypatch):
    outcomes = {f"joueur-{i}": "sans_stats" for i in range(5)}
    stats_run, error_file, _ = _run(tmp_path, monkeypatch, outcomes)

    stats_run.run("INT", "top-14", "2026-2027")

    assert error_file == []


def test_most_pages_without_stats_means_rugbypass_changed(tmp_path, monkeypatch):
    outcomes = {f"joueur-{i}": "sans_stats" for i in range(6)}
    stats_run, _, _ = _run(tmp_path, monkeypatch, outcomes)

    with pytest.raises(RuntimeError, match="6 joueurs sur 10 .* en page sans stats, au-delà du seuil de 50%"):
        stats_run.run("INT", "top-14", "2026-2027")
