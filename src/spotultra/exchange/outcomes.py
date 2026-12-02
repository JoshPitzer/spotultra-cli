import json
from pathlib import Path

from .. import config, textfiles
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


def details(reply: dict) -> dict | None:
    found = field(reply, "error")
    held = found.get(layout.tools()["reply"]["details"]) if isinstance(found, dict) else None
    return held if isinstance(held, dict) and held else None


def failure(reply: dict) -> str:
    code, message = error(reply)
    shown, held = message or str(code), details(reply)
    if held is None:
        return shown
    lines = (instructions.text("service_detail_line", name=k, value=v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in held.items())
    return instructions.text("service_detail", message=shown, lines=config.listed(lines))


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


def _comparison(path: str) -> str:
    return path.replace("\\", str(layout.names()["answer"]["separator"]))


def _key(parts: tuple[str, ...]) -> str:
    return _comparison(str(layout.names()["answer"]["separator"]).join(parts))


def _matches(path: str, key: str) -> bool:
    return path == key or path.endswith(str(layout.names()["answer"]["separator"]) + key)


class Answers:
    def __init__(self, subject: layout.Subject | None, step: int, reply: dict | None, failure: ServiceError | None = None):
        self.subject, self.step, self.reply, self.failure = subject, step, reply, failure

    def ok(self) -> "Answers":
        if self.failure is not None:
            raise self.failure
        return self

    def _files(self) -> list[str]:
        found = field(self.ok().reply or {}, "files")
        return [str(f) for f in found] if isinstance(found, list) else []

    def _path(self, parts: tuple[str, ...]) -> Path | None:
        key = _key(parts)
        return next((Path(f) for f in self._files() if _matches(_comparison(f), key)), None)

    def file(self, *parts: str) -> Path | None:
        return self._path(parts)

    @property
    def values(self) -> dict:
        return values(self.ok().reply or {})

    def value(self, role: str):
        return value(self.ok().reply or {}, role)

    def exists(self, *parts: str) -> bool:
        path = self._path(parts)
        return path is not None and path.is_file()

    def document(self, *parts: str) -> dict:
        path = self._path(parts)
        if path is None:
            raise ServiceError(instructions.text("answer_unreadable", path=_key(parts), error=instructions.text("answer_missing")))
        try:
            data = json.loads(textfiles.read(path))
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
        key, separator = _key(parts), str(layout.names()["answer"]["separator"])
        return sorted(Path(f) for f in self._files() if _matches(_comparison(f).rpartition(separator)[0], key))

    def rows(self, file: tuple) -> list[dict]:
        found = self.answer(layout.queries_folder(), *file)
        return found if isinstance(found, list) else []

    def query_error(self, file: tuple, limit: int | None = None) -> str | None:
        found = self.document(layout.queries_folder(), *file)
        return None if found.get(layout.names()["answer"]["error"]) is None else explained(found, limit)

    def query_seconds(self, file: tuple) -> float:
        return self.seconds(layout.queries_folder(), *file)
