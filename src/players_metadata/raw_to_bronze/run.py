import logging
from pathlib import Path

from src.config import load_config
from src.players_metadata.raw_to_bronze.players_to_process import (
    is_already_scraped,
    list_lineup_players,
    scrap_players,
)
from src.utils.logging import setup_logging


def run(ENV: str, competition: str, season: str) -> None:
    """Raw -> Bronze des métadonnées des NOUVEAUX joueurs.

    Parcourt les feuilles de match (Silver) de la compétition et de la saison, et scrappe uniquement
    les joueurs qui n'ont encore jamais été scrappés. Avec competition="all", toutes les compétitions
    de la saison sont parcourues. Le rafraîchissement annuel de tous les joueurs est fait par refresh_run.py.
    """

    # -------------- Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)

    logger.info("**** Launching pipeline ****")

    lineup_players = list_lineup_players(config.SILVER_PATH, season, None if competition == "all" else competition)
    new_players = [url for url in lineup_players if not is_already_scraped(config.BRONZE_PATH, url)]
    logger.info(
        f"{len(lineup_players)} joueur(s) sur les feuilles de match {competition} {season}, "
        f"dont {len(new_players)} nouveau(x) à scrapper"
    )

    nb_ok, nb_ko = scrap_players(new_players, config.BRONZE_PATH)

    logger.info(f"**** Pipeline done : {nb_ok} OK, {nb_ko} en erreur ****")


#run("DEV", "top-14", "2026-2027")
