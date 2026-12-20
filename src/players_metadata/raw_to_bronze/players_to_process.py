import json
import logging
import time
from pathlib import Path

from src.players_metadata.ids import allrugby_player_id, allrugby_player_url
from src.players_metadata.raw_to_bronze.scrap_player_metadata import (
    scrap_player_metadata,
)

logger = logging.getLogger(__name__)

# pause entre deux requêtes AllRugby, pour ne pas surcharger le site (et limiter le risque d'être identifié comme scraper)
SLEEP_BETWEEN_REQUESTS = 1.5


def list_lineup_players(SILVER_PATH: Path, season: str, competition: str | None = None) -> list[str]:
    """URLs AllRugby (absolues, sans doublon) des joueurs apparus sur une feuille de match.

    Source : silver/players_per_match/<competition>/saison-<season>/<match>/<équipe>.json.
    Sans compétition, toutes les compétitions de la saison sont parcourues.
    """
    lineups_root = Path(SILVER_PATH) / "players_per_match"
    pattern = f"{competition or '*'}/saison-{season}/*/*.json"

    urls = set()
    for lineup_file in lineups_root.glob(pattern):
        with open(lineup_file, encoding="utf-8") as f:
            for player in json.load(f):
                url = player.get("url")
                if url and "/joueurs/" in url:
                    urls.add(allrugby_player_url(url))

    return sorted(urls)


def is_already_scraped(BRONZE_PATH: Path, player_url: str) -> bool:
    player_id = allrugby_player_id(player_url)
    return (Path(BRONZE_PATH) / "players_metadata" / player_id / f"{player_id}.html").is_file()


def scrap_players(player_urls: list[str], BRONZE_PATH: Path) -> tuple[int, int]:
    """Scrappe chaque joueur de la liste vers la zone Bronze. Retourne (nb OK, nb en erreur).

    Une erreur sur un joueur est loggée sans arrêter la boucle : un nouveau joueur en échec
    n'ayant pas de fichier Bronze, il sera repris automatiquement au prochain lancement.
    """
    nb_ok, nb_ko = 0, 0
    for index, player_url in enumerate(player_urls):
        if index > 0:
            time.sleep(SLEEP_BETWEEN_REQUESTS)
        try:
            scrap_player_metadata(player_url, BRONZE_PATH)
            nb_ok += 1
        except Exception:  # noqa: BLE001
            logger.exception(f"Erreur de scraping pour le joueur : {player_url}")
            nb_ko += 1
    return nb_ok, nb_ko
