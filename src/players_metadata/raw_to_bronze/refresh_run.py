import logging
from pathlib import Path

from src.config import load_config
from src.players_metadata.raw_to_bronze.players_to_process import (
    list_lineup_players,
    scrap_players,
)
from src.utils.logging import setup_logging


def run(ENV: str, competition: str | None = None, season: str | None = None) -> None:
    """Raw -> Bronze : rafraîchissement annuel des métadonnées de TOUS les joueurs de la saison.

    Rescrappe chaque joueur apparu sur une feuille de match de la saison, toutes compétitions
    confondues (l'argument competition est accepté pour rester compatible avec
    src.utils.project_task, mais n'est pas utilisé : un joueur n'est ainsi scrappé qu'une fois,
    même s'il joue plusieurs compétitions). Le fichier Bronze est remplacé et un nouveau flag est
    déposé, pour que bronze_to_silver retraite le joueur.
    """
    if not season:
        raise ValueError("La saison est obligatoire pour le rafraîchissement des métadonnées joueurs")

    # -------------- Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)

    logger.info("**** Launching pipeline ****")

    players = list_lineup_players(config.SILVER_PATH, season)
    logger.info(f"{len(players)} joueur(s) à rafraîchir pour la saison {season} (toutes compétitions)")

    nb_ok, nb_ko = scrap_players(players, config.BRONZE_PATH)

    logger.info(f"**** Pipeline done : {nb_ok} OK, {nb_ko} en erreur ****")


#run("DEV", None, "2026-2027")
