import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..core import storage
from ..errors import ProjectError, ServiceError, Uncertain
from . import instructions, layout, outcomes, requests


@dataclass(eq=False)
class Ask:
    tool: str
    arguments: dict = field(default_factory=dict)
    request: dict | None = None
    payload: tuple[str, list[dict]] | None = None
    own: str | None = None
    foreign: str | None = None
    change: str | None = None
    step: int = 0


@dataclass(frozen=True)
class Later:
    ask: Ask
    key: str


@dataclass(frozen=True)
class Options:
    run_id: str | None
    authorized: bool
    approved: bool
    argv: list[str]
    project: Path | None


class Authorization(Protocol):
    def held(self, workspace: str) -> bool: ...

    def record(self, workspace: str) -> None: ...


def options(args, project: Path | None) -> Options:
    return Options(
        getattr(args, instructions.dest("run_id"), None),
        bool(getattr(args, instructions.dest("authorized"), False)),
        bool(getattr(args, instructions.dest("approved"), False)),
        list(getattr(args, instructions.ARGV, None) or []),
        project,
    )


class Run:
    def __init__(
        self,
        subject: layout.Subject,
        command: str,
        arguments: dict,
        given: Options,
        authorization: Authorization | None = None,
        forget: Callable[[str], None] | None = None,
    ):
        self.subject, self.command, self.given = subject, command, given
        self.arguments = json.loads(json.dumps(arguments, default=str))
        self.authorization, self.forget = authorization, forget
        self.keys = layout.names()["run"]
        self.count, self.rounds, self.decided = 0, 0, {}
        self.record = self._read() if given.run_id else None
        self.outcome = outcomes.read(subject) if given.run_id else {}
        if given.run_id:
            self._resume(given.run_id)

    def _read(self) -> dict | None:
        try:
            data = json.loads(layout.run_file(self.subject).read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _save(self) -> None:
        path = layout.run_file(self.subject)
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_json(path, self.record)

    def _resume(self, given: str) -> None:
        k = self.keys
        if self.record is None:
            raise ProjectError(instructions.text("run_not_this", run_id=given, reason=instructions.text("reason_no_record")))
        if self.record.get(k["command"]) != self.command or self.record.get(k["arguments"]) != self.arguments:
            raise ProjectError(instructions.text("run_other_command", run_id=given, command=self.record.get(k["command"])))
        if outcomes.run_id(self.outcome) != given:
            raise ProjectError(instructions.text("run_not_this", run_id=given, reason=instructions.text("reason_outcome")))
        if self.record.get(k["run_id"]) is None:
            self.record[k["run_id"]] = given
            self._save()
        elif self.record[k["run_id"]] != given:
            raise ProjectError(instructions.text("run_not_this", run_id=given, reason=instructions.text("reason_record")))

    def _start(self) -> None:
        k = self.keys
        requests.clear(self.subject)
        self.record = {
            k["command"]: self.command,
            k["arguments"]: self.arguments,
            k["run_id"]: None,
            k["start_token"]: secrets.token_hex(int(k["start_token_bytes"])),
            k["steps"]: [],
            k["decisions"]: self.decided,
            k["stage_times"]: {},
        }
        self._save()

    def _steps(self) -> dict[int, dict]:
        return {s[self.keys["step"]]: s for s in (self.record or {}).get(self.keys["steps"]) or []}

    def _entry(self, ask: Ask) -> dict | None:
        return outcomes.entry(self.outcome, ask.step) if self.given.run_id else None

    def _value(self, value):
        if not isinstance(value, Later):
            return value
        entry = self._entry(value.ask)
        if entry is not None and outcomes.status(entry) == "completed":
            found = outcomes.value(entry, value.key)
            if found is not None:
                return found
        return instructions.placeholder(value.ask.step, value.key)

    def arguments_of(self, ask: Ask) -> dict:
        names = layout.tools()["arguments"]
        return {names[role]: self._value(value) for role, value in ask.arguments.items() if value is not None}

    @staticmethod
    def _same(recorded: dict, current: dict) -> bool:
        if set(recorded) != set(current):
            return False
        held = set(layout.tools()["placeholder"].values())
        return all(recorded[k] == current[k] or (isinstance(recorded[k], dict) and set(recorded[k]) == held) for k in recorded)

    def round(self, asks: list[Ask], wait: str | None = None) -> list[outcomes.Answers]:
        self.rounds += 1
        for index, ask in enumerate(asks):
            ask.step = self.count + index + 1
        self.count += len(asks)
        recorded = self._steps()
        fresh = [a for a in asks if a.step not in recorded]
        self._permitted(fresh)
        k = self.keys
        for ask in asks:
            current = self.arguments_of(ask)
            digest = requests.digest(ask.request, ask.payload)
            known = recorded.get(ask.step)
            if known is not None:
                if (
                    known.get(k["tool"]) != layout.tool_name(ask.tool)
                    or not self._same(known.get(k["step_arguments"]) or {}, current)
                    or known.get(k["digest"]) != digest
                ):
                    raise ProjectError(instructions.text("changed", step=ask.step, tool=layout.tool_name(ask.tool)))
                continue
            if self.record is None:
                self._start()
            name = requests.write(self.subject, ask.step, layout.tool_name(ask.tool), ask.request, ask.payload)
            self.record[k["steps"]].append(
                {
                    k["step"]: ask.step,
                    k["round"]: self.rounds,
                    k["tool"]: layout.tool_name(ask.tool),
                    k["step_arguments"]: current,
                    k["request"]: name,
                    k["digest"]: digest,
                    k["applied"]: False,
                }
            )
            self._save()
        return self._answers(asks, wait)

    def _permitted(self, fresh: list[Ask]) -> None:
        foreign = [a.foreign for a in fresh if a.foreign]
        if foreign and not self.given.approved:
            raise ProjectError(instructions.text("approval_needed", items=str(layout.texts()["joins"]["items"]).join(foreign)))
        changing = [a for a in fresh if layout.changes(a.tool)]
        if not changing or self.authorization is None:
            return
        workspace = str(changing[0].arguments.get("workspace"))
        if self.authorization.held(workspace):
            return
        if self.given.authorized:
            self.authorization.record(workspace)
            return
        run_id = (self.record or {}).get(self.keys["run_id"])
        command = instructions.authorized(instructions.again(self.given.argv, self.given.project), run_id, self.given.approved)
        raise instructions.needs_user(self.subject, workspace, [a.change or layout.tool_name(a.tool) for a in changing], command)

    def _answers(self, asks: list[Ask], wait: str | None) -> list[outcomes.Answers]:
        found, pending, failure = [], [], None
        for ask in asks:
            if failure is not None:
                found.append(outcomes.Answers(self.subject, ask.step, None, failure))
                continue
            entry = self._entry(ask)
            if entry is None:
                pending.append((ask, None))
                continue
            if outcomes.field(entry, "tool") != layout.tool_name(ask.tool):
                raise ProjectError(instructions.text("run_not_this", run_id=self.given.run_id, reason=instructions.text("reason_tool", step=ask.step)))
            status = outcomes.status(entry)
            if status == "running":
                pending.append((ask, entry))
            elif status == "completed":
                found.append(outcomes.Answers(self.subject, ask.step, entry))
            elif status == "uncertain":
                raise Uncertain(instructions.text("uncertain", step=ask.step, tool=layout.tool_name(ask.tool), error=outcomes.error(entry)[1]))
            else:
                code, message = outcomes.error(entry)
                if ask.own and outcomes.is_error(entry, "item_not_found") and self.forget is not None:
                    self.forget(ask.own)
                    raise ProjectError(instructions.text("item_gone", kind=ask.own, item=ask.arguments.get("item")))
                failure = ServiceError(message or str(code))
                found.append(outcomes.Answers(self.subject, ask.step, entry, failure))
        if pending:
            raise self._pause(pending, wait)
        return found

    def _pause(self, pending: list[tuple[Ask, dict | None]], wait: str | None):
        steps = []
        for ask, entry in pending:
            if entry is None:
                steps.append({"step": ask.step, "tool": layout.tool_name(ask.tool), "arguments": self.arguments_of(ask)})
            else:
                steps.append({"step": ask.step, "tool": layout.status_tool(ask.tool), "arguments": {}, "of": layout.tool_name(ask.tool)})
        running = any(entry is not None for _, entry in pending)
        seconds = instructions.wait("status") if running else (instructions.wait(wait) if wait else None)
        k = self.keys
        run_id = self.record.get(k["run_id"])
        first = (self.record.get(k["steps"]) or [{}])[0].get(k["step"])
        command = instructions.then(instructions.again(self.given.argv, self.given.project), run_id, first)
        return instructions.needs_mcp(self.subject, run_id, self.record[k["start_token"]], steps, seconds, command)

    def decide(self, key: str, compute: Callable[[], object]):
        store = self.record.setdefault(self.keys["decisions"], {}) if self.record is not None else self.decided
        if key not in store:
            store[key] = compute()
            if self.record is not None:
                self._save()
        return store[key]

    def apply(self, answer: outcomes.Answers, action: Callable[[], object]) -> bool:
        step = self._steps().get(answer.step)
        if step is None or step.get(self.keys["applied"]):
            return False
        action()
        step[self.keys["applied"]] = True
        self._save()
        return True

    def times(self) -> dict:
        return dict((self.record or {}).get(self.keys["stage_times"]) or {})

    def add_times(self, stages: dict) -> None:
        if self.record is None:
            return
        held = self.record.setdefault(self.keys["stage_times"], {})
        for name, seconds in stages.items():
            held[name] = held.get(name, 0.0) + seconds
        self._save()
