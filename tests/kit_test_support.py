import base64
import json
import re
from pathlib import Path

import yaml
from exchange_test_support import drive

from spotultra import config, datafiles
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.sources.connection import kit_items, kit_source
from spotultra.core import library, requirement
from spotultra.core import settings as catalog_settings
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.kit import request as kit_request
from spotultra.core.profiling import entries

WS = "00000000-0000-4000-8000-0000000000a3"
ONELAKE = "https://onelake.dfs.fabric.microsoft.com/00000000-0000-4000-8000-0000000000d1/00000000-0000-4000-8000-0000000000d2/Files/silver/crm"
CRM = {
    "id": "11111111-1111-1111-1111-111111111111",
    "displayName": "CRM silver",
    "connectivityType": "ShareableCloud",
    "connectionDetails": {"type": "AzureDataLakeStorage", "path": ONELAKE},
}
SQL = {**CRM, "id": "44444444-4444-4444-4444-444444444444", "connectionDetails": {"type": "SQL", "path": "server.database.windows.net;CRM"}}

KINDS = ["tables", "columns", "keys", "relationships", "values"]


class Lake:
    def __init__(self):
        self.files, self.delta, self.failing, self.raising = {}, {}, None, {}

    def read_text(self, rel):
        if rel in self.raising:
            raise self.raising[rel]
        return self.files.get(rel)

    def put_file(self, rel, text):
        if self.failing and rel.endswith("/" + self.failing):
            raise RuntimeError("the write failed")
        self.files[rel] = text

    def write_rows(self, rel, schema, rows):
        if self.failing and rel.endswith("/" + self.failing):
            raise RuntimeError("the write failed")
        self.delta.setdefault(rel, []).append([{c: r.get(c) for c, _ in schema} for r in rows])
        return len(self.delta[rel]) - 1

    def read_rows(self, rel, version, order):
        rows = list(self.delta[rel][version])
        for column, ascending in reversed(order):
            rows.sort(key=lambda r: (r[column] is not None, r[column]), reverse=not ascending)
        return rows

    def folders(self, rel):
        if rel in self.raising:
            raise self.raising[rel]
        prefix = rel + "/"
        held = [k[len(prefix) :] for k in [*self.files, *self.delta] if k.startswith(prefix)]
        return sorted({k.split("/")[0] for k in held if "/" in k})

    def remove(self, rel):
        prefix = rel + "/"
        self.files = {k: v for k, v in self.files.items() if not k.startswith(prefix)}
        self.delta = {k: v for k, v in self.delta.items() if not k.startswith(prefix)}

    def __getattr__(self, name):
        raise AssertionError(f"the source was touched: {name}")


def _request(step, connection=CRM["id"], refresh=False, joins=None, name="CRM silver", kind="AzureDataLakeStorage", kinds=KINDS):
    details = {"type": kind, "path": f"https://onelake.dfs.fabric.microsoft.com/w/i/Files/{name}"}
    held = kit_request.store(connection, name, details, kinds)
    settings = {"budget": {}, "options": {}}
    return kit_request.body(
        kit_request.run_id(connection, step), "ws", "lh", connection, "Files/x", settings, held, step == "plan", refresh, joins, probe=library.probe()
    )


def _measured(lake, connection=CRM["id"], status="ok", rows=3):
    result = {
        "status": status,
        "tables": [
            {"source": "contact", "item": "Contact", "status": "failed" if status == "partial" else "ok", "rows_total": 4},
            {"source": "account", "item": "Account", "status": "ok", "rows_total": rows},
        ],
        "columns": [{"source": "account", "ordinal": 2, "column_name": "Status"}, {"source": "account", "ordinal": 1, "column_name": "AccountID"}],
        "keys": [{"source": "account", "columns": "AccountID"}],
        "values": [
            {"source": "account", "column_name": "Status", "value": "I", "count": 1},
            {"source": "account", "column_name": "Status", "value": "A", "count": 2},
        ],
    }
    lake.files[kit_request.result_file(kit_request.run_id(connection, "measure"))] = json.dumps(result)


