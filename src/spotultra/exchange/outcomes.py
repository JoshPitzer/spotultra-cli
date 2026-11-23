from pathlib import PurePosixPath

from ..errors import ServiceError
from . import instructions, layout


def field(reply: dict, key: str):
    return reply.get(layout.tools()["reply"][key])


def status(reply: dict) -> str | None:
    value = field(reply, "status")
    statuses = layout.tools()["statuses"]
    return next((role for role, name in statuses.items() if name == value), None)


def error(reply: dict) -> tuple[str | None, str]:
    found = field(reply, "error")
    keys = layout.tools()["reply"]
    if not isinstance(found, dict):
        return None, ""
    code = found.get(keys["code"])
    return (code if isinstance(code, str) else None), str(found.get(keys["message"]) or "")


def is_error(reply: dict, role: str) -> bool:
    return error(reply)[0] == layout.tools()["errors"][role]


def values(reply: dict) -> dict:
    found = field(reply, "values")
    return found if isinstance(found, dict) else {}


def value(reply: dict, role: str):
    return values(reply).get(layout.tools()["values"][role])


def explained(found: dict, limit: int | None = None) -> str:
    keys, known = layout.names()["answer"], layout.texts()["known_errors"]
    error = str(found.get(keys["error"]))[:limit]
    advice = known["codes"].get(str(found.get(keys["error_code"])))
    return error if advice is None else known["form"].format(error=error, advice=advice)


def _key(parts: tuple[str, ...]) -> str:
    return str(layout.names()["answer"]["separator"]).join(parts)


class Answers:
    def __init__(self, subject: layout.Subject | None, step: int, reply: dict | None, failure: ServiceError | None = None):
        self.subject, self.step, self.reply, self.failure = subject, step, reply, failure

    def ok(self) -> "Answers":
        if self.failure is not None:
            raise self.failure
        return self

    def _held(self) -> dict:
        found = field(self.ok().reply or {}, "answers")
        return found if isinstance(found, dict) else {}

    @property
    def values(self) -> dict:
        return values(self.ok().reply or {})

    def value(self, role: str):
        return value(self.ok().reply or {}, role)

    def exists(self, *parts: str) -> bool:
        return _key(parts) in self._held()

    def document(self, *parts: str) -> dict:
        key = _key(parts)
        found = self._held().get(key)
        if found is None:
            raise ServiceError(instructions.text("answer_unreadable", path=key, error=instructions.text("answer_missing")))
        return found if isinstance(found, dict) else {}

    def answer(self, *parts: str):
        found = self.document(*parts)
        keys = layout.names()["answer"]
        if keys["error"] in found:
            raise ServiceError(explained(found))
        return found.get(keys["answer"])

    def seconds(self, *parts: str) -> float:
        value = self.document(*parts).get(layout.names()["answer"]["seconds"])
        return float(value) if isinstance(value, (int, float)) else 0.0

    def listing(self, *parts: str) -> list[PurePosixPath]:
        folder = PurePosixPath(_key(parts))
        return sorted(p for p in map(PurePosixPath, self._held()) if p.parent == folder)

    def rows(self, file: tuple) -> list[dict]:
        found = self.answer(layout.queries_folder(), *file)
        return found if isinstance(found, list) else []

    def query_error(self, file: tuple, limit: int | None = None) -> str | None:
        found = self.document(layout.queries_folder(), *file)
        return None if found.get(layout.names()["answer"]["error"]) is None else explained(found, limit)

    def query_seconds(self, file: tuple) -> float:
        return self.seconds(layout.queries_folder(), *file)
