import json

import pytest
import yaml
from catalog_test_support import MODEL_PROJECT, SOURCES_AS_M, WORKSPACE
from exchange_test_support import drive, replay
from pbip_test_support import published_tree
from text_test_support import read_utf8

from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening
from spotultra.commands.sources import discover
from spotultra.core import mcode
from spotultra.core.discovery import models
from spotultra.errors import ServiceError

SOURCE = "source: {template: adls-csv, params: {SourceUrl: u}}"


class Source:
    def __init__(self):
        self.fail, self.listed, self.broken, self.columns = set(), [{"Name": "T"}], {}, {}

    def _failed(self, contribution):
        return [{"Item": p, "Failed": contribution, "Message": m[contribution]} for p, m in self.broken.items() if contribution in m]

    def _read(self, contribution):
        return [p for p in range(len(self.listed)) if contribution not in self.broken.get(p, {})]

    def __call__(self, query):
        kind = next((k for k in ("presence", "sample", "joins", "stats", "tables") if k in self.fail and self._is(k, query)), None)
        if kind:
            raise Exception(f"{kind} query rejected")
        if query == f"EVALUATE '{models.TABLES}'":
            return self.listed
        if query == f"EVALUATE '{models.SCHEMA}'":
            found = [
                {"Item": p, "Name": c, "Position": i, "TypeName": "Text.Type"} for p in self._read("schema") for i, c in enumerate(self.columns.get(p, ["Id"]))
            ]
            return found + self._failed("schema")
        if query == f"EVALUATE '{models.ROWS}'":
            return [{"Item": p, "Rows": 2} for p in self._read("rows")] + self._failed("rows")
        if query.startswith(f"EVALUATE FILTER('{models.VALUES}'"):
            return self._failed("values")
        if query == f"EVALUATE '{models.TIMES}'":
            return self._failed("times")
        if query == f"EVALUATE '{models.PAIRS}'":
            return self._failed("pairs")
        return []

    @staticmethod
    def _is(kind, query):
        return {
            "presence": '"present"' in query,
            "sample": '"sample"' in query,
            "stats": '"nonblank"' in query,
            "joins": "UNION" in query or "ROW(" in query,
            "tables": query == f"EVALUATE '{models.TABLES}'",
        }[kind]


def _settings(project_dir, source=SOURCE, more=""):
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\n{source}\n{more}")


@pytest.fixture
def fake(project_dir, tenant):
    source = Source()
    tenant.query = source
    _settings(project_dir)
    return source


def _changes(tenant):
    return [tool for tool, _ in tenant.calls if tool in ("deploy_item", "refresh_model")]


def _discover(tenant, project_dir, log=lambda s: None):
    return replay(tenant, project_dir, lambda project, work: discover.run(project, work, log), command="discover")


def test_discover_prints_the_model_guide_after_the_draft(project_dir, fake, tenant):
    lines = []
    _discover(tenant, project_dir, lines.append)
    assert lines[-1].startswith("## model.yaml") and "## checks.yaml" not in lines[-1] and "source template: adls-csv" in lines[-1]
    assert lines[-2].startswith("model draft: ")


@pytest.mark.parametrize("limit", [0, 100, 250])
def test_catalog_listing_threshold_controls_value_lists_and_hint_samples(project_dir, fake, tenant, catalog_root, limit):
    path = catalog_root / "_settings" / "discovery.yaml"
    discovery = yaml.safe_load(path.read_text())
    discovery["profiling"]["options"]["listed_values"] = limit
    path.write_text(yaml.safe_dump(discovery))
    queries = []

    def capture(query):
        queries.append(query)
        if fake._is("stats", query):
            return [{"Item": 0, "Column": "Id", "min": "10", "max": "20"}]
        return fake(query)

    tenant.query = capture
    result = _discover(tenant, project_dir)
    assert any(f"DISTINCTCOUNT('_Values'[Value]) <= {limit}," in query for query in queries)
    sampled = [query for query in queries if fake._is("sample", query)]
    if limit:
        assert len(sampled) == 1 and f"SAMPLE({limit}, VALUES('_Values'[Value])" in sampled[0]
    else:
        assert sampled == []
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert saved["tables"][0]["columns"][0]["parses_as"] == "integer (100%)"
    assert f"threshold for listing distinct values: {limit}" in read_utf8(project_dir / "profile.md")
    assert result["tables"] == 1


def test_profile_markdown_preserves_distinct_long_minimum_and_maximum(project_dir, fake, tenant):
    prefix = "界" * 300 + "|"
    low, high = prefix + "A", prefix + "Z"

    def source(query):
        if fake._is("stats", query):
            return [{"Item": 0, "Column": "Id", "min": low, "max": high}]
        return fake(query)

    tenant.query = source
    _discover(tenant, project_dir)
    lines = read_utf8(project_dir / "profile.md").splitlines()
    [row] = [line for line in lines if line.startswith("| Id |")]
    minimum, maximum = row.split(" | ")[5:7]
    assert [json.loads(minimum), json.loads(maximum)] == [low, high]


