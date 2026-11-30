from os import environ
from pathlib import Path
from shutil import copytree, ignore_patterns, rmtree
from tempfile import TemporaryDirectory

from setuptools import setup
from setuptools.command.build_py import build_py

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


class BuildPy(build_py):
    def run(self) -> None:
        bundled = Path(self.build_lib) / "spotultra" / "data"
        if bundled.is_dir():
            rmtree(bundled)
        super().run()


stage_data()
setup(cmdclass={"build_py": BuildPy})
