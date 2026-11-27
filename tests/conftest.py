import base64
import contextlib
import json
import shutil
import textwrap
import uuid
from pathlib import Path

import pytest

from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import naming as catalog_naming
from spotultra.core.catalog import packaged as catalog_packaged

MODEL = """
name: Shop
expressions:
  Root: '"https://example.invalid/data" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
tables:
  Customer:
    m: '#table(type table [Id = number, Segment = text, SegmentSort = number], {{1, "A", 1}})'
    columns:
      Id: int64 hidden
      Segment: {type: string, sort_by: SegmentSort}
      SegmentSort: int64 hidden
  Order:
    m: '#table(type table [Id = number, CustomerId = number, Amount = number, Shipped = date], {})'
    columns:
      Id: int64
      CustomerId: int64 hidden
      Amount: decimal
      Shipped: date
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])", format: "\\\\$#,0", folder: Sales}
  - {name: Orders, expr: "COUNTROWS(Order)"}
relationships:
  - Order[CustomerId] -> Customer[Id]
"""

REPORT = """
name: Shop Report
pages:
  - name: Overview
    filters: ["Customer[Segment] in A, B"]
    slicers: ['Order[Shipped]', 'Customer[Segment] "Segment"']
    figures: [Revenue, {Orders: Order count}]
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: [Revenue]
        sort: Revenue desc
      - table: Orders
        values: Order[Id], Revenue
        filters: ["Order[Id] not in 0"]
  - name: Detail
    drillthrough: Customer[Segment]
    hidden: true
    visuals:
      - matrix: Heat
        rows: Customer[Segment]
        values: [Orders]
        heatmap: true
"""


PLAIN_NAMES = (
    'semantic_model: "{name}"\nreport: "{name}"\ndiscovery: "{name} Discovery"\nprobe: "{name} Probe"\n'
    'profiling_lakehouse: "lh_{name}"\nprofiling_notebook: "nb_{name}"\nprofiling_pipeline: "pl_{name}"\n'
)


SOURCES_AS_M = [
    {
        "type": "Sql",
        "path": "srv.database.windows.net;Sales",
        "data_source": {"datasourceType": "Sql", "connectionDetails": {"server": "srv.database.windows.net", "database": "Sales"}},
        "source_m": "Sql.Database(Server, Database)",
        "params": {"Server": "srv.database.windows.net", "Database": "Sales"},
        "override": ("Database", "Finance"),
        "text": textwrap.dedent(
            """\
            parameters:
              Server: {about: the server}
              Database: {about: the database}
            params: {Server: srv.database.windows.net, Database: Sales}
            source_m: Sql.Database(Server, Database)
            list_m: 'Table.SelectColumns(Table.SelectRows(Source, each [Kind] = "Table"), {"Name"})'
            table_m: 'Source{[Schema = "dbo", Item = "{{Name}}"]}[Data]'
            """
        ),
    },
    {
        "type": "OData",
        "path": "https://services.example/odata/v4",
        "data_source": {"datasourceType": "OData", "connectionDetails": {"url": "https://services.example/odata/v4"}},
        "source_m": 'OData.Feed(ServiceRoot, null, [Implementation = "2.0"])',
        "params": {"ServiceRoot": "https://services.example/odata/v4", "Top": "0100"},
        "override": ("Top", "250"),
        "text": textwrap.dedent(
            """\
            parameters:
              ServiceRoot: {about: the feed's service root}
              Top: {about: rows read per entity set, type: Number, default: 1000}
            params: {ServiceRoot: "https://services.example/odata/v4", Top: 0100}
            source_m: 'OData.Feed(ServiceRoot, null, [Implementation = "2.0"])'
            list_m: 'Table.SelectColumns(Source, {"Name"})'
            table_m: 'Table.FirstN(Source{[Name = "{{Name}}"]}[Data], Top)'
            """
        ),
    },
    {
        "type": "AzureDataLakeStorage",
        "path": "https://acct.dfs.core.windows.net/silver/crm",
        "data_source": {"datasourceType": "AzureDataLakeStorage", "connectionDetails": {"server": "acct.dfs.core.windows.net", "path": "/silver/crm"}},
        "source_m": 'AzureStorage.DataLake("https://acct.dfs.core.windows.net/silver/crm")',
        "params": {},
        "override": ("Sample", "10"),
        "text": textwrap.dedent(
            """\
            params: {}
            source_m: 'AzureStorage.DataLake("https://acct.dfs.core.windows.net/silver/crm")'
            list_m: 'Table.SelectColumns(Table.SelectRows(Source, each [Extension] = ".csv"), {"Name"})'
            table_m: 'Csv.Document(Source{[Name = "{{Name}}"]}[Content])'
            """
        ),
    },
]


