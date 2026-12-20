# transformation script
# bronze (fragment HTML AllRugby) -> silver (JSON structuré)

import json
import logging
import re
from collections import Counter, defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

from src.players_metadata.ids import ALLRUGBY_URL, allrugby_player_id

logger = logging.getLogger(__name__)

DEFAULT_PHOTO = "/img/joueurs/default.png"

# "Centre : 219 fois ( Second Centre 51 %, Premier Centre 43 % )"
POSITION_GROUP_RE = re.compile(r"^(?P<groupe>.+?)\s*:\s*(?P<nb>\d+)\s*fois\s*(?:\((?P<details>.*)\))?$")
# "Second Centre 51 %"
POSITION_DETAIL_RE = re.compile(r"^(?P<poste>.+?)\s+(?P<pct>\d+(?:[.,]\d+)?)\s*%$")


def _clean(text: str) -> str:
    """Normalise les espaces (dont les &nbsp;) d'un texte extrait du HTML."""
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _to_int(pattern: str, text: str) -> int | None:
    match = re.search(pattern, text)
    return int(match.group(1)) if match else None


def _absolute_url(src: str | None) -> str | None:
    if not src:
        return None
    return src if src.startswith("http") else f"{ALLRUGBY_URL}{src}"


def _meta(soup: BeautifulSoup, name: str) -> str | None:
    tag = soup.find("meta", attrs={"name": name})
    return tag.get("content") if tag else None


def _split_name(display_name: str) -> tuple[str | None, str | None]:
    """AllRugby écrit le nom de famille en majuscules : "Gaël FICKOU" -> ("Gaël", "FICKOU")."""
    first_name, last_name = [], []
    for token in display_name.split():
        letters = [c for c in token if c.isalpha()]
        if letters and all(c.isupper() for c in letters) and len(letters) > 1:
            last_name.append(token)
        else:
            first_name.append(token)
    return (" ".join(first_name) or None, " ".join(last_name) or None)


def _parse_positions(soup: BeautifulSoup) -> list[dict]:
    """Postes occupés dans le XV titulaire, regroupés par ligne (Pilier, Centre, ...)."""
    title = soup.find("b", string=lambda s: s and "Positions occupées" in s)
    if title is None:
        return []

    groups = []
    for li in title.find_next("ul").find_all("li", recursive=False):
        match = POSITION_GROUP_RE.match(_clean(li.get_text(" ")))
        if not match:
            logger.warning("Ligne de postes non reconnue : %s", _clean(li.get_text(" ")))
            continue

        postes = []
        for detail in (match.group("details") or "").split(","):
            detail_match = POSITION_DETAIL_RE.match(detail.strip())
            if detail_match:
                postes.append({
                    "poste": detail_match.group("poste"),
                    "pourcentage": float(detail_match.group("pct").replace(",", ".")),
                })

        groups.append({
            "groupe": match.group("groupe"),
            "nb_titularisations": int(match.group("nb")),
            "postes": postes,
        })
    return groups


def _parse_nationality(soup: BeautifulSoup, label: str) -> tuple[str | None, str | None]:
    """Retourne (pays, url de l'image du drapeau) du bloc de nationalité demandé."""
    span = soup.find("span", class_="gras", string=lambda s: s and s.strip() == label)
    if span is None:
        return None, None
    country = _clean(span.parent.get_text(" ").replace(span.get_text(), "")) or None
    flag_tag = span.parent.find("img")
    return country, _absolute_url(flag_tag.get("src") if flag_tag else None)


def _parse_main_nationality(soup: BeautifulSoup, h1) -> tuple[str | None, str | None]:
    """Nationalité retenue pour le joueur et son drapeau, par ordre de priorité :
    1. nationalité sportive ;
    2. à défaut, une autre nationalité mentionnée (d'origine, puis seconde) ;
    3. à défaut, le drapeau affiché dans le titre (pays lu dans le texte alternatif "Drapeau <pays>").
    """
    for label in ("Nationalité sportive", "Nationalité d'origine", "Seconde nationalité"):
        country, flag_url = _parse_nationality(soup, label)
        if country:
            return country, flag_url

    flag_tag = h1.find("img")
    if flag_tag is None:
        return None, None
    country = _clean(flag_tag.get("alt", "")).removeprefix("Drapeau").strip() or None
    return country, _absolute_url(flag_tag.get("src"))


