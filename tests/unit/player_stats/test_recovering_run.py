from src.player_stats.raw_to_bronze import recovering_run as recovering


def test_recovering_without_error_file_does_nothing(tmp_path, monkeypatch):
    """Aucune erreur de scraping = pas de scrapping_errors.csv : cas normal, pas un échec."""
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))

    def must_not_be_called(*args):
        raise AssertionError("resolve_scrapping_errors ne doit pas être appelé")

    monkeypatch.setattr(recovering, "resolve_scrapping_errors", must_not_be_called)

    recovering.recovering_run("INT")


def test_recovering_uses_aliases_and_never_reuses_previous_player_url(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    root = tmp_path / "INT"
    (root / "context").mkdir(parents=True)
    (root / "context/team_aliases.csv").write_text("allrugby_label;rugbypass_team\nparis;stade-francais\n", encoding="utf-8")
    (root / "errors").mkdir()
    (root / "errors/scrapping_errors.csv").write_text(
        "player_name,team_name,player_url,competition,competition_name,season,error\n"
        "joris-segonds,paris,,top-14,top-14,2026-2027,timeout\n"
        "inconnu,paris,,top-14,top-14,2026-2027,timeout\n",
        encoding="utf-8",
    )
    (root / "data/silver/teams").mkdir(parents=True)
    roster = [{"team": "stade-francais", "players": [
        {"player_name": "joris-segonds", "player_url": "https://www.rugbypass.com/players/joris-segonds/"},
    ]}]
    (root / "data/silver/teams/teams_rosters.json").write_text(json.dumps(roster), encoding="utf-8")

    seen_aliases, scraped = [], {}
    monkeypatch.setattr(recovering, "resolve_scrapping_errors", lambda errors, silver, aliases: seen_aliases.append(aliases))
    monkeypatch.setattr(
        recovering, "scrap_player_stats",
        lambda player_name, team_name, player_url, *args: scraped.__setitem__(player_name, player_url),
    )

    recovering.recovering_run("INT")

    assert seen_aliases == [{"paris": "stade-francais"}]
    assert scraped == {
        "joris-segonds": "https://www.rugbypass.com/players/joris-segonds/",
        "inconnu": None,  # avant : héritait de l'URL de joris-segonds
    }