def test_profile_markdown_lists_every_collected_value_and_count(project_dir, fake, tenant):
    fake.columns[0] = ["Status"]
    label = "Awaiting review, " + "界" * 125

    def source(query):
        if query == f"EVALUATE '{models.ROWS}'":
            return [{"Item": 0, "Rows": 10}]
        if fake._is("stats", query):
            return [{"Item": 0, "Column": "Status", "nonblank": 10, "distinct": 2, "values": f"{label}\t9\tPendng\t1"}]
        return fake(query)

    tenant.query = source
    _discover(tenant, project_dir)
    lines = read_utf8(project_dir / "profile.md").splitlines()
    [row] = [line for line in lines if line.startswith("| Status |")]
    assert row.endswith(f'| "{label}" (9), Pendng (1) |')


def test_first_run_records_the_refresh_and_profile(project_dir, fake, tenant):
    result = _discover(tenant, project_dir)
    known = state.item(opening.open_project(project_dir), "discovery")
    assert _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"] and "resumed" not in result
    assert (known["refresh_id"], known["refresh_request_id"], known["profiled_refresh_id"]) == (102, "req-2", 102)
    assert known["listed"] == [{"Name": "T"}] and [a.get("item") for t, a in tenant.calls if t == "deploy_item"] == [None, known["item_id"]]
    assert result["model_id"] == known["item_id"] == tenant.items["Shop Discovery"]


def test_rerun_after_success_refreshes_again(project_dir, fake, tenant):
    _discover(tenant, project_dir)
    tenant.calls.clear()
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]


def test_failed_query_after_refresh_resumes_without_deploy_or_refresh(project_dir, fake, tenant):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    assert not (project_dir / "profile.md").exists()
    fake.fail.clear()
    tenant.calls.clear()
    result = _discover(tenant, project_dir)
    assert _changes(tenant) == [] and result["resumed"] == "resumed from refresh 102"
    assert (project_dir / "profile.md").exists()
    tenant.calls.clear()
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]


def test_failed_list_query_after_the_first_refresh_resumes_with_the_second_pass(project_dir, fake, tenant):
    fake.fail.add("tables")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"] and not (project_dir / "profile.md").exists()
    fake.fail.clear()
    tenant.calls.clear()
    result = _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"] and result["resumed"] == "resumed from refresh 101"
    assert state.item(opening.open_project(project_dir), "discovery")["profiled_refresh_id"] == 102


def test_changed_definition_does_not_resume(project_dir, fake, tenant):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    fake.fail.clear()
    tenant.calls.clear()
    _settings(project_dir, "source: {template: adls-csv, params: {SourceUrl: u}, sample_rows: 10}")
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]


