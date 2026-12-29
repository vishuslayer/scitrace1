import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = sorted(
    ".".join(p.relative_to(ROOT).with_suffix("").parts)
    for p in ROOT.glob("*/*.py")
    if p.parent.name not in {"tests", "data", "migrations", "scripts", "venv", ".venv"}
)


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # some modules create folders on import
    importlib.import_module(name)
