import json
import secrets
from collections.abc import Callable

from .. import textfiles
from ..core import storage
from . import layout, outcomes, requests


def read(subject: layout.Subject) -> dict | None:
    try:
        data = json.loads(textfiles.read(layout.run_file(subject)))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Journal:
    def __init__(self, subject: layout.Subject, command: str, arguments: dict):
        self.subject, self.command = subject, command
        self.arguments = json.loads(json.dumps(arguments, default=str))
        self.keys = layout.names()["run"]
        self.decided = {}
        found = read(subject)
        self.record = found if self._resumes(found) else None
        self.previous = None if self.record is not None else found

    def _resumes(self, found: dict | None) -> bool:
        k = self.keys
        return found is not None and not found.get(k["finished"]) and found.get(k["command"]) == self.command and found.get(k["arguments"]) == self.arguments

    def save(self) -> None:
        path = layout.run_file(self.subject)
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_json(path, self.record)

    def start(self) -> None:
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
        self.save()

    def steps(self) -> dict[int, dict]:
        return {s[self.keys["step"]]: s for s in (self.record or {}).get(self.keys["steps"]) or []}

    def detail(self, step: int, reply: dict) -> None:
        held = outcomes.details(reply)
        if held is not None and self.record is not None:
            self.steps()[step][self.keys["details"]] = held
            self.save()

    def controls(self, step: int) -> dict:
        controls, k = layout.tools()["controls"], self.keys
        run_id = self.record[k["run_id"]]
        held = {controls["run_id"]: run_id} if run_id else {controls["start_token"]: self.record[k["start_token"]]}
        return {controls["subject"]: self.subject.value, controls["step"]: step, **held}

    def decide(self, key: str, compute: Callable[[], object]):
        store = self.record.setdefault(self.keys["decisions"], {}) if self.record is not None else self.decided
        if key not in store:
            store[key] = compute()
            if self.record is not None:
                self.save()
        return store[key]

    def apply(self, answer: outcomes.Answers, action: Callable[[], object]) -> bool:
        step = self.steps().get(answer.step)
        if step is None or step.get(self.keys["applied"]):
            return False
        action()
        step[self.keys["applied"]] = True
        self.save()
        return True

    def times(self) -> dict:
        return dict((self.record or {}).get(self.keys["stage_times"]) or {})

    def add_times(self, stages: dict) -> None:
        if self.record is None:
            return
        held = self.record.setdefault(self.keys["stage_times"], {})
        for name, seconds in stages.items():
            held[name] = held.get(name, 0.0) + seconds
        self.save()

    def finish(self) -> None:
        if self.record is not None and not self.record.get(self.keys["finished"]) and layout.run_file(self.subject).parent.is_dir():
            self.record[self.keys["finished"]] = True
            self.save()

    def reviewed(self, key: str, scope: str) -> bool:
        if self.record is None:
            self.start()
        decisions = self.record[self.keys["decisions"]]
        if decisions.get(key) == scope:
            return True
        decisions[key] = scope
        self.save()
        return False

    def begin_step(self, step: int, round_number: int, tool: str, arguments: dict, digest: str) -> None:
        k = self.keys
        entry = {k["step"]: step, k["round"]: round_number, k["tool"]: tool, k["step_arguments"]: arguments, k["digest"]: digest}
        self.record[k["steps"]].append({**entry, k["settled"]: False, k["applied"]: False})
        self.save()

    def settle(self, step: int) -> None:
        self.steps()[step][self.keys["settled"]] = True
        self.save()

    def take(self, reply: dict, mark) -> None:
        k = self.keys
        run_id = outcomes.field(reply, "run_id")
        changed = False
        if run_id and self.record[k["run_id"]] is None:
            self.record[k["run_id"]] = run_id
            changed = True
        if mark and self.record.get(k["endpoint"]) != mark:
            self.record[k["endpoint"]] = mark
            changed = True
        if changed:
            self.save()
