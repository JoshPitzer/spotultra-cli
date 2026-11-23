import hashlib
import json

from ..core import pbip
from . import layout


def digest(request: dict | None, payload: list[dict] | None) -> str | None:
    if request is None and payload is None:
        return None
    parts = [request, *([pbip.digest(payload)] if payload is not None else [])]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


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
