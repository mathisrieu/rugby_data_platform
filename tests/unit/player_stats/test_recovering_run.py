from src.player_stats.raw_to_bronze import recovering_run as recovering


def test_recovering_without_error_file_does_nothing(tmp_path, monkeypatch):
    """Aucune erreur de scraping = pas de scrapping_errors.csv : cas normal, pas un échec."""
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))

    def must_not_be_called(*args):
        raise AssertionError("resolve_scrapping_errors ne doit pas être appelé")

    monkeypatch.setattr(recovering, "resolve_scrapping_errors", must_not_be_called)

    recovering.recovering_run("INT")
