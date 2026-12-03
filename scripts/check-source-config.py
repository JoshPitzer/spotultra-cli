"""Static source/configuration parsing only; this does not run application code or tests."""

import ast
import json
import tomllib
from pathlib import Path

import yaml

root = Path(__file__).resolve().parents[1]
requires = tomllib.loads((root / "pyproject.toml").read_text())["project"]["requires-python"]
lowest = tuple(int(part) for part in requires.removeprefix(">=").split("."))
count = 0
for folder in [root / "src", root / "scripts"]:
    if not folder.exists():
        continue
    for path in folder.rglob("*.py"):
        ast.parse(path.read_text(), filename=str(path.relative_to(root)), feature_version=lowest)
        count += 1
if (root / "setup.py").exists():
    ast.parse((root / "setup.py").read_text(), feature_version=lowest)
    count += 1
for folder in [root / ".github", root / "packages/spotultra-mcp/config", root / "packages/spotultra-mcp/data"]:
    if not folder.exists():
        continue
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix == ".json":
            json.loads(path.read_text())
        elif path.suffix in [".yaml", ".yml"]:
            yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        else:
            continue
        count += 1
for path in [root / "pyproject.toml", root / ".gitleaks.toml"]:
    if path.exists():
        tomllib.loads(path.read_text())
        count += 1
print(f"Static parsing passed for {count} files; no suites or application code executed.")
