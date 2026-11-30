import json
from os import environ
from pathlib import Path
from shutil import copytree, ignore_patterns, rmtree
from tempfile import TemporaryDirectory

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "src" / "spotultra" / "data"
SETTINGS = Path("config", "settings.yaml")


def stage_data() -> None:
    if (ROOT / "PKG-INFO").is_file():
        if not (DATA / SETTINGS).is_file():
            raise SystemExit("The SpotUltra source distribution is missing its bundled CLI data.")
        return

    corpus = Path(environ.get("SPOTULTRA_CLI_CORPUS_ROOT") or ROOT.parent / "spotultra-corpus").expanduser()
    source = corpus / "cli"
    if not (source / SETTINGS).is_file():
        raise SystemExit(f"SpotUltra CLI data was not found at {source}. Set SPOTULTRA_CLI_CORPUS_ROOT to the spotultra-corpus checkout.")

    with TemporaryDirectory(dir=DATA.parent) as directory:
        staged = Path(directory) / "new"
        previous = Path(directory) / "previous"
        copytree(source, staged, ignore=ignore_patterns(".DS_Store", "__pycache__", ".pytest_cache", ".ruff_cache", "*.pyc"))
        if DATA.exists():
            DATA.rename(previous)
        try:
            staged.rename(DATA)
        except OSError:
            if previous.exists():
                previous.rename(DATA)
            raise


def stage_discovery(version: str) -> None:
    path = DATA / "mcp-discovery.json"
    raw = path.read_bytes()
    if len(raw) > 4096:
        raise SystemExit("The CLI discovery descriptor exceeds 4096 bytes.")
    descriptor = json.loads(raw)
    summary = descriptor.get("capability_summary") if isinstance(descriptor, dict) else None
    if (
        not isinstance(descriptor, dict)
        or type(descriptor.get("schema_version")) is not int
        or descriptor["schema_version"] != 1
        or descriptor.get("package") != "spotultra"
        or not isinstance(summary, str)
        or not summary.strip()
        or len(summary) > 160
        or not summary.isprintable()
        or descriptor.keys() - {"schema_version", "package", "version", "capability_summary"}
    ):
        raise SystemExit("The CLI discovery descriptor must be schema 1 for spotultra with a single printable summary of at most 160 characters.")
    descriptor = {"schema_version": 1, "package": "spotultra", "version": version, "capability_summary": summary}
    encoded = (json.dumps(descriptor, ensure_ascii=False, indent=2) + "\n").encode()
    if len(encoded) > 4096:
        raise SystemExit("The versioned CLI discovery descriptor exceeds 4096 bytes.")
    path.write_bytes(encoded)


class Sdist(sdist):
    def run(self) -> None:
        stage_discovery(self.distribution.get_version())
        super().run()


class BuildPy(build_py):
    def run(self) -> None:
        stage_discovery(self.distribution.get_version())
        bundled = Path(self.build_lib) / "spotultra" / "data"
        if bundled.is_dir():
            rmtree(bundled)
        super().run()


stage_data()
setup(cmdclass={"build_py": BuildPy, "sdist": Sdist})
