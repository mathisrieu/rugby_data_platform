# extraction script
# source (AllRugby) -> bronze : fragment HTML brut de la fiche joueur

import logging
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from src.players_metadata.ids import allrugby_player_id
from utils.scrapping_config import config_scrap

logger = logging.getLogger(__name__)


def scrap_player_metadata(player_url: str, BRONZE_PATH: Path) -> Path:
    """Télécharge la fiche AllRugby d'un joueur et conserve en Bronze le fragment HTML utile, sans le parser.

    Fichiers écrits dans <BRONZE_PATH>/players_metadata/<allrugby_player_id>/ :
    - <allrugby_player_id>.html : titre, bloc #bio (photo, bio, nationalités) et bloc des postes occupés, tels que servis par le site
    - <allrugby_player_id>.flag : signale à l'étape bronze_to_silver que le fichier est à traiter
    """
    soup = config_scrap(player_url)

    h1 = soup.select_one("#container h1")
    bio = soup.select_one("#bio")
    if h1 is None or bio is None:
        raise RuntimeError(f"Fiche joueur AllRugby non reconnue (h1 ou #bio introuvable) : {player_url}")

    positions_title = soup.find("b", string=lambda s: s and "Positions occupées" in s)
    positions_block = positions_title.find_parent("div") if positions_title else None

    player_id = allrugby_player_id(player_url)
    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    fragment = "\n".join(str(tag) for tag in (h1, bio, positions_block) if tag is not None)
    html = (
        "<!DOCTYPE html>\n<html>\n<head>\n"
        '<meta charset="utf-8">\n'
        f'<meta name="source-url" content="{escape(player_url)}">\n'
        f'<meta name="scraped-at" content="{scraped_at}">\n'
        f"</head>\n<body>\n{fragment}\n</body>\n</html>\n"
    )

    player_folder = Path(BRONZE_PATH) / "players_metadata" / player_id
    player_folder.mkdir(parents=True, exist_ok=True)

    html_path = player_folder / f"{player_id}.html"
    html_path.write_text(html, encoding="utf-8")
    (player_folder / f"{player_id}.flag").touch()

    logger.info("Fiche HTML de %s écrite dans %s", player_id, html_path)
    return html_path


#scrap_player_metadata("https://www.allrugby.com/joueurs/dany-priso-2557.html", Path("/Volumes/rugby_data/DEV/data/bronze"))