def _result(lake, step, connection=CRM["id"]):
    return json.loads(lake.files[kit_request.result_file(kit_request.run_id(connection, step))])


SOURCE = {
    "crm.Account": {"AccountID": [1, 2, 3], "Status": ["A", "A", "I"]},
    "crm.Contact": {"ContactID": [1, 2, 3, 4], "AccountID": [1, 1, 2, 3], "OwnerAccountID": [1, 2, 9, None], "ParentAccountID": [1, 2, 2, 3]},
}
TYPES = {"AccountID": "int", "ContactID": "int", "OwnerAccountID": "int", "ParentAccountID": "int", "Status": "nvarchar"}
FOREIGN = [("FK_Contact_Account", "AccountID", 1), ("FK_Contact_Owner", "OwnerAccountID", 0)]


def _catalog_answer(kind):
    tables = [
        {"schema_name": "crm", "table_name": t[4:], "table_type": "TABLE", "row_count": len(next(iter(c.values()))), "bytes": 1000} for t, c in SOURCE.items()
    ]
    columns = [
        {"schema_name": "crm", "table_name": t[4:], "column_name": n, "ordinal": i, "data_type": TYPES[n], "nullable": 0 if n.endswith("ID") and i == 1 else 1}
        for t, c in SOURCE.items()
        for i, n in enumerate(c, 1)
    ]
    keys = [
        {"schema_name": "crm", "table_name": t[4:], "constraint_name": "PK", "constraint_type": "PRIMARY KEY", "column_name": next(iter(c)), "ordinal": 1}
        for t, c in SOURCE.items()
    ]
    foreign = [
        {
            "constraint_name": name,
            "schema_name": "crm",
            "table_name": "Contact",
            "column_name": column,
            "ordinal": 1,
            "ref_schema_name": "crm",
            "ref_table_name": "Account",
            "ref_column_name": "AccountID",
            "is_enabled": 1,
            "is_trusted": trusted,
        }
        for name, column, trusted in FOREIGN
    ]
    return {"tables": tables, "columns": columns, "keys": keys, "foreign_keys": foreign}.get(kind, [])


def sql_answer(item, catalog_answer=_catalog_answer):
    name, query = item["name"], item["query"]
    table = next((t for t in SOURCE if f"[{t[4:]}]" in query), None)
    if name.startswith("meta_"):
        return catalog_answer(name[5:])
    held = SOURCE[table] if table else {}
    if "_measures_" in name:
        rows = []
        for col, metric in re.findall(r"\(N'([^']*)', N'([^']*)',", query):
            values = held.get(col, [])
            present = [v for v in values if v is not None]
            metrics = {
                "rows": len(next(iter(held.values()))),
                "nonnull": len(present),
                "nonnull_any": len(present),
                "blank": sum(isinstance(v, str) and not v.strip() for v in present),
                "min_len": min((len(str(v)) for v in present), default=None),
                "max_len": max((len(str(v)) for v in present), default=None),
                "distinct_approx": len(set(present)),
                "distinct": len(set(present)),
                "min": min(present, default=None),
                "max": max(present, default=None),
            }
            value = 0 if metric.startswith("cast_") else metrics.get(metric)
            rows.append({"column_name": col, "measure": metric, "value": str(value) if value is not None else None})
        return rows
    if "_top_" in name:
        return [{"column_name": c, "value": v, "frequency": vs.count(v)} for c, vs in held.items() if f"[{c}]" in query for v in sorted(set(vs), key=str)]
    if name.endswith("_rows"):
        return [{"row_count": len(next(iter(held.values())))}]
    if name.endswith("_orphans"):
        column = next(c for c in ("OwnerAccountID", "ParentAccountID", "AccountID") if f"[{c}]" in query)
        keys = set(SOURCE["crm.Account"]["AccountID"])
        return [{"orphan_rows": sum(1 for v in SOURCE["crm.Contact"][column] if v is not None and v not in keys)}]
    return [{"duplicate_keys": 0, "duplicate_rows": 0}]


def _source_cells():
    notebook = json.loads(base64.b64decode(kit_items.notebook_parts()[0]["payload"]))
    found = {}
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code" and "kit-adapter" not in cell["metadata"].get("tags", []):
            exec("".join(cell["source"]), found)
    return found


