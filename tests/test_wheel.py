import json
import os
import shutil
import subprocess
import sys

import pytest

from spotultra import config
from spotultra.commands.develop import guide


def _install(source, installed):
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-index", "--no-cache-dir", "--no-deps", "--no-build-isolation", "--target", str(installed), str(source)],
        check=True,
    )


def test_installed_wheel_prints_model_rules(tmp_path, catalog_root, package_source, monkeypatch):
    source = tmp_path / "source"
    shutil.copytree(package_source / "src" / "spotultra", source / "src" / "spotultra")
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(package_source / name, source / name)

    installed = tmp_path / "installed"
    _install(source, installed)
    assert (installed / "spotultra" / "__init__.py").is_file()
    monkeypatch.delenv("SPOTULTRA_DATA_ROOT", raising=False)
    command = installed / "bin" / ("spotultra.exe" if os.name == "nt" else "spotultra")
    result = subprocess.run(
        [command, "guide", "model", "--rules"], cwd=catalog_root, env={**os.environ, "PYTHONPATH": str(installed)}, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == guide.run(section="model", rules=True).strip()


@pytest.mark.parametrize("location", ["record", "settings", "override", "incomplete", "nothing"])
def test_installed_command_reads_the_installed_corpus(tmp_path, package_source, location):
    source, installed = tmp_path / "source", tmp_path / "installed"
    shutil.copytree(package_source / "src" / "spotultra", source / "src" / "spotultra")
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(package_source / name, source / name)
    _install(source, installed)
    assert not (installed / "spotultra" / "data" / "profiling-kit").exists()
    data, home, state = tmp_path / "spotultra-data", tmp_path / "dot", tmp_path / "state"
    home.mkdir()
    state.mkdir()
    corpus = data / "_operations"
    if location == "incomplete":
        corpus.mkdir(parents=True)
    else:
        shutil.copytree(config.corpus_root() / "cli", corpus / "cli")
    env = {name: value for name, value in os.environ.items() if not name.startswith("SPOTULTRA_")}
    env |= {"PYTHONPATH": str(installed), "SPOTULTRA_AUTH_HOME": str(home), "SPOTULTRA_HOME": str(state)}
    if location in ("record", "incomplete"):
        (state / "data-location.json").write_text(json.dumps({"data_root": str(data)}))
    elif location == "settings":
        (home / "settings.yaml").write_text(f"mcp:\n  data_root: {data}\n")
    elif location == "override":
        env["SPOTULTRA_CORPUS_ROOT"] = str(corpus)
    command = installed / "bin" / ("spotultra.exe" if os.name == "nt" else "spotultra")
    result = subprocess.run([command, "--help"], env=env, capture_output=True, text=True)
    if location in ("incomplete", "nothing"):
        assert result.returncode == 1 and "Traceback" not in result.stderr
        assert "`spotultra-mcp setup`" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
