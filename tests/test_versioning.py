from pathlib import Path

from core.version_manager import VersionManager


def test_version_creation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # never write into the real data/ folder
    vm = VersionManager()
    version_id = vm.create_version("sample dataset", {"name": "test_config"})

    folder = Path("data/versions") / version_id
    assert (folder / "dataset.txt").read_text() == "sample dataset"
    assert (folder / "metrics.json").exists()
    assert vm.create_version("sample dataset", {"name": "test_config"}) == version_id