class SourceLake:
    def __init__(self):
        self.lake, self.answers, self.asked = Lake(), {}, []

    def __getattr__(self, name):
        return getattr(self.lake, name)

    def list_files(self, rel):
        prefix = rel + "/"
        return [k[len(prefix) :] for k in [*self.answers, *self.lake.files] if k.startswith(prefix) and "/" not in k[len(prefix) :]]

    def read_rows_many(self, rels):
        return {rel: self.answers.get(rel, []) for rel in rels}


def drive_pipeline(cells, lake, body, answer=sql_answer, rounds=40, missing=()):
    cells["request_file"] = kit_request.source_request_file(body["run_id"], body)
    cells["run_request"](lake, body, 0)
    for i in range(1, rounds):
        nxt = json.loads(lake.files[cells["run_file"](body["run_id"], "next")])
        if not nxt:
            break
        for item in nxt:
            lake.asked.append(item["name"])
            if item["name"] not in missing:
                lake.answers[cells["answers_folder"](body["run_id"]) + "/" + item["file"]] = answer(item)
        cells["run_request"](lake, body, i)
    return json.loads(lake.files[kit_request.result_file(body["run_id"])])


def _body(catalog_root, run, size_only, joins=None, refresh=False):
    _, entry = entries.entry(catalog_root, "SQL")
    setup = kit_source.setup(catalog_root, entry, "SQL", "CRM database")
    held = kit_request.store(SQL["id"], "CRM", SQL["connectionDetails"], entries.contents(catalog_root, entry))
    shipped = kit_request.run_settings(yaml.safe_load(config.data_root().joinpath(*datafiles.SETTINGS_FOLDER, "discovery.yaml").read_text()))
    settings = kit_request.kept(shipped, shipped)
    return kit_request.source_body(run, WS, "lh", setup, settings, 1000, size_only, joins or [], held, refresh)


PARENT = {"from": "crm.Contact", "to": "crm.Account", "from_columns": ["ParentAccountID"], "to_columns": ["AccountID"], "origin": "suggested"}


CAPACITY = "00000000-0000-4000-8000-0000000000c1"


def _table(source, item, planned, rows):
    status = "planned" if planned else "ok"
    measured = {"rows_total": None, "rows_profiled": None} if planned else {"rows_total": rows, "rows_profiled": rows}
    return {
        "source": source,
        "item": item,
        "format": "delta",
        "status": status,
        "error": None,
        "sampled": False,
        "size_bytes": 2000,
        "est_scan_bytes": 2000,
        "strategy": "full",
        "plan_note": "read whole",
        **measured,
    }


def _column(source, ordinal, name, data_type, type_class, distinct, low=None, high=None, values=None):
    text = type_class == "string"
    return {
        "source": source,
        "ordinal": ordinal,
        "column_name": name,
        "data_type": data_type,
        "type_class": type_class,
        "nulls": 0,
        "distinct_count": distinct,
        "min_value": low,
        "max_value": high,
        "min_length": 1 if text else None,
        "max_length": 1 if text else None,
        "blank_count": 0 if text else None,
        "listed": values or [],
    }


def _route_measurement(join, unmatched, coverage=1.0):
    return {
        "from_source": join["from"].lower(),
        "from_columns": ",".join(join["from_columns"]),
        "to_source": join["to"].lower(),
        "to_columns": ",".join(join["to_columns"]),
        "from_rows_with_key": 4,
        "matched_rows": 4 - unmatched,
        "to_distinct_keys": 1000,
        "to_keys_referenced": round(coverage * 1000),
        "from_distinct_keys": round(coverage * 1000) + unmatched,
        "type_mismatch": False,
    }


REFRESHED = "2026-11-27T10:00:00Z"


LATER = "2026-11-28T10:00:00Z"


