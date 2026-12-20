import logging
from pathlib import Path

from src.config import load_config
from src.utils.adls_sync import sync_gold_to_adls
from src.utils.dbt_run import dbt_run
from src.utils.logging import setup_logging


def run(ENV: str, competition: str | None = None, season: str | None = None) -> None:
    """Silver -> Gold des métadonnées joueurs : agrège tous les JSON Silver dans un Parquet unique
    (gold/players_metadata/players_metadata.parquet), via le modèle dbt players_metadata.

    Le Parquet n'est reconstruit que si bronze_to_silver a écrit au moins un joueur depuis le dernier
    passage (fichier silver/players_metadata/to_gold.flag) : sinon, rien n'a changé et dbt n'est pas lancé.

    Le Gold est ensuite publié sur ADLS (PROD uniquement), à chaque passage, même sans dbt : la synchronisation
    est idempotente et rattrape ainsi une publication qui aurait échoué après un dbt réussi.

    Le référentiel couvre tous les joueurs : competition et season sont acceptés pour rester
    compatibles avec src.utils.project_task, mais ne sont pas utilisés.
    """

    # -------------- Load environment values ----------------------
    env = ENV if len(ENV) > 1 else "DEV"
    config = load_config(env)

    # -------------- Logging configuration ----------------------
    setup_logging(config.LOGS_PATH, Path(__file__).parent)
    logger = logging.getLogger(__name__)

    logger.info("**** Launching pipeline ****")

    to_gold_flag = config.SILVER_PATH / "players_metadata" / "to_gold.flag"
    if to_gold_flag.is_file():
        build_gold(config, to_gold_flag, logger)
    else:
        logger.info("Aucun joueur nouveau ou mis à jour en Silver : Parquet Gold inchangé, dbt non lancé")

    sync_gold_to_adls(config, env, "players_metadata")

    logger.info("**** Pipeline done ****")


def build_gold(config, to_gold_flag: Path, logger: logging.Logger) -> None:
    Path(config.GOLD_PATH / "players_metadata").mkdir(parents=True, exist_ok=True)

    dbt_model = "players_metadata"
    dbt_vars = {
        "SILVER_PATH": str(config.SILVER_PATH),
        "GOLD_PATH": str(config.GOLD_PATH),
    }

    try:
        dbt_run(dbt_model, dbt_vars)
        logger.info("dbt run OK pour le modèle players_metadata")
        # supprimé seulement après succès : en cas d'erreur dbt, le flag reste et Gold sera relancé au prochain passage
        to_gold_flag.unlink()

    except Exception:
        logger.exception("dbt run en erreur pour le modèle players_metadata")
        raise


#run("DEV")
