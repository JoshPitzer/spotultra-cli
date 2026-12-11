import os
import shutil
import subprocess
import sys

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


def test_installed_wheel_preserves_sql_binding_version_one_calls(tmp_path, package_source, monkeypatch):
    source = tmp_path / "source"
    for package in ("spotultra", "spotultra_source_adapters"):
        shutil.copytree(package_source / "src" / package, source / "src" / package)
    for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
        shutil.copy2(package_source / name, source / name)

    installed = tmp_path / "installed"
    _install(source, installed)
    monkeypatch.setenv("SPOTULTRA_DATA_ROOT", str(tmp_path / "unused-override"))
    program = """
from pathlib import Path
import sys
from spotultra_source_adapters import runtime

assert Path(runtime.__file__).resolve().is_relative_to(Path(sys.argv[1]))
adapter, _ = runtime.installed("sql_server_schema_catalog")
binding, _ = runtime.binding(adapter.TRANSPORT)
for kind in ("SQL", "AzureSqlDatabase"):
    path = binding.connection_path(kind)
    assert path == "{SERVER};{DATABASE}"
    assert "externalReferences" not in binding.copy_source(kind, adapter.METHODS["inventory"], {})["datasetSettings"]
    runtime.registration(adapter, kind, {"slot": {"transport": binding.SLOT}, "path": path}, binding.SINK)
"""
    result = subprocess.run(
        [sys.executable, "-c", program, str(installed)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(installed)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