def _kit_of(items, columns, keys, whole, status="ok"):
    values = [{"source": c["source"], "column_name": c["column_name"], "value": v, "count": n} for c in columns for v, n in c["listed"]]
    columns = [{k: v for k, v in c.items() if k != "listed"} for c in columns]
    store, measured = {}, {}

    def run(request):
        planned, joined, held = request["budget"]["size_only"], request["budget"]["joins_only"], request["store"]["connection"]
        if planned and not request["refresh"] and held in store:
            return {**store[held], "run_id": request["run_id"]}
        tables = [_table(source, item, planned, rows) for source, item, rows in items]
        if planned:
            return {"run_id": request["run_id"], "status": "ok", "tables": tables}
        if joined:
            pairs = [((j["from"], *j["from_columns"], j["to"], *j["to_columns"]), j) for j in request["joins"]]
            checked = [_route_measurement(j, 0, whole[key]) if key in whole else _route_measurement(j, 2) for key, j in pairs]
            profiled, earlier = {**measured[held], "relationships": checked}, store.get(held)
            if profiled["status"] == "partial" and earlier and earlier["stored"]["status"] == "ok":
                record = {**earlier["stored"], "attempt": {"refreshed_utc": LATER, "status": "partial"}}
                store[held] = {**earlier, "stored": record}
                return {**profiled, "stored": record, "run_id": request["run_id"]}
            store[held] = {**profiled, "stored": {"refreshed_utc": REFRESHED, "status": profiled["status"]}}
            return {**store[held], "run_id": request["run_id"]}
        status = run.status
        if status == "partial":
            tables[-1] = {**tables[-1], "status": "failed", "error": "boom"}
        measured[held] = {"run_id": request["run_id"], "status": status, "tables": tables, "columns": columns, "keys": keys, "values": values}
        return measured[held]

    run.status = status
    return run


def _crm_kit(status="ok"):
    return _kit_of(
        [("account", "Account", 3), ("contact", "Contact", 4)],
        [
            _column("account", 1, "AccountID", "int", "numeric", 3, "1", "3"),
            _column("account", 2, "Status", "string", "string", 2, "A", "I", [["A", 2], ["I", 1]]),
            _column("contact", 1, "ContactID", "bigint", "numeric", 4, "1", "4"),
            _column("contact", 2, "AccountID", "bigint", "numeric", 3, "1", "3"),
        ],
        [{"source": "account", "columns": "AccountID"}, {"source": "contact", "columns": "ContactID"}],
        {("Contact", "AccountID", "Account", "AccountID"): 1.0},
        status,
    )


def _fabric(tenant, *listed):
    tenant.workspace = {"id": WS, "displayName": "Profiling", "type": "Workspace", "capacityId": CAPACITY}
    tenant.capacities = [{"id": CAPACITY, "name": "Trial", "sku": "FTL64", "state": "Active"}]
    tenant.connections = list(listed)
    tenant.kit = _crm_kit()


def _add(tenant, capsys, given, data_source):
    code, printed, err = drive(["connection", "add", given["id"], "--data-source", data_source], tenant, capsys)
    assert code == 0, err
    root = catalog_roots.catalog_root()
    if not requirement.naming(root, printed["data_source"]):
        requirement.create(root, "Sales", [printed["data_source"]])


def _source(tenant, capsys, given, name):
    datasource_cmd.run("new", None, name, "files", None, None, None, None)
    _add(tenant, capsys, given, name)


def _tools(tenant):
    return [tool for tool, _ in tenant.calls]


def _run_settings() -> dict:
    return kit_request.flat_settings(catalog_settings.discovery(catalog_roots.catalog_root()))


def _home(root: Path) -> Path:
    return root / catalog_layout.PROFILING_DIR


def _user(root: Path) -> Path:
    return _home(root) / catalog_layout.PROFILING_USER_DIR


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data))


def _add_user(root: Path, name: str, source: dict, kind: str | None = None, entry: dict | None = None) -> None:
    _write(_user(root) / f"{name}.json", source)
    if kind:
        manifest = json.loads((_user(root) / "manifest.json").read_text())
        manifest["connectors"][kind] = entry or {"source": name, "slot": {"type": "MySqlSource"}, "structure": "tabular", "proven": False}
        _write(_user(root) / "manifest.json", manifest)