TENANT = "00000000-0000-4000-8000-0000000000cc"
WORKSPACE = "00000000-0000-4000-8000-0000000000aa"
BOUND_MODEL = "00000000-0000-4000-8000-0000000000bb"
MODEL_PROJECT = "00000000-0000-4000-8000-000000000001"
REPORT_PROJECT = "00000000-0000-4000-8000-000000000002"


@pytest.fixture(autouse=True)
def no_catalog_in_reach(tmp_path_factory, monkeypatch) -> Path:
    away = tmp_path_factory.mktemp("cwd")
    monkeypatch.chdir(away)
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(away / "dot"))
    return away


def install_data_folder(base: Path, monkeypatch, tenant: str | None = TENANT, catalog: bool = True) -> Path:
    data = base / "spotultra-data"
    data.mkdir(parents=True, exist_ok=True)
    if catalog:
        (data / "catalog").mkdir(exist_ok=True)
    if tenant:
        (data / "tenant.json").write_text(json.dumps({"tenant_id": tenant}))
    home = base / "dot"
    home.mkdir(exist_ok=True)
    (home / "settings.yaml").write_text(f"mcp:\n  data_root: {data}\n")
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(home))
    return data


def make_project(catalog: Path, kind: str, guid: str, settings: str, directory: Path | None = None) -> Path:
    home = catalog / catalog_layout.PROJECTS_DIR / kind / guid
    home.mkdir(parents=True, exist_ok=True)
    folder = directory or home
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "spotultra.yaml").write_text(f"project: {guid}\n{settings}")
    (home / "project.json").write_text(json.dumps({"project": guid, "kind": kind, "directory": str(folder.resolve())}))
    return folder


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
            source = work / "payload" / arguments["payload"] if "payload" in arguments else None
            parts = [
                {"path": f.relative_to(source).as_posix(), "payload": base64.b64encode(f.read_bytes()).decode(), "payloadType": "InlineBase64"}
                for f in sorted(source.rglob("*") if source else [])
                if f.is_file()
            ]
            self.sent.append((arguments["type"], arguments["display_name"], parts))
        if tool in self.failures:
            return {"tool": tool, "status": "failed", "values": {}, "error": self.failures[tool]}
        values = {}
        held = arguments
        if tool == "read_workspace":
            self._file(folder, ("properties.json",), run_id, self.workspace)
        elif tool == "read_connections":
            self._file(folder, ("list.json",), run_id, self.connections)
        elif tool == "read_model_shape":
            for key, rows in self.shape.items():
                self._file(folder, ("queries", "shape", f"{key}.json"), run_id, rows, seconds=0.1)
        elif tool == "run_queries":
            for entry in held["queries"]:
                failed = self._query(folder, entry, run_id)
                if failed:
                    for fallback in entry.get("fallback") or []:
                        self._query(folder, fallback, run_id)
        elif tool == "deploy_item":
            item = arguments.get("item") or self.items.get(held["display_name"]) or str(uuid.uuid4())
            self.items[held["display_name"]] = item
            values = {"item_id": item, "created": not arguments.get("item")}
            if arguments["type"] == "Report":
                values["url"] = self.report["webUrl"]
            self._file(folder, ("deploy", "status.json"), run_id, {**values, "type": arguments["type"]})
        elif tool == "read_data_sources":
            self._file(folder, ("data-sources", "list.json"), run_id, self.data_sources)
            self._file(folder, ("data-sources", "connections.json"), run_id, self.item_connections)
        elif tool == "bind_connections":
            self.bindings = held["bindings"]
            self._file(folder, ("data-sources", "bindings.json"), run_id, {"bindings": held["bindings"]})
        elif tool == "refresh_model":
            self.refreshes += 1
            made = {"status": self.refresh_status, "id": 100 + self.refreshes, "requestId": f"req-{self.refreshes}", "error": self.refresh_error}
            self.history.insert(0, made)
            self._file(folder, ("refresh", "runs", f"{made['id']}.json"), run_id, made)
            values = {"status": made["status"]}
        elif tool == "read_refresh_history":
            self._file(folder, ("refresh", "history.json"), run_id, self.history)
        elif tool == "read_refresh_schedule":
            self._file(folder, ("refresh", "schedule.json"), run_id, self.schedule)
        elif tool == "read_model":
            self._file(folder, ("model", "properties.json"), run_id, self.model)
        elif tool == "read_report":
            self._file(folder, ("report", "properties.json"), run_id, self.report)
        elif tool == "find_workspaces":
            values = {"matches": [w for w in self.workspaces if w["name"].casefold() == arguments["display_name"].casefold()]}
        elif tool == "list_capacities":
            values = {"capacities": self.capacities}
        elif tool == "write_onelake_file":
            [file] = [f for f in (work / "payload" / arguments["payload"]).rglob("*") if f.is_file()]
            self.onelake[arguments["path"]] = file.read_text()
            values = {"path": arguments["path"]}
        elif tool == "run_item_job":
            from spotultra.core.kit import request as kit_request

            self.jobs.append(arguments)
            given = next(iter(arguments["parameters"].values()))
            if arguments.get("exclusive") and self.running:
                path, held = self.running.pop(0)(arguments)
                if held is not None:
                    self.onelake[path] = json.dumps(held)
                values = {"status": "Completed", "job": str(uuid.uuid4()), "adopted": True}
                self._file(folder, ("jobs", "instance.json"), run_id, values)
                return {"tool": tool, "status": "completed", "values": values}
            request = json.loads(next(text for path, text in self.onelake.items() if given.endswith(path)))
            result = self.kit(request)
            if "source" in request:
                result = {**result, "request_file": given}
            self.onelake[kit_request.result_file(request["run_id"])] = json.dumps(result)
            values = {"status": "Completed", "job": str(uuid.uuid4())}
            self._file(folder, ("jobs", "instance.json"), run_id, values)
        elif tool == "read_onelake_file":
            self._file(folder, ("files", "read.json"), run_id, json.loads(self.onelake[arguments["path"]]))
            values = {"path": arguments["path"]}
        elif tool == "create_shortcut":
            self.shortcuts.append(arguments)
            values = {"path": arguments["path"], "name": arguments["name"]}
        elif tool == "create_workspace":
            values = {"id": str(uuid.uuid4()), "name": arguments["display_name"], "created": True}
            self.workspaces.append({"id": values["id"], "name": values["name"], "capacity": arguments.get("capacity")})
        return {"tool": tool, "status": "completed", "values": values}

    def _query(self, folder: dict, entry: dict, run_id: str) -> bool:
        try:
            rows = self.query(entry["query"])
        except Exception as error:
            self._file(folder, ("queries", *entry["file"].split("/")), run_id, error=str(error), seconds=0.1, error_code=getattr(error, "error_code", None))
            return True
        self._file(folder, ("queries", *entry["file"].split("/")), run_id, rows, seconds=0.1)
        return False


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


