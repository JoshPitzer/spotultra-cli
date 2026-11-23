import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import layout


@dataclass(frozen=True)
class Endpoint:
    url: str
    key: str
    pid: int
    started: str

    def mark(self) -> dict:
        keys = layout.names()["endpoints"]
        return {keys["pid"]: self.pid, keys["started_utc"]: self.started}

    def matches(self, mark: dict | None) -> bool:
        return bool(mark) and mark == self.mark()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read(path: Path) -> Endpoint | None:
    keys = layout.names()["endpoints"]
    try:
        data = json.loads(path.read_text())
        found = Endpoint(str(data[keys["endpoint"]]), str(data[keys["key"]]), int(data[keys["pid"]]), str(data[keys["started_utc"]]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if _alive(found.pid) else None


def live(folder: Path, mark: dict | None = None) -> list[Endpoint]:
    extension = str(layout.names()["work"]["extension"])
    paths = sorted(folder.glob(f"*{extension}")) if folder.is_dir() else []
    found = sorted((e for e in (_read(p) for p in paths) if e is not None), key=lambda e: e.started, reverse=True)
    return sorted(found, key=lambda e: not e.matches(mark))
