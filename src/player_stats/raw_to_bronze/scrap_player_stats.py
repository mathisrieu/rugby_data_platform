
# extraction script
# source -> bronze

import json
import logging
from pathlib import Path

from utils.scrapping_config import config_scrap

logger = logging.getLogger(__name__)


class NoStatsForSeason(RuntimeError):
    """Page lue correctement, mais sans stats pour cette compétition et cette saison.

    Cas normal pour une partie des joueurs (remplaçant non entré, joueur sans stats sur RugbyPass) :
    recovering ne peut rien y faire. Distinct d'une erreur technique (404, balise absente, URL vide...).
    """


def season_years(season: str) -> set[int]:
    """Saison projet "2026-2027" -> {2026, 2027}."""
    return {int(year) for year in season.split("-")}


def find_competition_stats(data_json: list, competition_name: str, season: str) -> dict | None:
    """Entrée de #app-comp-stats pour la compétition et la saison demandées.

    La saison est reconnue par ses années (season.years), pas par son libellé :
    RugbyPass est passé de "2026/2027" à "2026/27" en cours de saison.
    """
    expected_years = season_years(season)

    for item in data_json:
        competition = item.get("competition", {})
        item_years = {int(year) for year in competition.get("season", {}).get("years", {}).values()}

        if competition.get("name") == competition_name and item_years == expected_years:
            return item

    return None


def scrap_player_stats(player_name:str, team_name:str, player_url:str, competition:str, competition_name:str, season:str, BRONZE_PATH:Path):

    player_folder = BRONZE_PATH / "player_stats" / competition / season / team_name / player_name
    path_stats = player_folder / f"{player_name}_global_stats.json"


    soup = config_scrap(player_url)


    stats_element = soup.select_one("#app-comp-stats")

    if not stats_element:
        raise RuntimeError("La balise #app-comp-stats est introuvable sur la page.")

    # Retrieve raw text from <div> and convert it into a list of dicts
    try:
        data_json = json.loads(stats_element.get_text(strip=True))
    except json.JSONDecodeError:
        logger.exception("Erreur de décodage : Le flux HTML récupéré est incomplet ou mal formé.")
        raise

    stats_complet = find_competition_stats(data_json, competition_name, season)

    # Pas d'entrée pour cette compétition et cette saison : signalé (jamais un faux succès), compté à part par run.py
    if stats_complet is None:
        raise NoStatsForSeason(f"Aucune stat '{competition_name}' pour la saison {season} sur la page {player_url}")

    stats_complet["player_url"] = player_url

    # Dossier créé seulement quand il y a quelque chose à écrire (pas de dossier joueur vide en cas d'échec)
    player_folder.mkdir(parents=True, exist_ok=True)

    with open(path_stats, "w", encoding="utf-8") as f:
        json.dump(stats_complet, f, indent=4, ensure_ascii=False)

    flag_filepath = player_folder / f"{player_name}${team_name}${competition}${season}.flag"
    flag_filepath.touch()