@pytest.fixture
def tenant(catalog_root: Path, monkeypatch) -> Tenant:
    from spotultra.exchange import client

    served = Tenant(catalog_root.parent)
    monkeypatch.setattr(client, "connect", lambda mark=None: served)
    return served


def template_rules() -> dict:
    import yaml

    return yaml.safe_load(
        (catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE / "rules.yaml").read_text()
    )


def preview_model():
    from spotultra.core.model import spec

    return spec.load(catalog_packaged.settings_source() / "preview" / "model.yaml", rules=template_rules())[0]


def prebound_catalog(root=None, registry=None, modes=None):
    import yaml

    from spotultra.commands.design.templates.library.catalog import Catalog
    from spotultra.core.model import spec

    home = catalog_content.preview_dir(root) if root is not None else catalog_packaged.settings_source() / "preview"
    data = yaml.safe_load((home / "visual-catalog.yaml").read_text())
    model = spec.load(home / "model.yaml", rules=data["model_rules"])[0]
    return model, Catalog.read(home / "visual-catalog.yaml", model, registry or data["vocabulary"], modes or data["modes"])


def staged_text(box, *, bold=False, background=False):
    return {
        "box": list(box),
        "alignment": "left",
        "typography": {
            "fontFamily": "sans-serif",
            "fontSize": "12pt",
            "fontWeight": "bold" if bold else "normal",
            "transform": "none",
            "character_spacing": "",
        },
        **({"background": list(box), "outline": None} if background else {}),
    }


