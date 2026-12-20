# identifiants joueurs AllRugby, partagés par les étapes raw_to_bronze et bronze_to_silver

ALLRUGBY_URL = "https://www.allrugby.com"


def allrugby_player_url(url: str) -> str:
    """URL absolue d'une fiche joueur : '/joueurs/dany-priso-2557.html' -> 'https://www.allrugby.com/joueurs/dany-priso-2557.html'"""
    return url if url.startswith("http") else f"{ALLRUGBY_URL}{url}"


def allrugby_player_id(url: str) -> str:
    """Identifiant AllRugby d'un joueur, tiré de l'URL (relative ou absolue) de sa fiche :
    '/joueurs/dany-priso-2557.html' -> 'dany-priso-2557'
    """
    return url.rstrip("/").split("/")[-1].removesuffix(".html")
