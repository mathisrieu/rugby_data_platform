import logging
from pathlib import Path

from src.config import load_config
from src.teams.bronze_to_silver.write_teams_rosters import write_teams_rosters_file
from src.utils.logging import setup_logging


def run(ENV: str, competition: str | None = None, season: str | None = None) -> None :
    # competition et season : passés par project_task, inutilisés (les effectifs ne dépendent que de l'équipe)

    # -------------- Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)

    logger.info("*** Lauching pipeline ***")


    # generate the team rosters file
    write_teams_rosters_file(config.BRONZE_PATH, config.SILVER_PATH)

    # La colonne team du Gold players_metadata vient des effectifs : on demande sa reconstruction,
    # même sans nouveau joueur (voir src/players_metadata/silver_to_gold/run.py)
    to_gold_flag = config.SILVER_PATH / "players_metadata" / "to_gold.flag"
    to_gold_flag.parent.mkdir(parents=True, exist_ok=True)
    to_gold_flag.touch()
    logger.info(f"Flag de reconstruction du Gold players_metadata déposé : {to_gold_flag}")



#run("INT")