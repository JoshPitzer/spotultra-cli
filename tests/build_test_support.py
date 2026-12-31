import importlib.metadata
import os
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

SOURCE_ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("SPOTULTRA_CORPUS_ROOT", str(SOURCE_ROOT.parent / "spotultra-corpus"))


def build_requirements() -> list[Requirement]:
    declared = tomllib.loads((SOURCE_ROOT / "pyproject.toml").read_text())["build-system"]["requires"]
    return [Requirement(text) for text in declared]


def is_installed(requirement: Requirement) -> bool:
    try:
        version = importlib.metadata.version(requirement.name)
    except importlib.metadata.PackageNotFoundError:
        return False
    return requirement.specifier.contains(version, prereleases=True)


def unmet_build_requirements() -> list[str]:
    applicable = [requirement for requirement in build_requirements() if requirement.marker is None or requirement.marker.evaluate()]
    return [str(requirement) for requirement in applicable if not is_installed(requirement)]