def test_missing_item_does_not_resume(project_dir, fake, tenant, capsys):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    fake.fail.clear()
    tenant.failures["run_queries"] = {"code": "item_not_found", "message": "gone"}
    code, _, err = drive(["discover", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "no longer in the tenant" in err
    assert "item_id" not in state.item(opening.open_project(project_dir), "discovery")
    tenant.failures.clear()
    tenant.calls.clear()
    result = _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"] and "resumed" not in result
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel"})


@pytest.mark.parametrize(
    ("failing", "note"), [("sample", "type hints unavailable: sample query rejected"), ("presence", "type hints unavailable: presence query rejected")]
)
def test_hint_queries_are_best_effort(project_dir, fake, tenant, failing, note):
    fake.fail.add(failing)
    result = _discover(tenant, project_dir)
    assert result["notes"] == [note]
    assert note in read_utf8(project_dir / "profile.md")
    assert json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())["notes"] == [note]


def test_ambiguous_sku_parents_are_reported_without_drafting_a_relationship(project_dir, fake, tenant):
    fake.listed = [{"Name": name} for name in ("Orders", "Products", "ArchivedProducts")]
    fake.columns = {0: ["sku"], 1: ["SKU"], 2: ["SKU"]}

    def read(query):
        if query == f"EVALUATE '{models.ROWS}'":
            return [{"Item": i, "Rows": n} for i, n in enumerate((5, 2, 3))]
        if fake._is("stats", query):
            return [
                {"Item": i, "Column": names[0], "nonblank": n, "distinct": d}
                for (i, names), n, d in zip(fake.columns.items(), (5, 2, 3), (2, 2, 3), strict=True)
            ]
        if "EXCEPT(" in query:
            return [{"i": i, "orphans": count} for i, count in enumerate((0, 0, 1))]
        return fake(query)

    tenant.query = read
    result = _discover(tenant, project_dir)
    assert result["joins"] == 0
    [note] = result["notes"]
    assert all(endpoint in note for endpoint in ("Orders[sku]", "Products[SKU]", "ArchivedProducts[SKU]"))
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert saved["joins"] == [] and saved["notes"] == [note]
    assert note in read_utf8(project_dir / "profile.md")


@pytest.mark.parametrize("tail,expected", [(["D"], True), (["A"], False), ([None], False)])
def test_sampled_parent_gets_a_targeted_full_key_check(project_dir, fake, tenant, tmp_path, tail, expected):
    _settings(project_dir, "source: {template: adls-csv, params: {SourceUrl: u}, sample_rows: 2}")
    fake.listed = [{"Name": "Orders"}, {"Name": "Products"}]
    fake.columns = {0: ["SKU"], 1: ["SKU"]}
    captured = []
    parent = ["A", "C", "B", *tail]

    def read(query):
        if fake._is("stats", query):
            return [{"Item": i, "Column": "SKU", "nonblank": 2, "distinct": i + 1} for i in range(2)]
        if "EXCEPT(" in query:
            captured.append(query)
            return [{"i": 0, "orphans": int("B" not in parent), "parent_key_verified": None not in parent and len(set(parent)) == len(parent)}]
        return fake(query)

    tenant.query = read
    result = _discover(tenant, project_dir)
    assert result["joins"] == int(expected)
    assert len(captured) == 1 and "'_ParentKeys'" in captured[0] and "COUNTROWS(__parent) = COUNTROWS(__keys)" in captured[0]
    folder = opening.open_project(project_dir).work / "discovery"
    definition = (published_tree(folder / "SemanticModel", tmp_path) / "definition" / "tables" / "_ParentKeys.tmdl").read_text()
    assert 'Table.SelectColumns(SourceItem1, {"SKU"})' in definition and "SourceItem0" not in definition
    assert _changes(tenant).count("refresh_model") == 3


@pytest.mark.parametrize(
    "outcome,expected",
    [
        ("match", "verified"),
        ("orphans", "failed"),
        ("duplicate", "failed"),
        ("blank", "failed"),
        ("missing", "unverified"),
        ("type", "failed"),
        ("error", "unverified"),
    ],
)
def test_documented_mapping_is_verified_and_cited_in_cli_and_profile(project_dir, fake, tenant, capsys, outcome, expected):
    fake.listed = [{"Name": name} for name in ("Orders", "Customers", "Other")]
    fake.columns = {0: ["Buyer"], 1: ["ID"], 2: ["Buyer"]}
    queries = []

    def read(query):
        if fake._is("stats", query):
            return [
                {
                    "Item": i,
                    "Column": cols[0],
                    "distinct": 1 if i == 0 or (i == 1 and outcome == "duplicate") else 2,
                    "nonblank": 1 if i == 1 and outcome == "blank" else 2,
                }
                for i, cols in fake.columns.items()
            ]
        if "EXCEPT(" in query:
            queries.append(query)
            if outcome == "error":
                raise RuntimeError("relationship read failed")
            return [{"i": 0, "orphans": int(outcome == "orphans"), "parent_key_verified": True}]
        rows = fake(query)
        if query == f"EVALUATE '{models.SCHEMA}'" and outcome == "type":
            rows[1]["TypeName"] = "Int64.Type"
        return rows

    tenant.query = read
    pair = "Orders[Buyer] -> Customers[Missing]" if outcome == "missing" else "Orders[Buyer] -> Customers[ID]"
    source = "CRM data dictionary, section 4"
    code, result, err = drive(["discover", "-p", str(project_dir), "--relationship", pair, source], tenant, capsys)
    assert code == 0, err
    [entry] = result["documented_relationships"]
    assert (entry["relationship"], entry["source"], entry["status"]) == (pair, source, expected)
    assert entry["detail"] and (len(queries) == 1) == (outcome in ("match", "orphans", "error"))
    assert ("1 observed distinct child keys" in entry["detail"]) == (outcome == "orphans")
    model = opening.open_project(project_dir)
    saved = json.loads((model.work / "discovery" / "profile.json").read_text())
    assert saved["documented_relationships"] == [entry] and source in read_utf8(project_dir / "profile.md")
    assert saved["joins"] == ([{"from": "Orders[Buyer]", "to": "Customers[ID]"}] if expected == "verified" else [])


@pytest.mark.parametrize("tail,expected,detail", [("D", "verified", "all observed"), ("A", "failed", "repeated"), (None, "failed", "blanks")])
def test_documented_pair_uses_full_parent_evidence_beyond_the_sample(project_dir, fake, tenant, capsys, tail, expected, detail):
    _settings(project_dir, "source: {template: adls-csv, params: {SourceUrl: u}, sample_rows: 2}")
    fake.listed = [{"Name": "Orders"}, {"Name": "Products"}]
    fake.columns = {0: ["Item"], 1: ["SKU"]}
    parent = ["A", "B", tail]

    def read(query):
        if fake._is("stats", query):
            return [{"Item": i, "Column": cols[0], "distinct": i + 1, "nonblank": 2} for i, cols in fake.columns.items()]
        if "EXCEPT(" in query:
            assert "'_ParentKeys'" in query and '"parent_blanks"' in query
            return [
                {
                    "i": 0,
                    "orphans": 0,
                    "parent_key_verified": len(set(parent)) == len(parent) and None not in parent,
                    "parent_rows": len(parent),
                    "parent_distinct": len(set(parent)),
                    "parent_blanks": parent.count(None),
                }
            ]
        return fake(query)

    tenant.query = read
    pair = "Orders[Item] -> Products[SKU]"
    code, result, err = drive(["discover", "-p", str(project_dir), "--relationship", pair, "User: item identifies SKU"], tenant, capsys)
    assert code == 0, err
    [evidence] = result["documented_relationships"]
    assert evidence["status"] == expected and detail in evidence["detail"]
    assert result["joins"] == (1 if expected == "verified" else 0)


def test_conflicting_documented_parents_ask_for_clarification_before_discovery(project_dir, fake, tenant, capsys):
    args = [
        "discover",
        "-p",
        str(project_dir),
        "--relationship",
        "Orders[Buyer] -> Sales[ID]",
        "brief",
        "--relationship",
        "Orders[Buyer] -> Billing[ID]",
        "dictionary",
    ]
    code, _, err = drive(args, tenant, capsys)
    assert code and "Clarify" in err and "Orders[Buyer]" in err and tenant.calls == []


def test_join_queries_are_best_effort(project_dir, fake, tenant, monkeypatch):
    monkeypatch.setattr(discover.joins, "candidates", lambda profiles, **kwargs: [(None, None, {}, None, 0)])
    monkeypatch.setattr(discover.joins, "queries", lambda pairs: ['EVALUATE ROW("i", 1)'])
    fake.fail.add("joins")
    result = _discover(tenant, project_dir)
    assert result["notes"] == ["joins unavailable: joins query rejected"] and result["joins"] == 0
    assert (project_dir / "profile.md").exists()
    assert [tool for tool, _ in tenant.calls].count("run_queries") == 3


@pytest.mark.parametrize("follow_up", ["recency", "joins"])
def test_failure_groups_preserve_the_model_target_for_follow_up_queries(project_dir, fake, tenant, monkeypatch, follow_up):
    fake.listed = [{"Name": "A"}, {"Name": "B"}]
    fake.broken = {1: {"values": "B values failed"}}
    if follow_up == "recency":
        listed = discover._listed

        def with_freshness(*args):
            items, _ = listed(*args)
            return items, dict.fromkeys(row["Name"] for row in items)

        monkeypatch.setattr(discover, "_listed", with_freshness)
    else:
        monkeypatch.setattr(discover.joins, "candidates", lambda profiles, **kwargs: [(None, None, {}, None, 0)])
        monkeypatch.setattr(discover.joins, "queries", lambda pairs: ['EVALUATE ROW("i", 1)'])
        fake.fail.add("joins")
    result = _discover(tenant, project_dir)
    assert result["tables"] == 1
    assert result["unreadable"] == ["B unreadable, left out of the profile and the model draft:\nvalues: B values failed"]
    queries = [arguments for tool, arguments in tenant.calls if tool == "run_queries"]
    assert len(queries) == 3
    assert queries[-1] == queries[-2]


def test_discover_reuses_a_matching_connection_profile_from_the_catalog(project_dir, fake, tenant, catalog_root, capsys):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.core import connection
    from spotultra.core.discovery import render
    from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, WORK_DIR

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    listed = [{"id": "11111111-1111-1111-1111-111111111111", "displayName": "lake", "connectionDetails": {"type": "AzureDataLakeStorage", "path": "u"}}]
    tenant.connections = listed
    code, _, err = drive(["connection", "add", listed[0]["id"], "--data-source", "Halverson CRM"], tenant, capsys)
    assert code == 0, err
    home = connection.home(catalog_root, listed[0]["id"])
    disc = "00000000-0000-4000-8000-0000000000d9"
    summary = {
        "model_id": disc,
        "notes": [],
        "tables": [{"name": "T", "rows": 2, "columns": [{"name": "Id", "type": "Text", "nulls": 0, "distinct": 2}]}],
        "joins": [],
    }
    (home / WORK_DIR / DISCOVERY_DIR).mkdir(parents=True)
    dates = [{"table": "T", "written": "2026-07-10", "latest": "2026-01-15", "column": "ActivityDate", "gap_days": 176}]
    summary["recency"] = {"tables": dates, "decision_needed": True, "threshold_days": 30}
    (home / WORK_DIR / DISCOVERY_DIR / "profile.json").write_text(render.to_json(summary))
    (home / PROFILE_FILE).write_text("# Source profile: via connection\n")
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    stored["profile"] = {
        "profiled_utc": "2026-11-03T00:00:00Z",
        "template": "adls-csv",
        "params": {"SourceUrl": "u"},
        "workspace": WORKSPACE,
        "model_id": disc,
        "tables": 1,
        "status": "partial",
    }
    (home / connection.RECORD_FILE).write_text(json.dumps(stored))

    _settings(project_dir, more=f"data_sources: [{crm}]\n")
    (project_dir / MODEL_FILE).unlink()
    tenant.calls.clear()
    logged = []
    result = _discover(tenant, project_dir, logged.append)
    assert result["reused"] == listed[0]["id"] and result["model_id"] == disc and result["tables"] == 1 and tenant.calls == []
    assert (
        (project_dir / PROFILE_FILE).read_text().startswith("# Source profile: Shop")
        and (project_dir / MODEL_FILE).is_file()
        and (opening.open_project(project_dir).work / DISCOVERY_DIR / "profile.json").is_file()
    )
    saved = json.loads((opening.open_project(project_dir).work / DISCOVERY_DIR / "profile.json").read_text())
    assert saved["recency"] == {"tables": dates}
    assert "| T | 2026-07-10 | 2026-01-15 | ActivityDate | 176 |" in (project_dir / PROFILE_FILE).read_text()
    assert any("profile reused from connection" in line and ", a partial profile: some of the source's tables" in line for line in logged)

    for own in (
        "source: {template: adls-csv, params: {SourceUrl: u}, source_m: 'Web.Contents(SourceUrl)'}",
        "source: {template: adls-parquet, params: {SourceUrl: u}}",
    ):
        _settings(project_dir, own, f"data_sources: [{crm}]\n")
        (project_dir / MODEL_FILE).unlink(missing_ok=True)
        tenant.calls.clear()
        result = _discover(tenant, project_dir)
        assert "reused" not in result and _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]


