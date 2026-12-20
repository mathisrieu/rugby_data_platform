"""Synchronisation du Gold vers ADLS, testée avec un faux conteneur ADLS en mémoire (réseau coupé)."""

import base64
import hashlib
from types import SimpleNamespace

import pytest
from azure.core.exceptions import ResourceNotFoundError

from src.config import load_config
from src.utils import adls_sync
from src.utils.adls_sync import plan_sync, sync_directory, sync_gold_to_adls


class FakeFileClient:
    def __init__(self, fs: "FakeFileSystem", path: str):
        self.fs, self.path = fs, path

    def upload_data(self, data, overwrite, content_settings):
        assert overwrite
        self.fs.files[self.path] = (data.read(), content_settings.content_md5)

    def rename_file(self, new_name: str):
        container, _, new_path = new_name.partition("/")
        assert container == self.fs.file_system_name
        self.fs.files[new_path] = self.fs.files.pop(self.path)

    def get_file_properties(self):
        return SimpleNamespace(content_settings=SimpleNamespace(content_md5=self.fs.files[self.path][1]))

    def delete_file(self):
        del self.fs.files[self.path]


class FakeFileSystem:
    """Conteneur ADLS minimal : {chemin: (contenu, md5)}."""

    file_system_name = "gold"

    def __init__(self):
        self.files: dict[str, tuple[bytes, bytearray | None]] = {}

    def get_paths(self, path, recursive):
        matching = [name for name in self.files if name.startswith(f"{path}/")]
        if not matching:
            raise ResourceNotFoundError("préfixe inexistant")
        return [SimpleNamespace(name=name, is_directory=False) for name in matching]

    def get_file_client(self, path):
        return FakeFileClient(self, path)


@pytest.fixture
def gold(tmp_path):
    gold_path = tmp_path / "gold"
    (gold_path / "player_stats").mkdir(parents=True)
    (gold_path / "player_stats" / "top-14_2026-2027.parquet").write_bytes(b"top14")
    (gold_path / "player_stats" / "urc_2026-2027.parquet").write_bytes(b"urc")
    (gold_path / "player_stats" / ".DS_Store").write_bytes(b"macos")
    return gold_path


def test_plan_sync_uploads_new_and_changed_files_and_deletes_missing_ones():
    plan = plan_sync(
        local_md5={"a.parquet": "md5-a", "b.parquet": "md5-b-new", "c.parquet": "md5-c"},
        remote_md5={"a.parquet": "md5-a", "b.parquet": "md5-b-old", "old.parquet": "md5-old"},
    )
    assert plan.to_upload == ["b.parquet", "c.parquet"]
    assert plan.to_delete == ["old.parquet"]
    assert plan.unchanged == ["a.parquet"]


def test_first_sync_uploads_every_file_except_hidden_ones(gold):
    fs = FakeFileSystem()

    plan = sync_directory(fs, gold, "player_stats")

    assert plan.to_upload == ["player_stats/top-14_2026-2027.parquet", "player_stats/urc_2026-2027.parquet"]
    assert set(fs.files) == set(plan.to_upload)  # aucun fichier temporaire restant
    assert fs.files["player_stats/top-14_2026-2027.parquet"][0] == b"top14"


def test_sync_is_idempotent_and_mirrors_changes_and_deletions(gold):
    fs = FakeFileSystem()
    sync_directory(fs, gold, "player_stats")

    again = sync_directory(fs, gold, "player_stats")
    assert again.to_upload == [] and again.to_delete == []

    (gold / "player_stats" / "top-14_2026-2027.parquet").write_bytes(b"top14 v2")
    (gold / "player_stats" / "urc_2026-2027.parquet").unlink()
    plan = sync_directory(fs, gold, "player_stats")

    assert plan.to_upload == ["player_stats/top-14_2026-2027.parquet"]
    assert plan.to_delete == ["player_stats/urc_2026-2027.parquet"]
    assert set(fs.files) == {"player_stats/top-14_2026-2027.parquet"}
    assert fs.files["player_stats/top-14_2026-2027.parquet"][0] == b"top14 v2"


def test_sync_never_touches_other_gold_folders(gold):
    fs = FakeFileSystem()
    fs.files["players_metadata/players_metadata.parquet"] = (b"players", None)

    sync_directory(fs, gold, "player_stats")

    assert "players_metadata/players_metadata.parquet" in fs.files


def test_sync_refuses_to_run_when_local_folder_is_missing_or_empty(tmp_path):
    fs = FakeFileSystem()
    fs.files["player_stats/top-14_2026-2027.parquet"] = (b"top14", None)
    (tmp_path / "gold" / "player_stats").mkdir(parents=True)

    for gold_path in (tmp_path / "gold", tmp_path / "non_monte"):
        with pytest.raises(RuntimeError, match="aucune suppression"):
            sync_directory(fs, gold_path, "player_stats")

    assert "player_stats/top-14_2026-2027.parquet" in fs.files


def test_uploaded_files_carry_their_md5(gold):
    fs = FakeFileSystem()
    sync_directory(fs, gold, "player_stats")

    md5 = fs.files["player_stats/urc_2026-2027.parquet"][1]
    assert base64.b64encode(bytes(md5)).decode() == base64.b64encode(hashlib.md5(b"urc").digest()).decode()


def test_only_prod_is_published(monkeypatch, tmp_path):
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(adls_sync, "_file_system_client", lambda account: pytest.fail("ADLS appelé hors PROD"))

    for env in ("DEV", "INT", "AP"):
        assert sync_gold_to_adls(load_config(env), env, "player_stats") is None


def test_prod_without_account_name_fails_instead_of_skipping_silently(monkeypatch, tmp_path):
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ADLS_ACCOUNT_NAME", raising=False)

    with pytest.raises(RuntimeError, match="ADLS_ACCOUNT_NAME"):
        sync_gold_to_adls(load_config("PROD"), "PROD", "player_stats")


def test_prod_syncs_the_requested_gold_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("RUGBY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ADLS_ACCOUNT_NAME", "rugbydatalake")
    config = load_config("PROD")
    (config.GOLD_PATH / "players_metadata").mkdir(parents=True)
    (config.GOLD_PATH / "players_metadata" / "players_metadata.parquet").write_bytes(b"players")

    fs = FakeFileSystem()
    accounts = []
    monkeypatch.setattr(adls_sync, "_file_system_client", lambda account: accounts.append(account) or fs)

    sync_gold_to_adls(config, "PROD", "players_metadata")

    assert accounts == ["rugbydatalake"]
    assert set(fs.files) == {"players_metadata/players_metadata.parquet"}
