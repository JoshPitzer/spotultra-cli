import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from spotultra import __version__, config
from spotultra.cli import app
from spotultra.commands.setup import mcp_discovery
from spotultra.core.catalog import roots


@pytest.mark.parametrize("arguments", [["mcp-discovery"], ["mcp-discovery", "--json"]])
def test_discovery_is_json_offline_without_catalog_or_settings(arguments, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("Installation metadata must not inspect user configuration or a catalog")

    monkeypatch.setattr(config, "settings", forbidden)
    monkeypatch.setattr(roots, "catalog_root", forbidden)
    app.main(arguments)
    output = capsys.readouterr()
    assert output.err == ""
    found = json.loads(output.out)
    assert found == {
        "schema_version": 1,
        "package": "spotultra",
        "interpreter": str(Path(sys.executable).absolute()),
        "descriptor_path": str(Path(mcp_discovery.__file__).resolve().parents[2] / "data" / "mcp-discovery.json"),
    }
    assert Path(found["interpreter"]).is_absolute()
    assert Path(found["descriptor_path"]).is_file()


def test_discovery_uses_package_owned_descriptor_not_a_resource_override(monkeypatch):
    def forbidden():
        raise AssertionError("A user resource override does not own package discovery metadata")

    monkeypatch.setattr(config, "data_root", forbidden)
    found = mcp_discovery.run()
    assert Path(found["descriptor_path"]).parent.parent.name == "spotultra"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinked interpreter")
def test_discovery_keeps_virtual_environment_interpreter_path(monkeypatch, tmp_path):
    base = tmp_path / "base-python"
    base.touch()
    interpreter = tmp_path / "venv-python"
    interpreter.symlink_to(base)
    monkeypatch.setattr(sys, "executable", str(interpreter))
    assert mcp_discovery.run()["interpreter"] == str(interpreter)
    assert mcp_discovery.run()["interpreter"] != str(interpreter.resolve())


def test_bundled_descriptor_has_only_bounded_versioned_capability_data():
    path = Path(mcp_discovery.run()["descriptor_path"])
    raw = path.read_bytes()
    descriptor = json.loads(raw)
    assert len(raw) <= 4096
    assert set(descriptor) == {"schema_version", "package", "version", "capability_summary"}
    assert type(descriptor["schema_version"]) is int
    assert descriptor["schema_version"] == 1
    assert descriptor["package"] == "spotultra"
    assert descriptor["version"] == __version__
    summary = descriptor["capability_summary"]
    assert summary.strip() == summary
    assert summary.isprintable()
    assert 0 < len(summary) <= 160


@pytest.mark.parametrize("invalid", ["long-summary", "multiline", "wrong-package", "oversized", "shell-command"])
def test_package_build_refuses_invalid_discovery_metadata(invalid, tmp_path):
    if int(importlib.metadata.version("setuptools").split(".")[0]) < 77:
        pytest.skip("The package metadata requires setuptools 77 or later")
    root = Path(__file__).resolve().parents[1]
    source = tmp_path / "source"
    package = source / "src" / "spotultra"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    for name in ("setup.py", "pyproject.toml", "README.md", "LICENSE"):
        if (root / name).is_file():
            shutil.copy2(root / name, source / name)
    corpus = tmp_path / "corpus"
    (corpus / "cli" / "config").mkdir(parents=True)
    (corpus / "cli" / "config" / "settings.yaml").write_text("{}")
    descriptor = {"schema_version": 1, "package": "spotultra", "capability_summary": "Local capabilities"}
    if invalid == "long-summary":
        descriptor["capability_summary"] = "A" * 161
    elif invalid == "multiline":
        descriptor["capability_summary"] = "First line\nSecond line"
    elif invalid == "wrong-package":
        descriptor["package"] = "another-package"
    elif invalid == "oversized":
        descriptor["capability_summary"] = "A" * 5000
    else:
        descriptor["command"] = "arbitrary shell text"
    (corpus / "cli" / "mcp-discovery.json").write_text(json.dumps(descriptor))
    result = subprocess.run(
        [sys.executable, "setup.py", "build_py"],
        cwd=source,
        env={**os.environ, "SPOTULTRA_CLI_CORPUS_ROOT": str(corpus)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "CLI discovery descriptor" in result.stdout + result.stderr
