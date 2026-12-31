import json
from pathlib import Path
from shutil import rmtree

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

DATA = Path(__file__).resolve().parent / "src" / "spotultra" / "data"


def check_discovery(version: str) -> None:
    raw = (DATA / "mcp-discovery.json").read_bytes()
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
        or descriptor.keys() != {"schema_version", "package", "version", "capability_summary"}
    ):
        raise SystemExit("The CLI discovery descriptor must be schema 1 for spotultra with a single printable summary of at most 160 characters.")
    if descriptor["version"] != version:
        raise SystemExit(f"The CLI discovery descriptor names version {descriptor['version']}, not {version}.")


class Sdist(sdist):
    def run(self) -> None:
        check_discovery(self.distribution.get_version())
        super().run()


class BuildPy(build_py):
    def run(self) -> None:
        check_discovery(self.distribution.get_version())
        bundled = Path(self.build_lib) / "spotultra" / "data"
        if bundled.is_dir():
            rmtree(bundled)
        super().run()


setup(cmdclass={"build_py": BuildPy, "sdist": Sdist})
