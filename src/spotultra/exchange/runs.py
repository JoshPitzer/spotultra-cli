import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from ..errors import ProjectError, Restart, ServiceError, Uncertain
from . import client, instructions, journal, layout, outcomes, requests
from .authorization import Authorization, Options, permitted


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


_open: ContextVar[tuple["Run", ...]] = ContextVar("spotultra_runs", default=())


def finish(complete: bool = True) -> None:
    if complete:
        for run in _open.get():
            run.finish()
    _open.set(())


def read(role: str, arguments: dict | None = None) -> outcomes.Answers:
    reply = client.connect().call(layout.tool_name(role), dict(arguments or {}))
    if outcomes.status(reply) != "completed":
        raise ServiceError(outcomes.failure(reply))
    return outcomes.Answers(None, 0, reply)


def unsettled(subject: layout.Subject) -> list[tuple[int, str]]:
    k = layout.names()["run"]
    found = journal.read(subject) or {}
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
        self.journal = journal.Journal(subject, command, arguments)
        self.arguments, self.keys = self.journal.arguments, self.journal.keys
        self.authorization, self.forget = authorization, forget
        self.count, self.rounds = 0, 0
        self.replies: dict[int, dict] = {}
        self.calls: client.Client | None = None
        _open.set((*_open.get(), self))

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
        self.journal.finish()

    def _restart(self):
        self.finish()
        return Restart()

    def _client(self) -> client.Client:
        if self.calls is None:
            self.calls = client.connect((self.record or self.journal.previous or {}).get(self.keys["endpoint"]))
        return self.calls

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
        recorded = self.journal.steps()
        fresh = [a for a in asks if a.step not in recorded]
        permitted(self.subject, self.given, self.authorization, fresh)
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
            self.journal.detail(ask.step, reply)
            if status == "uncertain":
                raise Uncertain(instructions.text("uncertain", step=ask.step, tool=layout.tool_name(ask.tool), error=outcomes.failure(reply)))
            if ask.own and outcomes.is_error(reply, "item_not_found") and self.forget is not None:
                self.forget(ask.own)
                raise ProjectError(instructions.text("item_gone", kind=ask.own, item=ask.arguments.get("item")))
            failure = ServiceError(outcomes.failure(reply))
            found.append(outcomes.Answers(self.subject, ask.step, reply, failure))
        return found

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
                self.journal.start()
            if ask.payload is not None:
                requests.write_payload(self.subject, ask.payload)
            self.journal.begin_step(ask.step, self.rounds, layout.tool_name(ask.tool), current, digest)
            reply = self._send(ask, current)
        while outcomes.status(reply) == "running":
            reply = self._status(ask, current)
        self.journal.settle(ask.step)
        self.replies[ask.step] = reply
        return reply

    def _send(self, ask: Ask, current: dict) -> dict:
        while True:
            reply = self._client().call(layout.tool_name(ask.tool), {**self.journal.controls(ask.step), **current, **(ask.request or {})})
            if outcomes.is_error(reply, "run_in_progress"):
                self._await_previous(outcomes.field(reply, "run_id"))
                continue
            self.journal.take(reply, self._client().mark())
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
        held = self.journal.previous if self.journal.previous and run_id and self.journal.previous.get(k["run_id"]) == run_id else {}
        steps = [s for s in held.get(k["steps"]) or [] if not s.get(k["settled"])]
        statuses = {layout.tool_name(role): layout.status_tool(role) for role in layout.tools()["tools"] if layout.has_status(role)}
        for step in steps:
            while outcomes.status(self._ask_status(statuses[step[k["tool"]]], run_id, step[k["step"]])) == "running":
                pass
        self.journal.previous = None
        if not steps:
            time.sleep(instructions.wait("status"))

    @property
    def record(self) -> dict | None:
        return self.journal.record

    def reviewed(self, key: str, scope: str) -> bool:
        return self.journal.reviewed(key, scope) and self.given.approved

    def decide(self, key: str, compute: Callable[[], object]):
        return self.journal.decide(key, compute)

    def apply(self, answer: outcomes.Answers, action: Callable[[], object]) -> bool:
        return self.journal.apply(answer, action)

    def times(self) -> dict:
        return self.journal.times()

    def add_times(self, stages: dict) -> None:
        self.journal.add_times(stages)
