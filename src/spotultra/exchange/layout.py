from dataclasses import dataclass
from pathlib import Path

from .. import config
from ..core.catalog import roots

EXCHANGE_DIR = "exchange"
TOOLS_FILE = "tools.yaml"
LAYOUT_FILE = "layout.yaml"
KINDS_FILE = "kinds.yaml"
INSTRUCTIONS_FILE = "instructions.yaml"


def tools() -> dict:
    return config.data(EXCHANGE_DIR, TOOLS_FILE)


def names() -> dict:
    return config.data(EXCHANGE_DIR, LAYOUT_FILE)


def kinds() -> dict:
    return config.data(EXCHANGE_DIR, KINDS_FILE)


def texts() -> dict:
    return config.data(EXCHANGE_DIR, INSTRUCTIONS_FILE)


def item_type(kind: str) -> str:
    return str(kinds()[kind])


def tool_name(role: str) -> str:
    return str(tools()["tools"][role]["name"])


def status_tool(role: str) -> str:
    return str(tools()["tools"][role]["status"])


def changes(role: str) -> bool:
    return bool(tools()["tools"][role].get("changes"))


def downloads_root() -> Path:
    mcp = config.section("mcp")
    return roots.data_folder() / str(mcp["downloads"]) / str(mcp["server"])


@dataclass(frozen=True)
class Subject:
    value: dict
    work: Path
    folder: tuple[str, ...]

    @property
    def downloads(self) -> Path:
        return downloads_root().joinpath(*self.folder)


def project_subject(project_kind: str, guid: str, work: Path) -> Subject:
    keys = tools()["subject"]
    value = {keys["kind"]: keys["kinds"]["project"], keys["project_kind"]: project_kind, keys["project"]: guid}
    return Subject(value, work, (*names()["downloads"]["project"], project_kind, guid))


def connection_subject(guid: str, work: Path) -> Subject:
    keys = tools()["subject"]
    value = {keys["kind"]: keys["kinds"]["connection"], keys["connection"]: guid}
    return Subject(value, work, (*names()["downloads"]["connection"], guid))


def preview_subject(work: Path) -> Subject:
    keys = tools()["subject"]
    return Subject({keys["kind"]: keys["kinds"]["preview"]}, work, tuple(names()["downloads"]["preview"]))


def numbered(index: int, fallback: int | None = None) -> str:
    digits = int(names()["queries"]["numbered_digits"])
    stem = str(index).zfill(digits)
    if fallback is not None:
        stem += str(names()["queries"]["fallback_separator"]) + str(fallback).zfill(digits)
    return stem + str(names()["work"]["extension"])


def run_file(subject: Subject) -> Path:
    work = names()["work"]
    return subject.work / str(work["run"]) / str(work["run_file"])


def payload_root(subject: Subject) -> Path:
    return subject.work / str(names()["work"]["payload"])


def endpoints_folder() -> Path:
    return roots.data_folder().joinpath(*names()["endpoints"]["folder"])


def item_place(name: str) -> tuple[str, ...]:
    return tuple(names()["item"][name])


def queries_place(name: str) -> tuple[str, ...]:
    return tuple(names()["queries"][name])


def queries_folder() -> str:
    return str(names()["downloads"]["queries"])


def project_file() -> str:
    return str(names()["work"]["project_file"])