@pytest.mark.parametrize("given", SOURCES_AS_M, ids=[s["type"] for s in SOURCES_AS_M])
def test_discover_reuses_a_profile_made_from_a_source_file_only_while_the_source_is_the_same(catalog_root, workbench, tenant, capsys, tmp_path, given):
    import yaml

    from spotultra.commands.develop.init import command as init_cmd
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.core import connection, requirement
    from spotultra.core.project import MODEL_FILE

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    requirement.create(catalog_root, "Sales", [crm])
    cid = "33333333-3333-3333-3333-333333333333"
    tenant.connections = [{"id": cid, "displayName": "reach", "connectionDetails": {"type": given["type"], "path": given["path"]}}]
    tenant.data_sources = [given["data_source"]]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": given["type"], "path": given["path"]}}]
    tenant.query = Source()
    tenant.query.listed = [{"Name": "T", "Schema": "dbo", "Item": "T"}]
    assert drive(["connection", "add", cid, "--data-source", "Halverson CRM"], tenant, capsys)[0] == 0
    file = tmp_path / "source.yaml"
    file.write_text(given["text"])
    code, profiled, err = drive(["connection", "discover", cid, "--workspace", WORKSPACE, "--source-file", str(file)], tenant, capsys)
    assert code == 0, err

    folder = workbench / "p"
    init_cmd.run(str(folder), False, None, [], WORKSPACE, None, "Shop", source_file=profiled["source_file"])
    settings = folder / "spotultra.yaml"
    settings.write_text(settings.read_text() + f"data_sources: [{crm}]\n")
    tenant.calls.clear()
    result = _discover(tenant, folder)
    stored = json.loads((connection.home(catalog_root, cid) / connection.RECORD_FILE).read_text())["profile"]
    assert result["reused"] == cid and result["model_id"] == stored["model_id"] and tenant.calls == [] and (folder / MODEL_FILE).is_file()

    held = yaml.safe_load(settings.read_text())
    for changed in (
        {"table_m": held["source"]["table_m"].replace("Source", "Source ", 1)},
        {"params": {**held["source"]["params"], given["override"][0]: given["override"][1]}},
    ):
        settings.write_text(yaml.safe_dump({**held, "source": {**held["source"], **changed}}, sort_keys=False))
        (folder / MODEL_FILE).unlink()
        tenant.calls.clear()
        result = _discover(tenant, folder)
        assert "reused" not in result and _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]

    settings.write_text(yaml.safe_dump({**held, "source": {"template": "sql", "params": {"Server": "srv.database.windows.net", "Database": "Sales"}}}))
    tenant.calls.clear()
    assert "reused" not in _discover(tenant, folder) and _changes(tenant) == ["deploy_item", "refresh_model", "deploy_item", "refresh_model"]


