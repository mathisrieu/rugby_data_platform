import json
import os
from pathlib import Path

from bs4 import BeautifulSoup


def write_teams_rosters_file(bronze_folder_root, silver_folder_root) -> None :


    team_folder = "/teams"

    # Création du dossier team s'il n'existe pas dans le dossier silver
    os.makedirs(f"{silver_folder_root}{team_folder}", exist_ok=True)

    # Les effectifs sont construits en mémoire puis écrits en une fois : le dbt players_metadata lit ce fichier,
    # qui ne doit jamais rester à moitié écrit (JSON invalide) si l'étape échoue en cours de route.
    teams_rosters = []

    for file in sorted(Path(f"{bronze_folder_root}{team_folder}").glob("*.html")):

        team = file.name.replace(".html","")

        with open(file, "r", encoding="utf-8") as f:
            soup = BeautifulSoup(f, "html.parser")


        player_list = []

        # For each player :
        for player_box in soup.find_all("div", class_="player-item"):

            # retrieve player name from <div class="title">
            player_name = player_box.find("div", class_="title")
            player_name = player_name.text.strip().lower().replace(" ", "-") if player_name else None

            # retrieve player url from <a> tag
            a_tag = player_box.find("a", class_="link-box")
            player_url = a_tag["href"] if a_tag and "href" in a_tag.attrs else None

            player_list.append(
                {
                "player_name":player_name,
                "player_url":player_url
                }
            )


        teams_rosters.append(
            {
            "team":team,
            "players":player_list
            }
        )

    if not teams_rosters:
        raise RuntimeError(f"Aucun effectif trouvé dans {bronze_folder_root}{team_folder} : fichier Silver non réécrit")

    with open(f"{silver_folder_root}{team_folder}/teams_rosters.json","w",encoding="utf-8") as f:
        json.dump(teams_rosters, f, indent=4, ensure_ascii=False)
        f.write("\n")



