import os
import shutil
import subprocess
import sys
from pathlib import Path

from spotultra.commands.develop import guide


def test_installed_wheel_prints_model_rules(tmp_path, catalog_root, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    source = tmp_path / "source"
    shutil.copytree(root / "src" / "spotultra", source / "src" / "spotultra")
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(root / name, source / name)

    installed = tmp_path / "installed"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-index", "--no-cache-dir", "--no-deps", "--no-build-isolation", "--target", str(installed), str(source)],
        check=True,
    )
    assert (installed / "spotultra" / "__init__.py").is_file()
    monkeypatch.delenv("SPOTULTRA_DATA_ROOT", raising=False)
    command = installed / ("Scripts/spotultra.exe" if os.name == "nt" else "bin/spotultra")
    result = subprocess.run(
        [command, "guide", "model", "--rules"], cwd=catalog_root, env={**os.environ, "PYTHONPATH": str(installed)}, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == guide.run(section="model", rules=True).strip()