ROUNDS = ["deploy_item", "read_data_sources", "read_connections", "bind_connections", "refresh_model", "run_queries"]

KINDS = [
    (
        {
            "source_m": 'Sql.Database("srv.database.windows.net", "Sales")',
            "list_m": 'Table.SelectRows(Source, each [Kind] = "Table")',
            "list_columns": ["Name", "Schema"],
        },
        'Source{[Schema = "{{Schema}}", Item = "{{Name}}"]}[Data]',
        [{"Name": "Orders", "Schema": "sales"}, {"Name": "Lines", "Schema": "dbo"}],
        ['Source{[Schema = "sales", Item = "Orders"]}[Data]', 'Source{[Schema = "dbo", Item = "Lines"]}[Data]'],
    ),
    (
        {"source_m": 'Json.Document(Web.Contents("https://example.invalid/files/index.json"))', "list_m": "Table.FromRecords(Source)"},
        'Csv.Document(Web.Contents("https://example.invalid/files/{{Name}}.csv"))',
        [{"Name": "Orders 2024"}, {"Name": 'Say "Hi"'}],
        ['Web.Contents("https://example.invalid/files/Orders 2024.csv")', 'Web.Contents("https://example.invalid/files/Say ""Hi"".csv")'],
    ),
    (
        {
            "source_m": 'Excel.Workbook(Web.Contents("https://example.invalid/book.xlsx"))',
            "list_m": 'Table.AddIndexColumn(Source, "Index", 0)',
            "list_columns": ["Name", "Index"],
        },
        "Source{ {{Index}} }[Data]",
        [{"Name": "Sheet1", "Index": 0}, {"Name": "Sheet2", "Index": 1}],
        ["Source{ 0 }[Data]", "Source{ 1 }[Data]"],
    ),
]


