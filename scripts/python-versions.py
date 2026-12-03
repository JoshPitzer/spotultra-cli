"""Read the Python versions pyproject.toml declares, check requires-python against them and expand them into the contributor CI matrix."""

import argparse
import json
import os
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLASSIFIER = re.compile(r"Programming Language :: Python :: (\d+)\.(\d+)")


def declared(project):
    versions = sorted(tuple(int(part) for part in match.groups()) for match in map(CLASSIFIER.fullmatch, project.get("classifiers", [])) if match)
    if not versions:
        raise SystemExit("pyproject.toml declares no Programming Language :: Python :: X.Y classifiers.")
    (major, lowest), (_, highest) = versions[0], versions[-1]
    if versions != [(major, minor) for minor in range(lowest, highest + 1)]:
        raise SystemExit("The declared Python versions must be consecutive minor versions of one major version.")
    names = [f"{major}.{minor}" for _, minor in versions]
    if project.get("requires-python") != ">=" + names[0]:
        raise SystemExit(f"requires-python must be >={names[0]}, the lowest declared Python version.")
    return names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--every", nargs="+", default=[], metavar="RUNNER", help="runners that test every declared version")
    parser.add_argument("--bounds", nargs="+", default=[], metavar="RUNNER", help="runners that test the lowest and highest declared versions")
    args = parser.parse_args()
    with (ROOT / "pyproject.toml").open("rb") as source:
        versions = declared(tomllib.load(source)["project"])
    bounds = list(dict.fromkeys([versions[0], versions[-1]]))
    include = [{"os": runner, "python": version} for runner in args.every for version in versions]
    include += [{"os": runner, "python": version} for runner in args.bounds for version in bounds]
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as target:
            target.write("matrix=" + json.dumps({"include": include}) + "\n")
    print("Declared Python versions:", " ".join(versions))


if __name__ == "__main__":
    main()