def staged_slicer(box, mode=None, *, layout=None, field_type="text"):
    return {
        "box": list(box),
        "mode": mode,
        "field_type": field_type,
        "surface": {"background": list(box), "border": None, "radius": 0, "shadow": False, "padding": 0},
        "header": None,
        "items": {"box": list(box), "text": staged_text(box), "radius": 0},
        "slider": None,
        **({"layout": dict(layout)} if layout is not None else {}),
    }


def staged_visual(box, kind="chart"):
    return {
        "box": list(box),
        "kind": kind,
        "visual": {"chart": "bar", "grid": "table", "plain": "scatter"}[kind],
        "palette": [],
        "surface": {"background": list(box), "border": None, "radius": 0, "shadow": False, "padding": 0},
        "title": None,
        "subtitle": None,
        "chart": {"marks": {"transparency": 0, "border": False, "gradient": False}, "axis": None, "legend": None, "labels": None} if kind == "chart" else None,
        "grid": {
            "header": staged_text(box, bold=True, background=True),
            "values": staged_text(box, background=True),
            "alternate": None,
            "total": None,
            "lines": {"horizontal": None, "vertical": None, "width": 0},
            "heatmap": False,
            "columns": [],
        }
        if kind == "grid"
        else None,
    }


@pytest.fixture
def catalog_root(tmp_path: Path, monkeypatch) -> Path:
    install_data_folder(tmp_path, monkeypatch)
    root = Path(catalog_install.create()["catalog"])
    catalog_naming.naming_path(root).write_text(PLAIN_NAMES)
    return root


@pytest.fixture
def workbench(catalog_root: Path) -> Path:
    return catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR


@pytest.fixture
def project_dir(catalog_root: Path) -> Path:
    folder = make_project(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, MODEL_PROJECT, f"name: Shop\nworkspace: {WORKSPACE}\n")
    (folder / "model.yaml").write_text(textwrap.dedent(MODEL))
    return folder


@pytest.fixture
def report_dir(catalog_root: Path) -> Path:
    folder = make_project(
        catalog_root, catalog_layout.INTERACTIVE_REPORTS_DIR, REPORT_PROJECT, f"name: Shop Report\nworkspace: {WORKSPACE}\nmodel: {BOUND_MODEL}\n"
    )
    (folder / "report.yaml").write_text(textwrap.dedent(REPORT))
    return folder


@pytest.fixture
def client_capture():
    from spotultra.core.design import rendering

    def captured(canvas, regions, excludes=()):
        image = rendering.render(canvas, regions, list(excludes))
        assert rendering.inspect_layer(canvas, image, regions, list(excludes))["matches"]
        return image

    return captured
