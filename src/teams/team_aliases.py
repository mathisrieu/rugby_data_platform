"""Correspondance entre les libellés d'équipe AllRugby et les slugs d'équipe RugbyPass.

Les feuilles de match (AllRugby) nomment une équipe d'après le libellé affiché dans le calendrier
(ex : "paris", "cardiff", "northamtp."), alors que les effectifs (RugbyPass) utilisent le slug de l'URL
de l'équipe (ex : "stade-francais", "cardiff-blues", "northampton").

context/team_aliases.csv (séparateur ";", colonnes allrugby_label;rugbypass_team) ne liste que les écarts :
un libellé absent du fichier est utilisé tel quel. Plusieurs libellés peuvent pointer vers la même équipe.
"""

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

TEAM_ALIASES_FILENAME = "team_aliases.csv"
COLUMNS = ["allrugby_label", "rugbypass_team"]


def load_team_aliases(context_path: Path) -> dict[str, str]:
    aliases_path = Path(context_path) / TEAM_ALIASES_FILENAME

    if not aliases_path.exists():
        logger.warning(f"{aliases_path} absent : aucun alias d'équipe AllRugby → RugbyPass")
        return {}

    df = pd.read_csv(aliases_path, sep=";", dtype=str).dropna(how="all")

    if list(df.columns) != COLUMNS:
        raise ValueError(f"{aliases_path} : colonnes attendues {COLUMNS}, trouvées {list(df.columns)}")

    df = df.apply(lambda column: column.str.strip())

    duplicated = df.loc[df["allrugby_label"].duplicated(), "allrugby_label"].tolist()
    if duplicated:
        raise ValueError(f"{aliases_path} : libellés AllRugby en double {duplicated}")

    return dict(zip(df["allrugby_label"], df["rugbypass_team"], strict=True))


def to_rugbypass_team(allrugby_label: str, team_aliases: dict[str, str]) -> str:
    return team_aliases.get(allrugby_label, allrugby_label)
