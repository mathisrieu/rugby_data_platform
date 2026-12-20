"""Publication du Gold sur Azure Data Lake Storage Gen2 (ADLS), lu par Power BI.

dbt écrit le Gold sur le partage Azure Files (espace de travail) ; ce module répercute ensuite un dossier
Gold dans le conteneur ADLS : fichiers nouveaux ou modifiés envoyés, fichiers disparus supprimés.

- Seule la PROD est publiée (ADLS ne contient que la PROD) : dans les autres environnements, rien n'est fait.
- Synchronisation idempotente : comparaison par empreinte MD5, donc sans effet si rien n'a changé.
  Elle peut être relancée sans risque, et rattrape d'elle-même un échec précédent.
- Authentification sans secret : DefaultAzureCredential (identité managée de VM-2, ou `az login` en local).
- Compte de stockage : variable d'environnement ADLS_ACCOUNT_NAME (transmise par Airflow).
"""

import base64
import hashlib
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from src.config import Config

logger = logging.getLogger(__name__)

PUBLISHED_ENVIRONMENT = "PROD"
ADLS_CONTAINER = "gold"
ACCOUNT_NAME_VARIABLE = "ADLS_ACCOUNT_NAME"
TMP_PREFIX = ".tmp-"


@dataclass(frozen=True)
class SyncPlan:
    to_upload: list[str]
    to_delete: list[str]
    unchanged: list[str]


def plan_sync(local_md5: dict[str, str], remote_md5: dict[str, str | None]) -> SyncPlan:
    """Compare les fichiers locaux et distants ({chemin relatif au conteneur: MD5 en base64})."""
    to_upload = sorted(path for path, md5 in local_md5.items() if remote_md5.get(path) != md5)
    to_delete = sorted(path for path in remote_md5 if path not in local_md5)
    unchanged = sorted(path for path, md5 in local_md5.items() if remote_md5.get(path) == md5)
    return SyncPlan(to_upload, to_delete, unchanged)


def _md5_base64(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return base64.b64encode(digest.digest()).decode()


def list_local_files(gold_path: Path, gold_subdir: str) -> dict[str, str]:
    """Fichiers du dossier Gold, indexés par chemin relatif à GOLD_PATH (= chemin dans le conteneur)."""
    local_dir = gold_path / gold_subdir
    return {
        file.relative_to(gold_path).as_posix(): _md5_base64(file)
        for file in sorted(local_dir.rglob("*"))
        if file.is_file() and not file.name.startswith(".")
    }


def list_remote_files(file_system_client, gold_subdir: str) -> dict[str, str | None]:
    """Fichiers du conteneur sous le préfixe gold_subdir, avec leur MD5 (None s'il n'est pas renseigné)."""
    from azure.core.exceptions import ResourceNotFoundError

    remote = {}
    try:
        paths = [p for p in file_system_client.get_paths(path=gold_subdir, recursive=True) if not p.is_directory]
    except ResourceNotFoundError:
        return remote  # préfixe pas encore créé : premier envoi

    for path in paths:
        if Path(path.name).name.startswith(TMP_PREFIX):
            continue  # envoi interrompu d'un passage précédent : il sera écrasé ou ignoré
        md5 = file_system_client.get_file_client(path.name).get_file_properties().content_settings.content_md5
        remote[path.name] = base64.b64encode(bytes(md5)).decode() if md5 else None
    return remote


def upload_file(file_system_client, local_file: Path, remote_path: str, md5_base64: str) -> None:
    """Envoie vers un nom temporaire puis renomme : le renommage est atomique sur ADLS Gen2,
    Power BI ne voit donc jamais un fichier à moitié écrit."""
    from azure.storage.filedatalake import ContentSettings

    parent, _, name = remote_path.rpartition("/")
    tmp_path = f"{parent}/{TMP_PREFIX}{uuid.uuid4().hex}-{name}" if parent else f"{TMP_PREFIX}{uuid.uuid4().hex}-{name}"

    tmp_client = file_system_client.get_file_client(tmp_path)
    with local_file.open("rb") as f:
        tmp_client.upload_data(
            f,
            overwrite=True,
            content_settings=ContentSettings(content_md5=bytearray(base64.b64decode(md5_base64))),
        )
    tmp_client.rename_file(f"{file_system_client.file_system_name}/{remote_path}")


def sync_directory(file_system_client, gold_path: Path, gold_subdir: str) -> SyncPlan:
    """Synchronise GOLD_PATH/<gold_subdir> vers le préfixe <gold_subdir>/ du conteneur."""
    local_dir = gold_path / gold_subdir
    local = list_local_files(gold_path, gold_subdir) if local_dir.is_dir() else {}

    # garde-fou : un dossier local absent ou vide (partage Azure Files non monté, par exemple)
    # ferait tout supprimer dans ADLS ; on refuse plutôt de synchroniser
    if not local:
        raise RuntimeError(f"Dossier Gold absent ou vide : {local_dir}. Synchronisation ADLS annulée (aucune suppression).")

    remote = list_remote_files(file_system_client, gold_subdir)
    plan = plan_sync(local, remote)

    for remote_path in plan.to_upload:
        upload_file(file_system_client, gold_path / remote_path, remote_path, local[remote_path])
        logger.info(f"ADLS : envoyé {remote_path}")

    for remote_path in plan.to_delete:
        file_system_client.get_file_client(remote_path).delete_file()
        logger.info(f"ADLS : supprimé {remote_path}")

    logger.info(
        f"ADLS : {gold_subdir} synchronisé ({len(plan.to_upload)} envoyé(s), "
        f"{len(plan.to_delete)} supprimé(s), {len(plan.unchanged)} inchangé(s))"
    )
    return plan


def _file_system_client(account_name: str):
    from azure.identity import DefaultAzureCredential
    from azure.storage.filedatalake import DataLakeServiceClient

    service = DataLakeServiceClient(
        account_url=f"https://{account_name}.dfs.core.windows.net",
        credential=DefaultAzureCredential(),
    )
    return service.get_file_system_client(ADLS_CONTAINER)


def sync_gold_to_adls(config: Config, environment: str, gold_subdir: str) -> SyncPlan | None:
    """Point d'entrée des étapes silver_to_gold : publie le dossier Gold <gold_subdir> sur ADLS (PROD uniquement)."""
    if environment.upper() != PUBLISHED_ENVIRONMENT:
        logger.info(f"Environnement {environment} : pas de publication ADLS (PROD uniquement)")
        return None

    account_name = os.getenv(ACCOUNT_NAME_VARIABLE)
    if not account_name:
        # en PROD, ne pas publier laisserait Power BI sur des données périmées sans que personne ne le voie
        raise RuntimeError(f"{ACCOUNT_NAME_VARIABLE} non défini : impossible de publier le Gold sur ADLS")

    return sync_directory(_file_system_client(account_name), config.GOLD_PATH, gold_subdir)
