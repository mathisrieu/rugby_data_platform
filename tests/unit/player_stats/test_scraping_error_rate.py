import pytest

from src.player_stats.raw_to_bronze.run import check_scraping_error_rate


@pytest.mark.parametrize(("attempts", "errors"), [(0, 0), (100, 0), (100, 10), (9, 0)])
def test_error_rate_up_to_ten_percent_is_accepted(attempts, errors):
    check_scraping_error_rate(attempts, errors)


@pytest.mark.parametrize(("attempts", "errors"), [(100, 11), (10, 2), (5, 5)])
def test_error_rate_above_ten_percent_fails(attempts, errors):
    with pytest.raises(RuntimeError, match="au-delà du seuil de 10%"):
        check_scraping_error_rate(attempts, errors)


def _run_with_failures(tmp_path, monkeypatch, failing_players):
    from src.player_stats.raw_to_bronze import run as stats_run

    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    (tmp_path / "INT/context").mkdir(parents=True)
    (tmp_path / "INT/context/competitions_names.csv").write_text("all_rugby_name;rugbypass_name\ntop-14;TOP 14\n", encoding="utf-8")
    match = tmp_path / "INT/data/silver/players_per_match/top-14/saison-2026-2027/bordeaux-toulouse"
    match.mkdir(parents=True)
    (match / "to_do.flag").touch()

    players = [{"player_name": f"joueur-{i}", "team_name": "bordeaux", "player_url": "u"} for i in range(10)]

    def fake_scrap(player, *args):
        if player in failing_players:
            raise RuntimeError("Aucune stat")

    monkeypatch.setattr(stats_run, "define_matches_to_process", lambda *args: [match])
    monkeypatch.setattr(stats_run, "define_players_to_process", lambda *args: players)
    monkeypatch.setattr(stats_run, "scrap_player_stats", fake_scrap)
    monkeypatch.setattr(stats_run, "write_error_file", lambda *args: None)
    monkeypatch.setattr(stats_run, "update_calendar", lambda *args: None)
    recovered = []
    monkeypatch.setattr(stats_run, "recovering_run", lambda env: recovered.append(env))

    return stats_run, recovered


def test_run_accepts_one_failure_out_of_ten(tmp_path, monkeypatch):
    stats_run, recovered = _run_with_failures(tmp_path, monkeypatch, {"joueur-0"})

    stats_run.run("INT", "top-14", "2026-2027")

    assert recovered == ["INT"]


def test_run_fails_above_threshold_after_recovering(tmp_path, monkeypatch):
    stats_run, recovered = _run_with_failures(tmp_path, monkeypatch, {"joueur-0", "joueur-1"})

    with pytest.raises(RuntimeError, match="2 erreurs de scraping sur 10 joueurs"):
        stats_run.run("INT", "top-14", "2026-2027")

    assert recovered == ["INT"]  # recovering a quand même tourné
