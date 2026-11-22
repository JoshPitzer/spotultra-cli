import base64
import hashlib
import json
import shutil

from ..core import pbip, storage
from . import layout


def digest(request: dict | None, payload: tuple[str, list[dict]] | None) -> str | None:
    if request is None and payload is None:
        return None
    parts = [request, *([payload[0], pbip.digest(payload[1])] if payload else [])]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def write(subject: layout.Subject, step: int, tool: str, request: dict | None, payload: tuple[str, list[dict]] | None) -> str | None:
    if payload is not None:
        folder = layout.payload_root(subject) / payload[0]
        if folder.exists():
            shutil.rmtree(folder)
        keys = layout.names()["definition_part"]
        for part in payload[1]:
            target = folder / part[keys["path"]]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(part[keys["payload"]]))
    if request is None:
        return None
    path = layout.request_file(subject, step, tool)
    path.parent.mkdir(parents=True, exist_ok=True)
    storage.atomic_json(path, request)
    return path.name


def clear(subject: layout.Subject) -> None:
    for folder in (layout.run_dir(subject), layout.request_dir(subject), layout.payload_root(subject)):
        if folder.exists():
            shutil.rmtree(folder)


def _joined(parts: tuple) -> str:
    return str(layout.names()["queries"]["separator"]).join(parts)


class Queries:
    def __init__(self):
        self.entries, self.clear, self.counts, self.files = [], [], {}, []

    def folders(self, *places: str) -> "Queries":
        for place in places:
            joined = _joined(layout.queries_place(place))
            if joined not in self.clear:
                self.clear.append(joined)
        return self

    def _entry(self, file: tuple, query: str, about) -> dict:
        keys = layout.tools()["requests"]["queries"]
        return {keys["file"]: _joined(file), keys["query"]: query, keys["about"]: about}

    def add(self, place: str, query: str, about, fallbacks: list[tuple[str, object]] | None = None) -> tuple[tuple, list[tuple]]:
        self.counts[place] = self.counts.get(place, 0) + 1
        number = self.counts[place]
        main = (*layout.queries_place(place), layout.numbered(number))
        spare = [(*layout.queries_place(place), layout.numbered(number, j + 1)) for j in range(len(fallbacks or []))]
        entry = self._entry(main, query, about)
        if fallbacks:
            entry[layout.tools()["requests"]["queries"]["fallback"]] = [self._entry(f, q, a) for f, (q, a) in zip(spare, fallbacks, strict=True)]
        self.entries.append(entry)
        self.files.append((main, spare))
        return main, spare

    def named(self, place: str, name: str, query: str, about) -> tuple:
        file = (*layout.queries_place(place), name)
        self.entries.append(self._entry(file, query, about))
        self.files.append((file, []))
        return file

    def request(self) -> dict:
        keys = layout.tools()["requests"]["queries"]
        return {keys["clear"]: list(self.clear), keys["queries"]: list(self.entries)}
