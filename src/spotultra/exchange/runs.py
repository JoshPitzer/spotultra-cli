import json
import secrets
import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .. import config, textfiles
from ..core import storage
from ..errors import ProjectError, Restart, ServiceError, Uncertain
from . import client, instructions, layout, outcomes, requests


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
    authorized: bool
    approved: bool
    argv: list[str]
    project: Path | None


class Authorization(Protocol):
    def held(self, workspace: str) -> bool: ...

    def record(self, workspace: str) -> None: ...


_open: ContextVar[tuple["Run", ...]] = ContextVar("spotultra_runs", default=())


def finish(complete: bool = True) -> None:
    if complete:
        for run in _open.get():
            run.finish()
    _open.set(())


def _read(subject: layout.Subject) -> dict | None:
    try:
        data = json.loads(textfiles.read(layout.run_file(subject)))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read(role: str, arguments: dict | None = None) -> outcomes.Answers:
    reply = client.connect().call(layout.tool_name(role), dict(arguments or {}))
    if outcomes.status(reply) != "completed":
        raise ServiceError(outcomes.failure(reply))
    return outcomes.Answers(None, 0, reply)


def unsettled(subject: layout.Subject) -> list[tuple[int, str]]:
    k = layout.names()["run"]
    found = _read(subject) or {}
    if found.get(k["finished"]):
        return []
    return [(s[k["step"]], s[k["tool"]]) for s in found.get(k["steps"]) or [] if not s.get(k["settled"])]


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
        self._retain_for_retry = False
        self.subject, self.command, self.given = subject, command, given
        self.arguments = json.loads(json.dumps(arguments, default=str))
        self.authorization, self.forget = authorization, forget
        self.keys = layout.names()["run"]
        self.count, self.rounds, self.decided = 0, 0, {}
        self.replies: dict[int, dict] = {}
        self.calls: client.Client | None = None
        found = _read(subject)
        self.record = found if self._resumes(found) else None
        self.previous = None if self.record is not None else found
        _open.set((*_open.get(), self))

    def _resumes(self, found: dict | None) -> bool:
        k = self.keys
        return found is not None and not found.get(k["finished"]) and found.get(k["command"]) == self.command and found.get(k["arguments"]) == self.arguments

    def _save(self) -> None:
        path = layout.run_file(self.subject)
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_json(path, self.record)

    @contextmanager
    def retry_local_failure(self):
        try:
            yield
        except Exception:
            self._retain_for_retry = True
            raise

    def finish(self) -> None:
        if self._retain_for_retry:
            return
        if self.record is not None and not self.record.get(self.keys["finished"]) and layout.run_file(self.subject).parent.is_dir():
            self.record[self.keys["finished"]] = True
            self._save()

    def _restart(self):
        self.finish()
        return Restart()

    def _client(self) -> client.Client:
        if self.calls is None:
            self.calls = client.connect((self.record or self.previous or {}).get(self.keys["endpoint"]))
        return self.calls

    def _start(self) -> None:
        k = self.keys
        requests.clear(self.subject)
        self.record = {
            k["command"]: self.command,
            k["arguments"]: self.arguments,
            k["run_id"]: None,
            k["start_token"]: secrets.token_hex(int(k["start_token_bytes"])),
            k["endpoint"]: None,
            k["finished"]: False,
            k["steps"]: [],
            k["decisions"]: self.decided,
            k["stage_times"]: {},
        }
        self._save()

    def _steps(self) -> dict[int, dict]:
        return {s[self.keys["step"]]: s for s in (self.record or {}).get(self.keys["steps"]) or []}

    def _value(self, value):
        if not isinstance(value, Later):
            return value
        return outcomes.value(self.replies.get(value.ask.step) or {}, value.key)

    def arguments_of(self, ask: Ask) -> dict:
        names = layout.tools()["arguments"]
        return {names[role]: self._value(value) for role, value in ask.arguments.items() if value is not None}

    def round(self, asks: list[Ask], wait: str | None = None) -> list[outcomes.Answers]:
        self.rounds += 1
        for index, ask in enumerate(asks):
            ask.step = self.count + index + 1
        self.count += len(asks)
        recorded = self._steps()
        fresh = [a for a in asks if a.step not in recorded]
        self._permitted(fresh)
        if fresh and wait:
            time.sleep(instructions.wait(wait))
        found, failure = [], None
        for ask in asks:
            if failure is not None:
                found.append(outcomes.Answers(self.subject, ask.step, None, failure))
                continue
            reply = self._reply(ask, recorded.get(ask.step))
            status = outcomes.status(reply)
            if status == "completed":
                found.append(outcomes.Answers(self.subject, ask.step, reply))
                continue
            self._detail(ask.step, reply)
            if status == "uncertain":
                raise Uncertain(instructions.text("uncertain", step=ask.step, tool=layout.tool_name(ask.tool), error=outcomes.failure(reply)))
            if ask.own and outcomes.is_error(reply, "item_not_found") and self.forget is not None:
                self.forget(ask.own)
                raise ProjectError(instructions.text("item_gone", kind=ask.own, item=ask.arguments.get("item")))
            failure = ServiceError(outcomes.failure(reply))
            found.append(outcomes.Answers(self.subject, ask.step, reply, failure))
        return found

    def _detail(self, step: int, reply: dict) -> None:
        held = outcomes.details(reply)
        if held is not None and self.record is not None:
            self._steps()[step][self.keys["details"]] = held
            self._save()

    def _reply(self, ask: Ask, known: dict | None) -> dict:
        k = self.keys
        current = self.arguments_of(ask)
        digest = requests.digest(ask.request, ask.payload)
        if known is not None:
            if known.get(k["tool"]) != layout.tool_name(ask.tool) or known.get(k["step_arguments"]) != current or known.get(k["digest"]) != digest:
                raise self._restart()
            reply = self._status(ask, current)
        else:
            if self.record is None:
                self._start()
            if ask.payload is not None:
                requests.write_payload(self.subject, ask.payload)
            entry = {k["step"]: ask.step, k["round"]: self.rounds, k["tool"]: layout.tool_name(ask.tool), k["step_arguments"]: current, k["digest"]: digest}
            self.record[k["steps"]].append({**entry, k["settled"]: False, k["applied"]: False})
            self._save()
            reply = self._send(ask, current)
        while outcomes.status(reply) == "running":
            reply = self._status(ask, current)
        self._steps()[ask.step][k["settled"]] = True
        self._save()
        self.replies[ask.step] = reply
        return reply

    def _controls(self, step: int) -> dict:
        controls, k = layout.tools()["controls"], self.keys
        run_id = self.record[k["run_id"]]
        held = {controls["run_id"]: run_id} if run_id else {controls["start_token"]: self.record[k["start_token"]]}
        return {controls["subject"]: self.subject.value, controls["step"]: step, **held}

    def _take(self, reply: dict) -> None:
        k = self.keys
        run_id = outcomes.field(reply, "run_id")
        changed = False
        if run_id and self.record[k["run_id"]] is None:
            self.record[k["run_id"]] = run_id
            changed = True
        mark = self._client().mark()
        if mark and self.record.get(k["endpoint"]) != mark:
            self.record[k["endpoint"]] = mark
            changed = True
        if changed:
            self._save()

    def _send(self, ask: Ask, current: dict) -> dict:
        while True:
            reply = self._client().call(layout.tool_name(ask.tool), {**self._controls(ask.step), **current, **(ask.request or {})})
            if outcomes.is_error(reply, "run_in_progress"):
                self._await_previous(outcomes.field(reply, "run_id"))
                continue
            self._take(reply)
            if outcomes.is_error(reply, "step_already_done"):
                return self._status(ask, current)
            return reply

    def _ask_status(self, tool: str, run_id: str, step: int) -> dict:
        controls = layout.tools()["controls"]
        arguments = {
            controls["subject"]: self.subject.value,
            controls["run_id"]: run_id,
            controls["step"]: step,
            controls["hold_seconds"]: int(layout.tools()["hold_seconds"]),
        }
        return self._client().call(tool, arguments)

    def _status(self, ask: Ask, current: dict) -> dict:
        run_id = self.record[self.keys["run_id"]]
        if run_id is None:
            return self._resubmit(ask, current)
        reply = self._ask_status(layout.status_tool(ask.tool), run_id, ask.step)
        if outcomes.is_error(reply, "step_not_started"):
            return self._resubmit(ask, current)
        if outcomes.is_error(reply, "run_unknown"):
            self._lost(run_id)
        return reply

    def _resubmit(self, ask: Ask, current: dict) -> dict:
        if ask.payload is not None:
            requests.write_payload(self.subject, ask.payload)
        return self._send(ask, current)

    def _lost(self, run_id: str) -> None:
        k = self.keys
        roles = {layout.tool_name(role): role for role in layout.tools()["tools"]}
        sent = [s for s in self.record[k["steps"]] if layout.changes(roles[s[k["tool"]]]) and not s.get(k["applied"])]
        if not sent:
            raise self._restart()
        self.finish()
        raise Uncertain(instructions.text("run_lost", run_id=run_id, step=sent[0][k["step"]], tool=sent[0][k["tool"]]))

    def _await_previous(self, run_id: str | None) -> None:
        k = self.keys
        held = self.previous if self.previous and run_id and self.previous.get(k["run_id"]) == run_id else {}
        steps = [s for s in held.get(k["steps"]) or [] if not s.get(k["settled"])]
        statuses = {layout.tool_name(role): layout.status_tool(role) for role in layout.tools()["tools"] if layout.has_status(role)}
        for step in steps:
            while outcomes.status(self._ask_status(statuses[step[k["tool"]]], run_id, step[k["step"]])) == "running":
                pass
        self.previous = None
        if not steps:
            time.sleep(instructions.wait("status"))

    def _permitted(self, fresh: list[Ask]) -> None:
        foreign = [a.foreign for a in fresh if a.foreign]
        if foreign and not self.given.approved:
            raise ProjectError(instructions.text("approval_needed", items=config.listed(foreign)))
        changing = [a for a in fresh if layout.changes(a.tool)]
        if not changing or self.authorization is None:
            return
        workspace = str(changing[0].arguments.get("workspace"))
        if self.authorization.held(workspace):
            return
        if self.given.authorized:
            self.authorization.record(workspace)
            return
        command = instructions.authorized(instructions.again(self.given.argv, self.given.project), self.given.approved)
        raise instructions.needs_user(self.subject, workspace, [a.change or layout.tool_name(a.tool) for a in changing], command)

    def reviewed(self, key: str, scope: str) -> bool:
        if self.record is None:
            self._start()
        decisions = self.record[self.keys["decisions"]]
        if decisions.get(key) == scope:
            return self.given.approved
        decisions[key] = scope
        self._save()
        return False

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
