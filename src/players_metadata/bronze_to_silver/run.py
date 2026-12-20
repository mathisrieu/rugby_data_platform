import logging
from pathlib import Path

from src.config import load_config
from src.players_metadata.bronze_to_silver.transform import (
    load_rugbypass_mapping,
    transform_player_metadata,
)
from src.utils.logging import setup_logging


def run(ENV: str, competition: str | None = None, season: str | None = None) -> None:
    """Bronze -> Silver des métadonnées joueurs : traite chaque fiche HTML signalée par un fichier .flag.

    Les métadonnées d'un joueur ne dépendent ni de la compétition ni de la saison : ces arguments
    sont acceptés pour rester compatibles avec src.utils.project_task, mais ne sont pas utilisés.
    """

    # -------------- Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)

    logger.info("**** Launching pipeline ****")

    bronze_folder = config.BRONZE_PATH / "players_metadata"
    flags = sorted(bronze_folder.rglob("*.flag")) if bronze_folder.exists() else []
    logger.info(f"{len(flags)} joueur(s) à traiter dans {bronze_folder}")

    # correspondance AllRugby -> RugbyPass, chargée une seule fois pour tous les joueurs
    rugbypass_mapping = load_rugbypass_mapping(config.SILVER_PATH) if flags else {}
    logger.info(f"{len(rugbypass_mapping)} correspondance(s) AllRugby -> RugbyPass chargée(s)")

    nb_ok, nb_ko = 0, 0
    for flag_file in flags:
        html_file = flag_file.with_suffix(".html")
        player = flag_file.stem

        if not html_file.exists():
            logger.warning(f"Fichier HTML introuvable pour le flag {flag_file}, flag conservé")
            nb_ko += 1
            continue

        try:
            transform_player_metadata(html_file, config.SILVER_PATH, rugbypass_mapping)
        except Exception:  # noqa: BLE001
            # le flag est conservé : le joueur sera retraité au prochain lancement
            logger.exception(f"Erreur de transformation pour le joueur : {player}")
            nb_ko += 1
            continue

        flag_file.unlink()
        nb_ok += 1
        logger.info(f"Transformation OK pour le joueur : {player}")

    # au moins un joueur écrit en Silver : signale à silver_to_gold que le Parquet Gold est à reconstruire
    if nb_ok > 0:
        (config.SILVER_PATH / "players_metadata" / "to_gold.flag").touch()

    logger.info(f"**** Pipeline done : {nb_ok} OK, {nb_ko} en erreur ****")


#run("DEV")