def parse_player_metadata(soup: BeautifulSoup) -> dict:
    """Extrait les métadonnées d'un joueur depuis le fragment HTML stocké en Bronze."""
    player_url = _meta(soup, "source-url")
    h1 = soup.find("h1")
    bio = soup.select_one("#bio .bio")
    if player_url is None or h1 is None or bio is None:
        raise RuntimeError("Fragment HTML Bronze incomplet (source-url, h1 ou #bio introuvable)")

    # Nom affiché (ex : "Dany PRISO") et nom complet éventuel (ex : "Dany Priso Mouangué")
    display_name_tag = bio.find("b")
    display_name = _clean(display_name_tag.get_text()) if display_name_tag else _clean(h1.find(string=True))
    first_name, last_name = _split_name(display_name)
    full_name_tag = bio.find("em")

    bio_text = _clean(bio.get_text(" "))

    # Photo (None si AllRugby affiche l'image par défaut)
    photo_tag = soup.select_one("#bio .photo img")
    photo_src = photo_tag.get("src") if photo_tag else None
    photo_url = _absolute_url(photo_src) if photo_src != DEFAULT_PHOTO else None

    nationality, country_flag = _parse_main_nationality(soup, h1)

    # Postes : le poste principal est le poste détaillé le plus joué en tant que titulaire
    position_groups = _parse_positions(soup)
    detailed_positions = sorted(
        (p for group in position_groups for p in group["postes"]),
        key=lambda p: p["pourcentage"],
        reverse=True,
    )
    if detailed_positions:
        main_position = detailed_positions[0]["poste"]
    else:
        # Joueur jamais titulaire : repli sur le poste du titre (ex : "Amir HATTOUMA 19 ans, Pilier")
        h1_text = _clean(h1.get_text(" "))
        main_position = (_clean(h1_text.rsplit(",", 1)[1]) or None) if "," in h1_text else None
    other_positions = [p["poste"] for p in detailed_positions[1:]]

    return {
        "allrugby_player_id": allrugby_player_id(player_url),
        "allrugby_player_url": player_url,
        "last_name": last_name,
        "first_name": first_name,
        "display_name": display_name,
        "full_name": (_clean(full_name_tag.get_text()) or None) if full_name_tag else None,
        "age": _to_int(r"âgé de (\d+) ans", bio_text),
        "height_cm": _to_int(r"mesure (\d+) cm", bio_text),
        "weight_kg": _to_int(r"pour (\d+) kg", bio_text),
        "photo_url": photo_url,
        "nationality": nationality,
        "country_flag": country_flag,
        "main_position": main_position,
        "other_positions": other_positions,
        "scraped_at": _meta(soup, "scraped-at"),
    }


def load_rugbypass_mapping(SILVER_PATH: Path) -> dict[str, dict]:
    """Correspondance allrugby_player_id -> identifiants RugbyPass, reprise des feuilles de match Silver.

    Le rapprochement AllRugby <-> RugbyPass est déjà fait par players_per_match (bronze_to_silver) :
    on réutilise son résultat, pour que les identifiants des joueurs soient les mêmes partout.
    Si un joueur avait plusieurs correspondances, la plus fréquente est retenue.
    """
    candidates = defaultdict(Counter)
    for lineup_file in (Path(SILVER_PATH) / "players_per_match").glob("*/*/*/*.json"):
        with open(lineup_file, encoding="utf-8") as f:
            for player in json.load(f):
                url = player.get("url")
                if url and player.get("rugbypass_player_id"):
                    key = (player["rugbypass_player_id"], player.get("rugbypass_player_url"))
                    candidates[allrugby_player_id(url)][key] += 1

    mapping = {}
    for player_id, counter in candidates.items():
        if len(counter) > 1:
            logger.warning(f"Plusieurs correspondances RugbyPass pour {player_id} : {dict(counter)}")
        rugbypass_id, rugbypass_url = counter.most_common(1)[0][0]
        mapping[player_id] = {"rugbypass_player_id": rugbypass_id, "rugbypass_player_url": rugbypass_url}
    return mapping


def transform_player_metadata(html_path: Path, SILVER_PATH: Path, rugbypass_mapping: dict[str, dict]) -> Path:
    """Parse un fichier HTML Bronze, ajoute les identifiants RugbyPass et écrit le JSON en zone Silver."""
    soup = BeautifulSoup(Path(html_path).read_text(encoding="utf-8"), "html.parser")
    parsed = parse_player_metadata(soup)

    rugbypass_ids = rugbypass_mapping.get(parsed["allrugby_player_id"])
    if rugbypass_ids is None:
        logger.warning(f"Aucune correspondance RugbyPass pour {parsed['allrugby_player_id']}")
        rugbypass_ids = {"rugbypass_player_id": None, "rugbypass_player_url": None}

    # identifiants en tête, puis les attributs du joueur
    metadata = {
        "allrugby_player_id": parsed.pop("allrugby_player_id"),
        "allrugby_player_url": parsed.pop("allrugby_player_url"),
        **rugbypass_ids,
        **parsed,
    }

    silver_folder = Path(SILVER_PATH) / "players_metadata"
    silver_folder.mkdir(parents=True, exist_ok=True)

    json_path = silver_folder / f"{metadata['allrugby_player_id']}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=4, ensure_ascii=False)

    logger.info("Métadonnées de %s écrites dans %s", metadata["allrugby_player_id"], json_path)
    return json_path