def _expressions(project_dir, tmp_path) -> str:
    return (published_tree(opening.open_project(project_dir).work / "discovery" / "SemanticModel", tmp_path) / "definition" / "expressions.tmdl").read_text()


@pytest.mark.parametrize(("given", "table_m", "listed", "filled"), KINDS, ids=["navigation", "url", "position"])
def test_discover_lists_then_profiles_each_item_as_literal_m(project_dir, fake, tenant, tmp_path, given, table_m, listed, filled):
    _settings(project_dir, "source: " + json.dumps({**given, "table_m": table_m}))
    fake.listed = listed
    result = _discover(tenant, project_dir)
    assert [tool for tool, _ in tenant.calls] == ROUNDS + ROUNDS
    assert result["tables"] == 2 and "resumed" not in result
    written = _expressions(project_dir, tmp_path)
    assert all(m in written for m in filled), written
    assert not mcode.PLACEHOLDER.search(written) and "Record.Field(row" not in written
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert [t["source"] for t in saved["tables"]] == listed and saved["unreadable"] == []


EVERY = ("schema", "rows", "values", "times", "pairs")


def test_an_item_failing_in_one_contribution_or_in_all_is_listed_and_the_rest_are_profiled(project_dir, fake, tenant):
    fake.listed = [{"Name": "A"}, {"Name": "B"}, {"Name": "C"}, {"Name": "D"}]
    fake.broken = {1: {"values": "The file B.csv could not be read: unexpected end of data"}, 3: {k: f"D {k} failed" for k in EVERY}}
    result = _discover(tenant, project_dir)
    assert result["tables"] == 2
    assert result["unreadable"] == [
        "B unreadable, left out of the profile and the model draft:\nvalues: The file B.csv could not be read: unexpected end of data",
        "D unreadable, left out of the profile and the model draft:\n" + "\n".join(f"{k}: D {k} failed" for k in EVERY),
    ]
    work = opening.open_project(project_dir).work / "discovery"
    saved = json.loads((work / "profile.json").read_text())
    assert [t["name"] for t in saved["tables"]] == ["A", "C"]
    assert saved["unreadable"][0] == {
        "name": "B",
        "source": {"Name": "B"},
        "source_kinds": {},
        "failed": [{"contribution": "values", "message": "The file B.csv could not be read: unexpected end of data"}],
    }
    assert [f["contribution"] for f in saved["unreadable"][1]["failed"]] == list(EVERY)
    text = read_utf8(project_dir / "profile.md")
    assert "## Unreadable items (left out of the profile and the model draft)" in text
    assert "- B: values: The file B.csv could not be read: unexpected end of data" in text
    assert "## A " in text and "## B " not in text and "## D " not in text
    draft = (work / "model.draft.yaml").read_text()
    assert "  A:" in draft and "  C:" in draft and "  B:" not in draft and "  D:" not in draft


def test_an_empty_list_gives_an_empty_profile(project_dir, fake, tenant):
    fake.listed = []
    result = _discover(tenant, project_dir)
    assert [tool for tool, _ in tenant.calls] == ROUNDS and result["tables"] == 0
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert saved["tables"] == [] and saved["unreadable"] == [] and (project_dir / "profile.md").is_file()
    assert state.item(opening.open_project(project_dir), "discovery")["profiled_refresh_id"] == 101


def test_names_differing_only_by_case_are_two_items(project_dir, fake, tenant):
    fake.listed = [{"Name": "Orders"}, {"Name": "orders"}]
    fake.columns = {0: ["Id", "Amount"], 1: ["Code"]}
    result = _discover(tenant, project_dir)
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert result["tables"] == 2
    assert [(t["name"], [c["name"] for c in t["columns"]]) for t in saved["tables"]] == [("Orders", ["Id", "Amount"]), ("orders", ["Code"])]


