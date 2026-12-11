import base64
import contextlib
import json
import shutil
import uuid
from pathlib import Path

import tenant_service_test_support as tenant_services
from catalog_test_support import BOUND_MODEL


class Tenant:
    def __init__(self, data: Path):
        self.root = data / "downloads" / "cli"
        self.catalog = data / "catalog"
        self.calls: list[tuple[str, dict]] = []
        self.data_sources: list[dict] = []
        self.item_connections: list[dict] = []
        self.bindings: list[dict] = []
        self.connections: list[dict] = []
        self.history: list[dict] = []
        self.refresh_status = "Completed"
        self.refresh_error: str | None = None
        self.refreshes = 0
        self.shape = {"tables": [], "columns": [], "measures": [], "relationships": []}
        self.model = {"name": "Shop Semantic Model"}
        self.report = {"datasetId": BOUND_MODEL, "webUrl": "https://app.powerbi.example/report"}
        self.workspace = {"displayName": "Test", "type": "Workspace"}
        self.workspaces: list[dict] = []
        self.capacities: list[dict] = []
        self.schedule: dict = {}
        self.failures: dict[str, dict] = {}
        self.items: dict[str, str] = {}
        self.query = lambda query: []
        self.runs: dict[str, dict] = {}
        self.statuses = 0
        self.sent: list[tuple[str, str, list[dict]]] = []
        self.written: list[Path] = []
        self.onelake: dict[str, str] = {}
        self.kit = None
        self.jobs = []
        self.running = []
        self.shortcuts: list[dict] = []

    def mark(self):
        return None

    def unpacked(self, item_type: str, into: Path) -> Path:
        kind, name, parts = [sent for sent in self.sent if sent[0] == item_type][-1]
        folder = into / f"{name}.{kind}"
        if folder.exists():
            shutil.rmtree(folder)
        for part in parts:
            target = folder / part["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(part["payload"]))
        return folder

    def _subject(self, subject: dict) -> tuple[Path, Path]:
        if subject["kind"] == "project":
            return self.root / "project" / subject["project_kind"] / subject["project"], (
                self.catalog / "projects" / subject["project_kind"] / subject["project"] / ".spotultra"
            )
        if subject["kind"] == "connection":
            return self.root / "non-project" / "sources" / "connections" / subject["connection"], (
                self.catalog / "data-sources" / "connections" / subject["connection"] / ".spotultra"
            )
        return self.root / "non-project" / "design" / "template-preview", self.catalog / "_settings" / "preview" / ".spotultra"

    def _reply(self, run_id: str, step: int, entry: dict) -> dict:
        reply = {"run_id": run_id, "step": step, "status": entry["status"], "values": entry.get("values", {}), "files": [str(f) for f in self.written]}
        return {**reply, "error": entry["error"]} if "error" in entry else reply

    @staticmethod
    def _refused(run_id, step: int, code: str) -> dict:
        return {"run_id": run_id, "step": step, "status": "failed", "values": {}, "files": [], "error": {"code": code}}

    def call(self, tool: str, arguments: dict) -> dict:
        self.written = []
        if "subject" not in arguments:
            return self._reply("inline", 1, self._run(tool, 1, dict(arguments), self.root / "non-project" / tool, None, "inline"))
        subject = json.dumps(arguments["subject"], sort_keys=True)
        step = arguments["step"]
        held = self.runs.get(subject)
        if tool.endswith("_status"):
            self.statuses += 1
            if held is None or held["run_id"] != arguments.get("run_id"):
                return self._refused(arguments.get("run_id"), step, "run_unknown")
            if step not in held["steps"]:
                return self._refused(held["run_id"], step, "step_not_started")
            return held["steps"][step]
        if arguments.get("run_id") is None and not (held is not None and held.get("start_token") == arguments.get("start_token")):
            held = self.runs[subject] = {"run_id": uuid.uuid4().hex, "start_token": arguments.get("start_token"), "steps": {}}
        elif held is None or (arguments.get("run_id") is not None and held["run_id"] != arguments["run_id"]):
            return self._refused(arguments.get("run_id"), step, "run_unknown")
        if step in held["steps"]:
            return self._refused(held["run_id"], step, "step_already_done")
        own = {k: v for k, v in arguments.items() if k not in ("subject", "step", "run_id", "start_token")}
        downloads, work = self._subject(arguments["subject"])
        folder = downloads / "run" / f"{step:03d}"
        entry = self._run(tool, step, own, folder, work, held["run_id"])
        item = own.get("item") or entry.get("values", {}).get("item_id")
        for path in self.written if item else []:
            lasting = downloads / item / path.relative_to(folder)
            lasting.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, lasting)
        reply = held["steps"][step] = self._reply(held["run_id"], step, entry)
        return reply

    def _file(self, folder: Path, parts: tuple, run_id: str, answer=None, error=None, seconds=None, error_code=None) -> None:
        path = folder.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        failed = {"error": error, "error_code": error_code}
        body = {"run_id": run_id, **(failed if error is not None else {"answer": answer}), **({"seconds": seconds} if seconds is not None else {})}
        path.write_text(json.dumps(body))
        self.written.append(path)

    def _run(self, tool: str, step: int, arguments: dict, folder: Path, work, run_id: str) -> dict:
        self.calls.append((tool, {k: v for k, v in arguments.items() if k in ("workspace", "item", "type")}))
        if tool == "deploy_item":
            tenant_services.prepare_deployment(self, arguments, work)
        if tool in self.failures:
            return {"tool": tool, "status": "failed", "values": {}, "error": self.failures[tool]}
        values = {}
        handler = tenant_services.HANDLERS.get(tool)
        if handler is not None:
            values = handler(self, tool, arguments, folder, work, run_id)
        return {"tool": tool, "status": "completed", "values": values}


@contextlib.contextmanager
def serving(tenant: "Tenant"):
    from spotultra.exchange import client

    held = client.connect
    client.connect = lambda mark=None: tenant
    try:
        yield tenant
    finally:
        client.connect = held


def replay(tenant: "Tenant", project_dir: Path, call, command: str = "ship", approved: bool = False):
    from argparse import Namespace

    from spotultra.commands.shared import target
    from spotultra.commands.shared.session import command_run, opening
    from spotultra.exchange import runs

    found = opening.open_project(project_dir)
    args = Namespace(command=command, authorized_by_user=True, approved_by_user=approved, argv=[command], project=str(project_dir))
    work = target.Work(command_run.project_run(found, args), found.report_only)
    with serving(tenant):
        try:
            return call(found, work)
        finally:
            runs.finish()


def drive(argv: list[str], tenant: "Tenant", capsys, authorize: bool = True, rounds: int = 5):
    from spotultra.cli import app

    words = [*argv, "--json"]
    for _ in range(rounds):
        try:
            with serving(tenant):
                app.main(words)
            code = 0
        except SystemExit as stop:
            code = stop.code
        out = capsys.readouterr()
        try:
            printed = json.loads(out.out) if out.out.strip() else None
        except ValueError:
            printed = out.out
        if isinstance(printed, dict) and "needs_user" in printed and authorize:
            words = [w for w in printed["needs_user"]["then"][1:]] + ["--json"]
            continue
        return code, printed, out.err
    raise AssertionError("the command did not finish")
