import copy
import html
import json
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from src.player_stats.bronze_to_silver.transform import clean_json
from src.player_stats.raw_to_bronze import scrap_player_stats as scraper
from src.player_stats.raw_to_bronze.scrap_player_stats import (
    NoStatsForSeason,
    find_competition_stats,
)

# Extrait réel de #app-comp-stats (RugbyPass, décembre 2026) : libellés de saison au format "2026/27"
FIXTURE = Path(__file__).parents[2] / "fixtures/rugbypass/app_comp_stats_2026-12.json"
URL = "https://www.rugbypass.com/players/antoine-dupont/"


@pytest.fixture
def comp_stats():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _fake_page(monkeypatch, payload):
    page = f'<div id="app-comp-stats">{html.escape(json.dumps(payload))}</div>'
    monkeypatch.setattr(scraper, "config_scrap", lambda url: BeautifulSoup(page, "html.parser"))


def test_season_is_found_with_new_label_format(comp_stats):
    item = find_competition_stats(comp_stats, "TOP 14", "2026-2027")

    assert item["competition"]["season"]["label"] == "2026/27"


def test_season_is_found_with_old_label_format(comp_stats):
    old = copy.deepcopy(comp_stats)
    old[0]["competition"]["season"]["label"] = "2026/2027"

    assert find_competition_stats(old, "TOP 14", "2026-2027") is old[0]


@pytest.mark.parametrize(("competition_name", "season"), [("TOP 14", "2024-2025"), ("Gallagher Premiership", "2026-2027")])
def test_no_entry_for_other_competition_or_season(comp_stats, competition_name, season):
    assert find_competition_stats(comp_stats, competition_name, season) is None


def test_scrap_writes_stats_and_flag(tmp_path, monkeypatch, comp_stats):
    _fake_page(monkeypatch, comp_stats)

    scraper.scrap_player_stats("antoine-dupont", "toulouse", URL, "top-14", "TOP 14", "2026-2027", tmp_path)

    folder = tmp_path / "player_stats/top-14/2026-2027/toulouse/antoine-dupont"
    data = json.loads((folder / "antoine-dupont_global_stats.json").read_text(encoding="utf-8"))
    assert data["competition"]["name"] == "TOP 14"
    assert data["player_url"] == URL
    assert (folder / "antoine-dupont$toulouse$top-14$2026-2027.flag").is_file()


def test_scrap_without_matching_season_fails_and_writes_nothing(tmp_path, monkeypatch, comp_stats):
    """Avant : aucun fichier, aucune erreur, et "Scrapping success" dans les logs."""
    _fake_page(monkeypatch, comp_stats)

    with pytest.raises(NoStatsForSeason, match="Aucune stat .TOP 14. pour la saison 2027-2028"):
        scraper.scrap_player_stats("antoine-dupont", "toulouse", URL, "top-14", "TOP 14", "2027-2028", tmp_path)

    assert not (tmp_path / "player_stats").exists()


def test_silver_season_keeps_the_same_format_whatever_the_label(tmp_path, comp_stats):
    bronze, silver = tmp_path / "bronze", tmp_path / "silver"
    bronze_file = bronze / "player_stats/top-14/2026-2027/toulouse/antoine-dupont/antoine-dupont_global_stats.json"
    bronze_file.parent.mkdir(parents=True)
    (silver / bronze_file.parent.relative_to(bronze)).mkdir(parents=True)
    bronze_file.write_text(json.dumps(comp_stats[0]), encoding="utf-8")

    clean_json(bronze_file, bronze, silver)

    data = json.loads((silver / bronze_file.relative_to(bronze)).read_text(encoding="utf-8"))
    assert data["competition"]["season"] == "2026/2027"
    assert data["team_id"] == 4188
