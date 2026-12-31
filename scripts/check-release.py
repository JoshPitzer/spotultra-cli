"""Validate distribution identity and self-contained wheel contents without tenant access."""

import ast
import email
import json
import os
import re
import sys
import tarfile
import zipfile
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src/spotultra/data"


def content(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist() if not name.endswith("/") and ".dist-info/" not in name}


def resources():
    return [path for path in DATA.rglob("*") if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith(".")]


def main():
    if sys.argv[1:2] == ["--compare-wheel"]:
        assert content(Path(sys.argv[2])) == content(Path(sys.argv[3])), "Rebuilt sdist wheel differs from release wheel."
        print("Rebuilt wheel code and resources match.")
        return
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    version = project["version"]
    module = ast.parse((ROOT / "src/spotultra/__init__.py").read_text())
    module_version = next(
        ast.literal_eval(node.value)
        for node in module.body
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets)
    )
    assert project["name"] == "spotultra" and version == module_version
    descriptor = json.loads((DATA / "mcp-discovery.json").read_text(encoding="utf-8"))
    assert descriptor["package"] == "spotultra" and descriptor["version"] == version, "The discovery descriptor names another package or version."
    assert re.fullmatch(r"0\.[1-9]\d*\.\d+", version), "Public beta releases use 0.N.x with N of 1 or more."
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        assert os.environ.get("GITHUB_REF_NAME") == "v" + version, "Tag does not match package version."
    if len(sys.argv) > 1:
        folder = Path(sys.argv[1])
        wheels = list(folder.glob("*.whl"))
        sources = list(folder.glob("*.tar.gz"))
        assert len(wheels) == len(sources) == 1
        with zipfile.ZipFile(wheels[0]) as archive:
            names = archive.namelist()
            metadata = email.message_from_bytes(archive.read(next(name for name in names if name.endswith(".dist-info/METADATA"))))
            assert metadata["Name"] == "spotultra" and metadata["Version"] == version
            assert any("/licenses/LICENSE" in name for name in names)
            descriptor = json.loads(archive.read("spotultra/data/mcp-discovery.json"))
            assert descriptor["package"] == "spotultra" and descriptor["version"] == version
            missing = {"spotultra/data/" + path.relative_to(DATA).as_posix() for path in resources()} - set(names)
            assert not missing, f"The wheel leaves out {sorted(missing)}."
        with tarfile.open(sources[0]) as archive:
            names = archive.getnames()
            assert any(name.endswith("/src/spotultra/data/config/settings.yaml") for name in names)
            assert any(name.endswith("/LICENSE") for name in names)
    print("CLI release identity verified:", version)


if __name__ == "__main__":
    main()