def test_an_empty_connection_profile_satisfies_the_catalog(catalog_root, tenant, capsys, tmp_path):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.sources.connection import summaries
    from spotultra.core import requirement

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    requirement.create(catalog_root, "Sales", [crm])
    cid = "44444444-4444-4444-4444-444444444444"
    tenant.connections = [{"id": cid, "displayName": "reach", "connectionDetails": {"type": "Web", "path": "https://example.invalid"}}]
    source = Source()
    source.listed = []
    tenant.query = source
    assert drive(["connection", "add", cid, "--data-source", "Halverson CRM"], tenant, capsys)[0] == 0
    file = tmp_path / "source.yaml"
    file.write_text("params: {}\nsource_m: 'Web.Contents(\"https://example.invalid\")'\nlist_m: '#table({\"Name\"}, {})'\ntable_m: 'Source'\n")
    code, profiled, err = drive(["connection", "discover", cid, "--workspace", WORKSPACE, "--source-file", str(file)], tenant, capsys)
    assert code == 0, err
    assert profiled["tables"] == 0 and summaries.profiled(catalog_root, cid)


def test_each_listed_value_is_written_in_its_own_kind_in_discovery_and_in_the_model(project_dir, fake, tenant, tmp_path):
    from spotultra.commands.shared.publish import navigation
    from spotultra.core import project

    given = {
        "source_m": 'Excel.Workbook(Web.Contents("https://example.invalid/book.xlsx"))',
        "list_m": 'Table.AddIndexColumn(Source, "Index", 0)',
        "list_columns": ["Name", "Index", "Active", "Day"],
        "table_m": 'Source{[Index = {{Index}}, Active = {{Active}}, Day = {{Day}}, Name = "{{Name}}"]}[Data]',
    }
    _settings(project_dir, "source: " + json.dumps(given))
    values = {"Name": "Sheet1", "Index": "0", "Active": "true", "Day": "2024-01-31"}
    kinds = {"Name": "text", "Index": "number", "Active": "logical", "Day": "date"}
    fake.listed = [{**values, **{f"{k} Kind": v for k, v in kinds.items()}}]
    _discover(tenant, project_dir)
    written = 'Source{[Index = 0, Active = true, Day = #date(2024, 1, 31), Name = "Sheet1"]}[Data]'
    assert written in _expressions(project_dir, tmp_path)
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert saved["tables"][0]["source"] == values and saved["tables"][0]["source_kinds"] == kinds
    navigate = navigation.model_source(opening.open_project(project_dir))["navigate"]
    assert navigate("Sheet1") == written and navigate(dict(values)) == written
    with pytest.raises(project.ProjectError, match="placeholder Index: '0' cannot be written as an M list"):
        project.fill(given["table_m"], values, {**kinds, "Index": "list"})


def test_a_null_list_value_is_written_as_null_in_a_bare_placeholder():
    from spotultra.core import project

    table_m = 'Source{[Index = {{Index}}, Name = "{{Name}}"]}[Data]'
    assert project.fill(table_m, {"Name": "A", "Index": None}, {"Name": "text", "Index": "null"}) == 'Source{[Index = null, Name = "A"]}[Data]'
    assert 'if v = null then "null"' in models.listing("P", {"expressions": {}, "list_m": "L"}).expressions["ValueKind"]


@pytest.mark.parametrize("failure", ["profile", "marker"])
def test_failed_publication_keeps_the_completed_remote_refresh_for_retry(project_dir, tenant, monkeypatch, failure):
    from spotultra.commands.sources import publication
    from spotultra.core.project import DISCOVERY_DIR, PROFILE_FILE

    tenant.query = Source()
    _settings(project_dir)
    project = opening.open_project(project_dir)
    folder = project.work / DISCOVERY_DIR
    folder.mkdir(parents=True, exist_ok=True)
    paths = [project.path(PROFILE_FILE), folder / "profile.json", folder / "model.draft.yaml"]
    for path in paths:
        path.write_text("previous " + path.name)
    before = [p.read_bytes() for p in paths]
    atomic_text = publication.storage.atomic_text

    def interrupt(path, content):
        if failure == "profile" and path == paths[0]:
            raise OSError("publication interrupted")
        atomic_text(path, content)
        if failure == "marker" and path == state.record_path(project) and "profiled_refresh_id" in content:
            raise OSError("publication interrupted")

    with monkeypatch.context() as mp:
        mp.setattr(publication.storage, "atomic_text", interrupt)
        with pytest.raises(OSError, match="publication interrupted"):
            _discover(tenant, project_dir)
    held = state.item(project, "discovery")
    assert held.get("refresh_id") and held.get("profiled_refresh_id") is None
    assert [p.read_bytes() for p in paths] == before
    tenant.calls.clear()
    assert _discover(tenant, project_dir)["tables"] == 1
    assert not _changes(tenant)
    assert state.item(project, "discovery")["profiled_refresh_id"] == held["refresh_id"]


