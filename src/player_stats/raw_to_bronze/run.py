#from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path

import pandas as pd

from src.config import load_config
from src.player_stats.raw_to_bronze.error_handling import write_error_file
from src.player_stats.raw_to_bronze.processing import (
    define_matches_to_process,
    define_players_to_process,
    update_calendar,
)
from src.player_stats.raw_to_bronze.recovering_run import recovering_run
from src.player_stats.raw_to_bronze.scrap_player_stats import (
    NoStatsForSeason,
    scrap_player_stats,
)
from src.utils.logging import setup_logging

# Seuils d'échec de la tâche, en part des joueurs distincts scrappés :
# - erreurs techniques (404, balise absente, URL vide, réseau) : au-delà de 10 %, problème d'accès au site ;
# - pages sans stats pour la compétition et la saison : environ 13 % en temps normal (remplaçants non entrés,
#   joueurs sans stats sur RugbyPass) ; au-delà de 50 %, changement probable du format de RugbyPass.
MAX_TECHNICAL_ERROR_RATE = 0.10
MAX_NO_STATS_RATE = 0.50


def check_scraping_error_rate(players: int, failed: int, max_rate: float, kind: str) -> None:
    if players and failed / players > max_rate:
        raise RuntimeError(
            f"{failed} joueurs sur {players} ({failed / players:.0%}) en {kind}, au-delà du seuil de {max_rate:.0%} : "
            "changement probable de RugbyPass. Voir les logs et ERRORS_PATH."
        )


def run(ENV:str, competition:str, season:str) -> None:

    # Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)


    logger.info("**** Launching pipeline ****")

    try:
        matches_to_process = define_matches_to_process(
            config.SILVER_PATH,
            competition,
            season,
        )
        logger.info(f"Matches to process : {matches_to_process}")
    except Exception :
        logger.exception("Error during function 'define_matches_to_process' ")
        raise


    # Ensembles de (joueur, équipe) : un joueur présent dans plusieurs matchs ne compte qu'une fois
    scraped_players, technical_errors, no_stats = set(), set(), set()

    for match in matches_to_process:
        
        match_folder = Path(match).name

        players_to_process = define_players_to_process(match, config.SILVER_PATH)

        for player_record in players_to_process:

            player = player_record["player_name"]
            team_name = player_record["team_name"]
            player_url = player_record["player_url"]


            # scrapping player stats
            df = pd.read_csv(config.CONTEXT_PATH / "competitions_names.csv", delimiter=';')
            df = df["rugbypass_name"][df["all_rugby_name"]==competition]
            competition_name = str(df.iloc[0])


            scraped_players.add((player, team_name))

            try:
                scrap_player_stats(player, team_name, player_url, competition, competition_name, season, config.BRONZE_PATH)
                logger.info(f"Scrapping success for player : {player}")

            except NoStatsForSeason as error:
                # Pas d'écriture dans ERRORS_PATH : recovering ne peut rien y faire (l'URL est bonne)
                logger.warning(f"No stats for player : {player}. {error}")
                no_stats.add((player, team_name))

            except Exception as error: # noqa: BLE001
                logger.error(f"Scrapping error for player : {player}. Error : {error}")
                technical_errors.add((player, team_name))
                write_error_file(player, team_name, player_url, competition, competition_name, season, error, config.ERRORS_PATH)


        # delete flag file from the match folder
        Path(f"{match}/to_do.flag").unlink()


        update_calendar(config.SILVER_PATH, match_folder, competition, season)


    recovering_run(ENV)

    # Vérifié après recovering : les flags et le calendrier des joueurs réussis sont déjà à jour
    logger.info(
        f"Scraping : {len(scraped_players)} joueurs, {len(technical_errors)} en erreur technique, "
        f"{len(no_stats)} sans stats pour {competition} {season}"
    )
    check_scraping_error_rate(len(scraped_players), len(technical_errors), MAX_TECHNICAL_ERROR_RATE, "erreur technique")
    check_scraping_error_rate(len(scraped_players), len(no_stats), MAX_NO_STATS_RATE, "page sans stats")


    logger.info("**** Pipeline done ****")



#run("INT", "top-14", "2026-2027")

