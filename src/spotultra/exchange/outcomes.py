import json
from pathlib import Path

from ..errors import ServiceError
from . import instructions, layout


def read(subject: layout.Subject) -> dict:
    path = layout.outcome_file(subject)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_id(outcome: dict) -> str | None:
    value = outcome.get(layout.names()["outcome"]["run_id"])
    return value if isinstance(value, str) else None


def entry(outcome: dict, step: int) -> dict | None:
    steps = outcome.get(layout.names()["outcome"]["steps"])
    if not isinstance(steps, dict):
        return None
    found = steps.get(str(step))
    return found if isinstance(found, dict) else None


def field(entry: dict, key: str):
    return entry.get(layout.tools()["reply"][key])


def status(entry: dict) -> str | None:
    value = field(entry, "status")
    statuses = layout.tools()["statuses"]
    return next((role for role, name in statuses.items() if name == value), None)


def error(entry: dict) -> tuple[str | None, str]:
    found = field(entry, "error")
    reply = layout.tools()["reply"]
    if not isinstance(found, dict):
        return None, ""
    code = found.get(reply["code"])
    return (code if isinstance(code, str) else None), str(found.get(reply["message"]) or "")


def is_error(entry: dict, role: str) -> bool:
    return error(entry)[0] == layout.tools()["errors"][role]


def values(entry: dict) -> dict:
    found = field(entry, "values")
    return found if isinstance(found, dict) else {}


def value(entry: dict, role: str):
    return values(entry).get(layout.tools()["values"][role])


def explained(found: dict, limit: int | None = None) -> str:
    keys, known = layout.names()["answer"], layout.texts()["known_errors"]
    error = str(found.get(keys["error"]))[:limit]
    advice = known["codes"].get(str(found.get(keys["error_code"])))
    return error if advice is None else known["form"].format(error=error, advice=advice)


class Answers:
    def __init__(self, subject: layout.Subject, step: int, entry: dict | None, failure: ServiceError | None = None):
        self.subject, self.step, self.entry, self.failure = subject, step, entry, failure

    def ok(self) -> "Answers":
        if self.failure is not None:
            raise self.failure
        return self

    @property
    def values(self) -> dict:
        return values(self.ok().entry or {})

    def value(self, role: str):
        return value(self.ok().entry or {}, role)

    @property
    def folder(self) -> Path:
        return layout.step_dir(self.subject, self.step)

    def path(self, *parts: str) -> Path:
        return self.folder.joinpath(*parts)

    def exists(self, *parts: str) -> bool:
        return self.ok().path(*parts).is_file()

    def document(self, *parts: str) -> dict:
        path = self.ok().path(*parts)
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as e:
            raise ServiceError(instructions.text("answer_unreadable", path=path, error=e)) from None
        return data if isinstance(data, dict) else {}

    def answer(self, *parts: str):
        found = self.document(*parts)
        keys = layout.names()["answer"]
        if keys["error"] in found:
            raise ServiceError(explained(found))
        return found.get(keys["answer"])

    def seconds(self, *parts: str) -> float:
        value = self.document(*parts).get(layout.names()["answer"]["seconds"])
        return float(value) if isinstance(value, (int, float)) else 0.0

    def listing(self, *parts: str) -> list[Path]:
        folder = self.ok().path(*parts)
        return sorted(p for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []

    def rows(self, file: tuple) -> list[dict]:
        found = self.answer(layout.queries_folder(), *file)
        return found if isinstance(found, list) else []

    def query_error(self, file: tuple, limit: int | None = None) -> str | None:
        found = self.document(layout.queries_folder(), *file)
        return None if found.get(layout.names()["answer"]["error"]) is None else explained(found, limit)

    def query_seconds(self, file: tuple) -> float:
        return self.seconds(layout.queries_folder(), *file)