def test_project_discover_reuses_sql_inventory_after_ordinary_connection_repair(catalog_root, project_dir, tenant, capsys):
    from kit_test_support import SQL, WS, SourceLake, _add, _fabric, _source_cells, drive_pipeline

    from spotultra.commands.requirements import datasource
    from spotultra.core import connection
    from spotultra.core.kit import names
    from spotultra.core.project import DISCOVERY_DIR, WORK_DIR

    _fabric(tenant, SQL)
    ds = datasource.run("new", None, "Meters", "relational", None, None, None, None)["data_source"]
    _add(tenant, capsys, SQL, "Meters")
    cells, lake = _source_cells(), SourceLake()
    tenant.kit = lambda body: drive_pipeline(cells, lake, body)
    cid = SQL["id"]
    argv = ["connection", "discover", cid, "--workspace", WS]
    code, fresh, err = drive(argv, tenant, capsys)
    assert code == 0 and fresh["tables"] == 2, err
    folder = connection.home(catalog_root, cid)
    record_file = folder / connection.RECORD_FILE
    record = json.loads(record_file.read_text())
    info = record["profile"]
    del info[names.kit_settings()["inventory_provenance"]["field"]]
    record_file.write_text(json.dumps(record))
    saved = folder / WORK_DIR / DISCOVERY_DIR / "profile.json"
    summary = json.loads(saved.read_text())
    summary["tables"].pop()
    saved.write_text(json.dumps(summary))
    source = {k: info[k] for k in ("template", "params")}
    _settings(project_dir, "source: " + json.dumps(source), f"data_sources: [{ds}]\n")
    _, stale, _ = drive(["discover", "-p", str(project_dir)], tenant, capsys, authorize=False)
    assert stale.get("reused") != cid
    lake.asked.clear()
    code, repaired, err = drive(argv, tenant, capsys)
    assert code == 0 and repaired["tables"] == 2 and not lake.asked, err
    tenant.calls.clear()
    code, reused, err = drive(["discover", "-p", str(project_dir)], tenant, capsys)
    assert code == 0 and reused["reused"] == cid and reused["tables"] == 2 and not tenant.calls, err


@pytest.mark.parametrize("native", [False, True])
def test_connector_preview_uses_catalog_limit_and_keeps_full_read_out_of_discovery(project_dir, fake, tenant, catalog_root, native, capsys, tmp_path):
    path = catalog_root / "_settings" / "discovery.yaml"
    discovery = yaml.safe_load(path.read_text())
    discovery["sample_rows"] = 7
    path.write_text(yaml.safe_dump(discovery))
    source = {
        "source_m": '"endpoint"',
        "list_m": '#table({"Name"}, {{"T"}})',
        "table_m": 'FullExport("{{Name}}")',
        "preview_page_m": '(cursor, remaining) => ReadPage("{{Name}}", cursor, remaining)',
    }
    if native:
        source["sample_m"] = '(n) => NativeSample("{{Name}}", n)'
    _settings(project_dir, yaml.safe_dump({"source": source}))
    code, pause, error = drive(["discover", "-p", str(project_dir)], tenant, capsys, authorize=False)
    assert code == 0 and not tenant.calls and "up to 7 rows" in pause["needs_user"]["text"], error
    code, result, error = drive(pause["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and result["tables"] == 1, error
    expressions = _expressions(project_dir, tmp_path)
    assert "FullExport(" not in expressions and "Table.FirstN(t, 7)" in expressions
    if native:
        assert 'NativeSample("T", n))(7)' in expressions and "ReadPage(" not in expressions
    else:
        assert 'ReadPage("T", cursor, remaining)' in expressions and "Read(null, 7," in expressions
        assert "if left = 0 then null" in expressions and "Table.FirstN(page[Rows], remaining)" in expressions
    saved = json.loads((opening.open_project(project_dir).work / "discovery" / "profile.json").read_text())
    assert saved["tables"][0]["sampled"] == 2 and "requested" in saved["notes"][0]


@pytest.mark.parametrize("estimate", [None, 101, 100])
def test_full_export_cost_is_checked_before_discovery_reads(project_dir, fake, tenant, catalog_root, estimate, capsys):
    path = catalog_root / "_settings" / "discovery.yaml"
    discovery = yaml.safe_load(path.read_text())
    discovery["profiling"]["budget"].update(max_scan_bytes_per_source=200, max_scan_bytes_total=100)
    path.write_text(yaml.safe_dump(discovery))
    _settings(project_dir, yaml.safe_dump({"source": {"template": "custom", "params": {"SourceUrl": "endpoint"}, "full_export_bytes": estimate}}))
    code, result, error = drive(["discover", "-p", str(project_dir)], tenant, capsys, authorize=False)
    assert not tenant.calls
    if estimate == 100:
        text = result["needs_user"]["text"]
        assert code == 0 and "100 bytes" in text and "entire source" in text and "charges" in text
        resume = result["needs_user"]["then"][1:]
        _settings(project_dir, yaml.safe_dump({"source": {"template": "custom", "params": {"SourceUrl": "endpoint"}, "full_export_bytes": 99}}))
        code, updated, error = drive(resume, tenant, capsys, authorize=False)
        assert code == 0 and "99 bytes" in updated["needs_user"]["text"] and not tenant.calls, error
        code, completed, error = drive(updated["needs_user"]["then"][1:], tenant, capsys)
        assert code == 0 and completed["tables"] == 1, error
    else:
        assert code != 0 and "skipped before requesting the full export" in error
        assert "entire" in error and "charges" in error and "No new row statistics" in error
