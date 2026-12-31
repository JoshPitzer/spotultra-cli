import base64
import json
import shutil

import pytest
import yaml
from exchange_test_support import drive
from kit_test_support import (
    PARENT,
    SOURCE,
    SQL,
    TYPES,
    WS,
    Lake,
    SourceLake,
    _add_user,
    _body,
    _catalog_answer,
    _fabric,
    _measured,
    _request,
    _result,
    _run_settings,
    _source,
    _source_cells,
    _tools,
    _user,
    drive_pipeline,
    sql_answer,
)
from text_test_support import read_utf8

from spotultra.commands.sources.connection import kit_items, kit_relationships, kit_source, kit_state
from spotultra.core import connection, library
from spotultra.core.discovery import joins
from spotultra.core.kit import names as kit_names
from spotultra.core.kit import pipeline as kit_pipeline
from spotultra.core.kit import request as kit_request
from spotultra.core.kit import result as kit_result
from spotultra.core.profiling import entries
from spotultra.core.project import DISCOVERY_DIR, PROFILE_FILE, WORK_DIR
from spotultra.errors import ProjectError

IDS = {"connection": SQL["id"], "workspace": WS, "lakehouse": "lh-id", "notebook": "nb-id"}


def _row(name, rows, planned, size):
    return {
        "source": f"crm.{name}",
        "item": f"crm.{name}",
        "schema_name": "crm",
        "object_name": name,
        "format": "table",
        "status": "planned" if planned else "ok",
        "error": None,
        "rows_total": rows,
        "rows_profiled": None if planned else rows,
        "sampled": False,
        "size_bytes": size,
        "est_scan_bytes": size,
        "strategy": "whole",
        "plan_note": "read whole",
    }


def _column(table, ordinal, name, data_type, type_class, distinct):
    return {
        "source": f"crm.{table}",
        "ordinal": ordinal,
        "column_name": name,
        "data_type": data_type,
        "type_class": type_class,
        "nulls": 0,
        "distinct_count": distinct,
        "min_value": None,
        "max_value": None,
        "min_length": None,
        "max_length": None,
        "blank_count": None,
    }


def _relationship(frm, to, column, origin, outcome, target="AccountID", counts=(None, None, None, None, None), note=None, scan=None):
    with_key, matched, from_keys, to_keys, referenced = counts
    return {
        "from_source": f"crm.{frm}",
        "from_columns": column,
        "to_source": f"crm.{to}",
        "to_columns": target,
        "origin": origin,
        "outcome": outcome,
        "from_rows_with_key": with_key,
        "matched_rows": matched,
        "from_distinct_keys": from_keys,
        "to_distinct_keys": to_keys,
        "to_keys_referenced": referenced,
        "type_mismatch": False,
        "est_scan_bytes": scan,
        "note": note,
    }


def _source_kit(answered=None, orphans=0):
    asked = []

    def run(request):
        asked.append(request)
        planned = request["budget"]["size_only"]
        stage = "planned" if planned else "done"
        if not planned and answered:
            stage, count = answered.pop(0)
        else:
            count = 7 if planned else 20
        checked = (4, 4 - orphans, 2, 3, None if orphans else 2)
        requested = [
            _relationship(
                j["from"][4:], j["to"][4:], j["from_columns"][0], j["origin"], "planned" if planned else "checked", j["to_columns"][0], checked, scan=3000
            )
            for j in request["joins"]
        ]
        declared = _relationship("Contact", "Account", "AccountID", "declared", "enforced")
        distinct = (lambda n: None) if planned else (lambda n: n)
        return {
            "run_id": request["run_id"],
            "status": "planned" if planned else "ok",
            "route": "source",
            "stage": stage,
            "questions": {"planned": 20, "asked": count, "answered": count, "remaining": 20 - count},
            "measure_pass": {"by_kind": {"measures": 2, "orphans": 0}, "top_values_at_most": 2, "est_scan_bytes": 7000 if requested else 4000},
            "tables": [_row("Account", 3, planned, 1000), _row("Contact", 4, planned, 3000)],
            "columns": [
                _column("Account", 1, "AccountID", "int", "numeric", 3),
                _column("Account", 2, "Status", "nvarchar", "string", distinct(2)),
                _column("Contact", 1, "ContactID", "int", "numeric", 4),
                _column("Contact", 2, "AccountID", "int", "numeric", distinct(3)),
                _column("Contact", 3, "ParentAccountID", "int", "numeric", distinct(2)),
            ],
            "keys": [
                {"source": "crm.Account", "columns": "AccountID", "kind": "primary_key"},
                {"source": "crm.Contact", "columns": "ContactID", "kind": "primary_key"},
            ],
            "values": [] if planned else [{"source": "crm.Account", "column_name": "Status", "value": v, "count": n} for v, n in (("A", 2), ("I", 1))],
            "relationships": [declared, *requested],
        }

    run.asked = asked
    return run


def _ready(tenant, capsys, kit):
    _fabric(tenant, SQL)
    tenant.kit = kit
    _source(tenant, capsys, SQL, "CRM database")
    code, asked, err = drive(["connection", "discover", SQL["id"], "--workspace", WS], tenant, capsys, authorize=False)
    assert code == 0, err
    tenant.calls.clear()
    return asked


def test_the_pipeline_holds_the_connection_and_the_slot_values_and_takes_the_request_at_run_time(catalog_root):
    _, entry = entries.entry(catalog_root, "SQL")
    source = {"isolation_level": "ReadUncommitted", "sink": "parquet"}
    values = library.path_values(entry["path"], SQL["connectionDetails"]["path"])
    content = json.loads(kit_pipeline.definition(entry["slot"], source, IDS, values))
    activities = content["properties"]["activities"]
    rounds = kit_names.pipeline()["rounds"]
    assert [a["name"] for a in activities] == ["Step0"] + [f"{kind}{i}" for i in range(1, rounds + 1) for kind in ("Ask", "Each", "Step")]
    copied = activities[2]["typeProperties"]["activities"][0]["typeProperties"]
    assert copied["source"]["datasetSettings"]["externalReferences"]["connection"] == SQL["id"]
    assert copied["source"]["datasetSettings"]["typeProperties"]["database"] == "CRM" and copied["source"]["isolationLevel"] == "ReadUncommitted"
    assert copied["sink"]["datasetSettings"]["linkedService"]["properties"]["typeProperties"]["artifactId"] == "lh-id" and copied["translator"]
    step = activities[3]["typeProperties"]
    assert step["notebookId"] == "nb-id" and step["parameters"]["pipeline_round"]["value"] == "1"
    assert step["parameters"]["request_file"]["value"]["value"] == "@pipeline().parameters.request_file"
    assert set(content["properties"]["parameters"]) == {"request_file", "run_id"} and "{{" not in json.dumps(content)
    _, odata = entries.entry(catalog_root, "OData")
    binary = json.loads(kit_pipeline.definition(odata["slot"], {"isolation_level": "", "sink": "binary"}, IDS, {}))
    copied = binary["properties"]["activities"][2]["typeProperties"]["activities"][0]["typeProperties"]
    assert "translator" not in copied and copied["sink"]["type"] == "BinarySink"
    _, snowflake = entries.entry(catalog_root, "Snowflake")
    with pytest.raises(ProjectError, match="DATABASE"):
        kit_pipeline.definition(snowflake["slot"], {"sink": "parquet"}, IDS, {})


def test_the_notebook_holds_the_source_route_cells_and_no_source_file():
    [part] = kit_items.notebook_parts()
    text = base64.b64decode(part["payload"]).decode()
    assert "def source_step" in text and "def write_result" in text
    assert "tsql" not in text and "connectors" not in text


def _held(catalog_root):
    return kit_state.item(kit_state.connection_path(catalog_root, SQL["id"]), "profiling_pipeline")


def test_discover_plans_a_source_and_its_candidate_checks_asks_the_human_and_measures_them_on_the_same_run(catalog_root, tenant, capsys):
    path = catalog_root / "_settings" / "discovery.yaml"
    discovery = yaml.safe_load(path.read_text())
    discovery["profiling"]["options"]["listed_values"] = 250
    path.write_text(yaml.safe_dump(discovery))
    kit = _source_kit()
    asked = _ready(tenant, capsys, kit)
    code, plan, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    assert _tools(tenant) == ["deploy_item"] * 3 + ["write_onelake_file", "run_item_job", "read_onelake_file"] * 2
    assert [sent[0] for sent in tenant.sent] == ["Lakehouse", "Notebook", "DataPipeline"]
    assert tenant.sent[2][1] == f"pl_spotultra_profiling_{SQL['id']}"
    [pipeline_part] = tenant.sent[2][2]
    assert SQL["id"] in base64.b64decode(pipeline_part["payload"]).decode()
    text = plan["needs_user"]["text"]
    assert "crm.Account (table): planned, 1000 bytes" in text and "2 measures" in text and "at most 2 more" in text
    assert "1 more are possible by their names and types" in text and "about 3000 bytes for all of them" in text
    assert "about 7000 bytes of its own data" in text and "not data moved" in text and plan["needs_user"]["then"][-1] == "--approved-by-user"
    first, second = kit.asked
    kit_run = first["run_id"]
    assert first["joins"] == [] and second["budget"]["size_only"] is True and second["run_id"] == kit_run
    assert second["joins"] == [
        {"from": "crm.Contact", "to": "crm.Account", "from_columns": ["ParentAccountID"], "to_columns": ["AccountID"], "origin": "suggested"}
    ]
    assert kit_run.startswith(SQL["id"]) and first["source"]["file"] == "tsql" and first["source"]["chain"] == ["tsql", "ansi"]
    assert first["source"]["resolved"]["isolation_level"] == "ReadUncommitted"
    assert first["options"]["top_values"] == first["options"]["listed_values"] == first["options"]["top_values_max_distinct"] == 250
    assert first["budget"]["sample_rows"] == 1000 and first["budget"]["maxdop"] == 1
    job = tenant.jobs[0]
    assert (
        job["type"] == "DataPipeline"
        and job["parameters"]["run_id"] == kit_run
        and f"/requests/{kit_run}-" in job["parameters"]["request_file"]
        and job["exclusive"] is True
    )
    assert _held(catalog_root)["kit_run"] == kit_run and _held(catalog_root)["definition_sha256"]
    assert not any(key.startswith("profiling_pipeline") for key in kit_state.read(catalog_root))

    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0, err
    assert [r["budget"]["size_only"] for r in kit.asked] == [True, True, False] and {r["run_id"] for r in kit.asked} == {kit_run}
    assert kit.asked[-1]["joins"] == second["joins"]
    assert result["template"] == "sql" and result["params"] == {"Server": "server.database.windows.net", "Database": "CRM"} and result["joins"] == 2
    home = connection.home(catalog_root, SQL["id"])
    profile = json.loads((home / WORK_DIR / DISCOVERY_DIR / "profile.json").read_text())
    assert profile["tables"][0]["source"] == {"Name": "crm.Account", "Schema": "crm", "Item": "Account"}
    assert profile["joins"] == [
        {"from": "crm.Contact[AccountID]", "to": "crm.Account[AccountID]"},
        {"from": "crm.Contact[ParentAccountID]", "to": "crm.Account[AccountID]"},
    ]
    notes = "\n".join(profile["notes"])
    assert "crm.Contact[AccountID] -> crm.Account[AccountID]: declared by the source, which enforces it" in notes
    assert "crm.Contact[ParentAccountID] -> crm.Account[AccountID]: every one of 4 keyed rows finds its row (4 matched), covering 0.666667" in notes
    status = next(c for c in profile["tables"][0]["columns"] if c["name"] == "Status")
    assert status["values"] == [{"value": "A", "count": 2}, {"value": "I", "count": 1}]
    draft = (home / WORK_DIR / DISCOVERY_DIR / "model.draft.yaml").read_text()
    assert (home / PROFILE_FILE).is_file() and "source: {Name: crm.Account, Schema: crm, Item: Account}" in draft
    assert "crm.Contact[Account ID] -> crm.Account[Account ID]" in draft
    assert _held(catalog_root)["kit_run"] is None

    tenant.calls.clear()
    code, _, err = drive(["connection", "discover", SQL["id"]], tenant, capsys, authorize=False)
    assert code == 0 and "deploy_item" not in _tools(tenant), err
    assert kit.asked[-1]["run_id"] != kit_run and kit.asked[-1]["budget"]["size_only"] is True


def test_a_candidate_with_orphans_is_not_drafted_and_the_budget_can_leave_the_checks_out(catalog_root, tenant, capsys):
    kit = _source_kit(orphans=2)
    asked = _ready(tenant, capsys, kit)
    code, plan, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and result["joins"] == 1, err
    profile = json.loads((connection.home(catalog_root, SQL["id"]) / WORK_DIR / DISCOVERY_DIR / "profile.json").read_text())
    assert "crm.Contact[ParentAccountID] -> crm.Account[AccountID]: 2 of 4 keyed rows find no row; not drafted" in "\n".join(profile["notes"])

    settings = catalog_root / "_settings" / "discovery.yaml"
    settings.write_text(settings.read_text().replace("max_join_checks: 200", "max_join_checks: 0"))
    kit.asked.clear()
    tenant.calls.clear()
    code, plan, err = drive(["connection", "discover", SQL["id"]], tenant, capsys, authorize=False)
    assert code == 0, err
    assert [r["joins"] for r in kit.asked] == [[]] and "1 more relationships the source does not declare" in plan["needs_user"]["text"]
    assert "0 more are possible" in plan["needs_user"]["text"]


def test_a_measure_pass_left_unfinished_runs_the_pipeline_again_and_a_stalled_one_resumes_the_same_kit_run(catalog_root, tenant, capsys):
    kit = _source_kit([("measure", 9), ("measure", 15), ("measure", 15)])
    asked = _ready(tenant, capsys, kit)
    code, plan, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    code, _, err = drive(plan["needs_user"]["then"][1:], tenant, capsys)
    assert code == 2 and "stopped answering" in err and kit_request.error_file(kit.asked[0]["run_id"]) in err
    assert [r["budget"]["size_only"] for r in kit.asked] == [True, True, False, False, False]
    kit_run = kit.asked[0]["run_id"]
    code, again, err = drive(["connection", "discover", SQL["id"], "--approved-by-user"], tenant, capsys, authorize=False)
    assert code == 0, err
    code, done, err = drive(again["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0, err
    assert {r["run_id"] for r in kit.asked} == {kit_run} and done["tables"] == 2


def test_candidates_at_planning_take_keys_only_from_the_catalog_ignore_a_word_every_table_shares_and_skip_declared_columns():
    planned = {
        "status": "planned",
        "tables": [_row("Account", 3, True, 1000), _row("Contact", 4, True, 3000)],
        "columns": [
            _column("Account", 1, "AccountID", "int", "numeric", 3),
            _column("Account", 2, "AccountName", "nvarchar", "string", 3),
            _column("Contact", 1, "ContactID", "int", "numeric", 4),
            _column("Contact", 2, "AccountID", "int", "numeric", None),
            _column("Contact", 3, "CrmAccountID", "int", "numeric", None),
            _column("Contact", 4, "CrmContactNo", "nvarchar", "string", None),
        ],
        "keys": [
            {"source": "crm.Account", "columns": "AccountID", "kind": "primary_key"},
            {"source": "crm.Contact", "columns": "ContactID", "kind": "primary_key"},
        ],
        "relationships": [_relationship("Contact", "Account", "AccountID", "declared", "enforced")],
    }
    pairs, left = kit_relationships.planned_pairs(planned, 5)
    assert [(t["name"], c["name"], kt["name"], kc["name"], score) for t, c, kt, kc, score in pairs] == [
        ("crm.Contact", "CrmAccountID", "crm.Account", "AccountID", 3)
    ]
    assert left == 0 and kit_relationships.planned_pairs(planned, 0) == ([], 1)


def test_a_pipeline_run_already_under_way_is_adopted_and_its_result_used_only_when_it_is_for_this_kit_run_and_request(catalog_root, tenant, capsys):
    kit = _source_kit()
    asked = _ready(tenant, capsys, kit)

    def ours(arguments):
        given, run = arguments["parameters"]["request_file"], arguments["parameters"]["run_id"]
        held = {**_source_kit()({"run_id": run, "budget": {"size_only": True}, "joins": []}), "request_file": given}
        return kit_request.result_file(run), held

    tenant.running = [ours, lambda arguments: (kit_request.result_file(arguments["parameters"]["run_id"]), None)]
    code, plan, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    assert err.count("was picked up and waited for") == 2 and "no second run was started" in err
    assert all(job["exclusive"] is True for job in tenant.jobs) and len(tenant.jobs) == 3
    assert [r["joins"] != [] for r in kit.asked] == [True]
    assert "1 more are possible" in plan["needs_user"]["text"]


def test_an_adopted_run_for_another_request_is_waited_for_and_then_the_cli_runs_its_own(catalog_root, tenant, capsys):
    kit = _source_kit()
    asked = _ready(tenant, capsys, kit)

    def other(arguments):
        run = arguments["parameters"]["run_id"]
        return kit_request.result_file(run), {
            **_source_kit()({"run_id": run, "budget": {"size_only": True}, "joins": []}),
            "request_file": "abfss://elsewhere/other.json",
        }

    tenant.running = [other]
    code, _, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and "was picked up" in err, err
    assert [r["budget"]["size_only"] for r in kit.asked] == [True, True] and len(tenant.jobs) == 3


def _answer(item):
    return sql_answer(item, _catalog_answer)


def _pipeline(cells, lake, body, rounds=40, missing=()):
    return drive_pipeline(cells, lake, body, _answer, rounds, missing)


def _by_column(rows):
    return {row["from_columns"]: row for row in rows}


def test_the_source_cells_plan_without_storing_then_store_the_measured_profile_through_the_store(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    run = f"{SQL['id']}-0123456789ab"
    planned = _pipeline(cells, lake, _body(catalog_root, run, True, [PARENT]))
    assert planned["stage"] == "planned" and "stored" not in planned and not lake.lake.delta and planned["request_file"] == cells["request_file"]
    rels = _by_column(planned["relationships"])
    assert rels["AccountID"]["outcome"] == "enforced" and rels["OwnerAccountID"]["outcome"] == "planned" and rels["OwnerAccountID"]["origin"] == "declared"
    assert rels["ParentAccountID"]["origin"] == "suggested" and rels["ParentAccountID"]["est_scan_bytes"]
    assert planned["keys"] == [
        {"source": "crm.Account", "columns": "AccountID", "kind": "primary_key"},
        {"source": "crm.Contact", "columns": "ContactID", "kind": "primary_key"},
    ]
    assert "checks" not in planned["measure_pass"] and all(q.startswith("meta_") for q in lake.asked)

    measured = _pipeline(cells, lake, _body(catalog_root, run, False, [PARENT]))
    record = measured["stored"]
    assert measured["stage"] == "done" and record["status"] == "ok" and set(record["contents"]) == {"tables", "columns", "keys", "relationships", "values"}
    stored = {kind: {c for c, _ in spec["columns"]} for kind, spec in cells["store_kinds"]().items()}
    assert all(set(row) <= stored[kind] for kind in stored for row in measured[kind])
    rels = _by_column(measured["relationships"])
    assert [rels["AccountID"][k] for k in ("from_rows_with_key", "matched_rows", "to_keys_referenced")] == [None, None, None]
    owner = rels["OwnerAccountID"]
    assert owner["outcome"] == "checked" and kit_result.orphan_rows(owner) == 1 and owner["from_rows_with_key"] == 3 and owner["to_keys_referenced"] is None
    parent = rels["ParentAccountID"]
    assert kit_result.orphan_rows(parent) == 0 and kit_result.coverage(parent) == 1.0 and parent["to_duplicate_keys"] is None
    assert {(v["column_name"], v["value"], v["count"]) for v in measured["values"]} >= {("Status", "A", 2), ("Status", "I", 1)}
    assert json.loads(lake.files[f"Files/profiles/SQL/{SQL['id']}/source.json"])["contents"] == record["contents"]

    summary = kit_relationships.source_related(measured, 0, 200)
    assert summary["joins"] == [
        {"from": "crm.Contact[AccountID]", "to": "crm.Account[AccountID]"},
        {"from": "crm.Contact[ParentAccountID]", "to": "crm.Account[AccountID]"},
    ]
    notes = "\n".join(summary["notes"])
    assert "crm.Contact[AccountID] -> crm.Account[AccountID]: declared by the source, which enforces it, so it was not queried" in notes
    assert "crm.Contact[OwnerAccountID] -> crm.Account[AccountID]: 1 of 3 keyed rows find no row; not drafted" in notes
    assert "crm.Account: AccountID is its primary_key, which the source enforces" in notes


def test_a_stored_profile_of_the_source_is_offered_before_the_source_is_asked_anything_and_refresh_asks_again(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    run = f"{SQL['id']}-0123456789ab"
    _pipeline(cells, lake, _body(catalog_root, run, True))
    _pipeline(cells, lake, _body(catalog_root, run, False))
    lake.asked.clear()
    again = _pipeline(cells, lake, _body(catalog_root, f"{SQL['id']}-ba9876543210", True))
    assert lake.asked == [] and again["stored"]["status"] == "ok" and kit_result.progress(again)[0] is True
    assert {t["item"] for t in again["tables"]} == {"crm.Account", "crm.Contact"} and again["request_file"] == cells["request_file"]
    fresh = _pipeline(cells, lake, _body(catalog_root, f"{SQL['id']}-aaaaaaaaaaaa", True, refresh=True))
    assert lake.asked and all(q.startswith("meta_") for q in lake.asked) and "stored" not in fresh


def test_a_declared_relationship_the_source_does_not_enforce_is_drafted_by_the_measured_rules_and_a_thin_one_inactive():
    counts = (4, 4, 2, 50, 2)
    measured = {
        "status": "ok",
        "tables": [_row("Account", 50, False, 1000), _row("Contact", 4, False, 3000)],
        "columns": [
            _column("Account", 1, "AccountID", "int", "numeric", 50),
            _column("Contact", 1, "ContactID", "int", "numeric", 4),
            _column("Contact", 2, "OwnerRef", "int", "numeric", 2),
        ],
        "keys": [],
        "relationships": [_relationship("Contact", "Account", "OwnerRef", "declared", "checked", counts=counts)],
    }
    summary = kit_relationships.source_related(measured, 0, 200)
    assert summary["joins"] == [{"from": "crm.Contact[OwnerRef]", "to": "crm.Account[AccountID]", "sparse": 0.04}]
    assert "drafted inactive: it references under 0.1 of the target's keys" in "\n".join(summary["notes"])
    measured["relationships"][0]["to_distinct_keys"] = 2
    assert kit_relationships.source_related(measured, 0, 200)["joins"] == [{"from": "crm.Contact[OwnerRef]", "to": "crm.Account[AccountID]"}]


def test_assembled_notebook_dispatches_files_planning_and_store():
    cells, lake = _source_cells(), Lake()
    lake.datasets = lambda *args: []
    lake.memory_bytes = lambda: 1000000
    cells["run_request"](lake, _request("plan"), 0)
    assert _result(lake, "plan")["tables"] == []
    _measured(lake)
    cells["run_request"](lake, _request("joins", joins=[]), 0)
    assert _result(lake, "joins")["stored"]["status"] == "ok"


def test_bounded_pipeline_invocations_finish_metadata_and_measure_within_the_approved_plan(catalog_root, monkeypatch):
    cells, lake = _source_cells(), SourceLake()
    for i in range(8):
        column = f"Category{i}"
        monkeypatch.setitem(SOURCE["crm.Account"], column, ["red", "blue", "red"])
        monkeypatch.setitem(TYPES, column, "nvarchar")
    source = object.__new__(kit_source.Source)
    source.kit_run = "bounded-source"
    requests = {size_only: _body(catalog_root, source.kit_run, size_only) for size_only in (True, False)}
    counts = {True: [], False: []}
    for req in requests.values():
        req["budget"].update(batch_max_questions=1, max_top_columns=1)

    def ask(size_only):
        req = requests[size_only]
        start = len(lake.asked)
        rounds = kit_names.pipeline()["rounds"]
        result = _pipeline(cells, lake, req, rounds + 1)
        assert len(lake.asked) - start <= rounds
        assert result["request_file"] == kit_request.source_request_file(source.kit_run, req)
        counts[size_only].append(result["questions"]["answered"])
        return result

    source._ask = ask
    planned = source._completed_plan()
    plan = planned["measure_pass"]
    assert len(counts[True]) >= 2 and "meta_facts" not in lake.asked
    measured = source.measure("bounded-source", planned)
    assert len(counts[False]) >= 3 and counts[False] == sorted(set(counts[False]))
    assert measured["stage"] == "done" and measured["stored"]["status"] == "ok"
    top = sum("_top_" in name for name in lake.asked)
    assert 2 < top <= plan["top_values_at_most"]
    assert plan["est_scan_bytes"] >= 1000 * (top + sum("_measures_" in name for name in lake.asked))
    assert plan["est_scan_bytes"] <= requests[True]["budget"]["max_scan_bytes_total"]


def test_batch_byte_limit_counts_the_serialized_payload_and_refuses_an_oversize_first_question():
    cells = _source_cells()
    q = cells["new_question"]({"query": "é" * 70, "answer": "parquet"}, "test", "measures")
    item = cells["pipeline_item"](q)
    size = len(json.dumps([item], ensure_ascii=False, separators=(",", ":")).encode())
    budget = {"batch_max_questions": 2, "batch_max_bytes": size}
    assert cells["cut_batch"]([q, q], budget) == [q]
    with pytest.raises(ValueError, match="test"):
        cells["cut_batch"]([q], dict(budget, batch_max_bytes=size - 1))


def test_failed_uniqueness_validation_and_composite_keys_remain_visible_without_draft_links(catalog_root, monkeypatch):
    import sys

    module = sys.modules[__name__]
    catalog, answer = _catalog_answer, _answer

    def metadata(kind):
        rows = catalog(kind)
        if kind == "keys":
            return [r for r in rows if r["table_name"] != "Account"]
        if kind == "foreign_keys":
            rows.append(dict(rows[0], ordinal=2, column_name="ParentAccountID", ref_column_name="Status"))
        return rows

    monkeypatch.setattr(module, "_catalog_answer", metadata)
    monkeypatch.setattr(module, "_answer", lambda q: [] if q["name"].endswith("_duplicates") else answer(q))
    monkeypatch.setitem(SOURCE["crm.Contact"], "OwnerAccountID", [1, 1, 2, 3])
    cells, lake = _source_cells(), SourceLake()
    _pipeline(cells, lake, _body(catalog_root, "validation", True))
    measured = _pipeline(cells, lake, _body(catalog_root, "validation", False))
    assert measured["status"] == "partial"
    failed = _by_column(measured["relationships"])["OwnerAccountID"]
    assert failed["outcome"] == "failed" and failed["matched_rows"] == 4 and failed["to_duplicate_keys"] is None
    summary = kit_relationships.source_related(measured, 0, 200)
    assert summary["joins"] == []
    notes = " ".join(summary["notes"])
    assert "OwnerAccountID" in notes and "failed" in notes and "AccountID,ParentAccountID" in notes


@pytest.mark.parametrize("enforced,invalid,expected", [(True, None, True), (False, 0, True), (False, 1, False), (False, None, False)])
def test_sampled_database_parent_requires_enforcement_or_a_full_key_answer(catalog_root, enforced, invalid, expected):
    cells, lake = _source_cells(), SourceLake()
    request = _body(catalog_root, "sampled-parent", False, [PARENT])
    request["budget"].update(full_scan_max_bytes=500, max_scan_bytes_total=1000000, max_scan_bytes_per_source=100000)
    asked = []

    def answer(item):
        name = item["name"]
        if name == "meta_keys":
            return [dict(row, is_enforced=enforced) for row in _answer(item)]
        if name.endswith("_parent_key"):
            asked.append(item)
            return [] if invalid is None else [{"invalid_parent_keys": invalid}]
        return _answer(item)

    result = drive_pipeline(cells, lake, request, answer)
    row = _by_column(result["relationships"])["ParentAccountID"]
    assert all(table["sampled"] for table in result["tables"])
    assert bool(asked) is (not enforced)
    if asked:
        assert all("HAVING COUNT_BIG(*) > 1 OR COUNT_BIG(" in item["query"] and "TABLESAMPLE" not in item["query"] for item in asked)
    assert (row["parent_key_verified"] is True) is expected
    link = {"from": "crm.Contact[ParentAccountID]", "to": "crm.Account[AccountID]"}
    assert any(all(j[k] == v for k, v in link.items()) for j in kit_relationships.source_related(result, 0, 200)["joins"]) is expected


@pytest.mark.parametrize("missing", [False, True])
def test_sql_checks_documented_pair_without_name_affinity(catalog_root, monkeypatch, missing):
    from spotultra.commands.shared.session import inputs

    monkeypatch.setitem(SOURCE["crm.Contact"], "Buyer", [1, 2, 9 if missing else 3, None])
    monkeypatch.setitem(TYPES, "Buyer", "int")
    cells, lake = _source_cells(), SourceLake()
    run = "documented-buyer"
    mapping = inputs.relationships([("crm.Contact[Buyer] -> crm.Account[AccountID]", "CRM dictionary (user confirmed)")])
    planned = _pipeline(cells, lake, _body(catalog_root, run, True))
    requests = kit_relationships.checks_for_request(planned, mapping, [], planned=True)
    assert len(requests) == 1 and requests[0]["origin"] == "documented"

    def answer(item):
        if item["name"].endswith("_parent_key"):
            assert "[AccountID]" in item["query"]
            return [{"invalid_parent_keys": 0}]
        if item["name"].endswith("_orphans") and "[Buyer]" in item["query"]:
            parent = set(SOURCE["crm.Account"]["AccountID"])
            return [{"orphan_rows": sum(v is not None and v not in parent for v in SOURCE["crm.Contact"]["Buyer"])}]
        return _answer(item)

    measured = drive_pipeline(cells, lake, _body(catalog_root, run, False, requests), answer)
    summary = kit_relationships.source_related(measured, 0, 200, mapping)
    [evidence] = summary["documented_relationships"]
    assert evidence["status"] == ("failed" if missing else "verified") and evidence["source"] == mapping[0].source
    assert any(link["from"] == "crm.Contact[Buyer]" and link["to"] == "crm.Account[AccountID]" for link in summary["joins"]) is (not missing)
    assert not any("Buyer" in note and "not a candidate" in note for note in summary["notes"])


def test_shared_table_word_still_matches_fully_measured_files_and_discovery_columns():
    profiles = [
        {"name": "SalesAccount", "rows": 5, "columns": [{"name": "Key", "distinct": 5, "type": "Int64"}]},
        {"name": "SalesOrder", "rows": 12, "columns": [{"name": "SalesID", "distinct": 4, "type": "Int64"}]},
    ]
    assert joins.links(joins.candidates(profiles)) == [{"from": "SalesOrder[SalesID]", "to": "SalesAccount[Key]"}]
    assert joins.candidates(profiles, database=True) == []


def test_source_top_batches_fit_the_remaining_scan_budget(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    plan, measure = (_body(catalog_root, "bounded-scans", size_only) for size_only in (True, False))
    for body in (plan, measure):
        body["budget"].update(max_top_columns=1, max_scan_bytes_total=4500)
    approved = _pipeline(cells, lake, plan)["measure_pass"]
    _pipeline(cells, lake, measure)
    assert approved["est_scan_bytes"] <= 4500
    assert sum("_top_" in q for q in lake.asked) <= approved["top_values_at_most"] <= 1


def test_shipped_odata_metadata_names_parse_navigation_and_keys(catalog_root):
    _, entry = entries.entry(catalog_root, "OData")
    source = kit_source.setup(catalog_root, entry, "OData", "sample")["resolved"]
    xml = f"""<Schema xmlns="{source["namespaces"]["edm"]}" Namespace="Shop">
    <EntityType Name="Customer"><Key><PropertyRef Name="Id"/></Key><Property Name="Id" Type="Edm.Int32"/>
    <NavigationProperty Name="Parent" Type="Shop.Customer"><ReferentialConstraint Property="Id" ReferencedProperty="Id"/></NavigationProperty>
    </EntityType><EntityContainer Name="Main"><EntitySet Name="Customers" EntityType="Shop.Customer">
    <NavigationPropertyBinding Path="Parent" Target="Customers"/></EntitySet></EntityContainer></Schema>"""
    cells = _source_cells()
    model = cells["build_model"](source, {"odata_metadata": xml})
    assert model["objects"]["Customers"]["keys"][0]["columns"] == ["Id"]
    relation = model["foreign_keys"][0]
    assert relation["to"] == "Customers" and relation["from_columns"] == relation["to_columns"] == ["Id"]


@pytest.mark.parametrize("question", ["meta_tables", "meta_foreign_keys"])
def test_missing_metadata_keeps_complete_versions_for_reuse(catalog_root, question):
    cells, lake = _source_cells(), SourceLake()
    _pipeline(cells, lake, _body(catalog_root, "original", True))
    original = _pipeline(cells, lake, _body(catalog_root, "original", False))
    for size_only in (True, False):
        attempted = _pipeline(cells, lake, _body(catalog_root, "refresh", size_only, refresh=True), missing=[question])
    assert attempted["status"] == attempted["stored"]["attempt"]["status"] == "partial"
    assert attempted["stored"]["contents"] == original["stored"]["contents"]
    reused = _pipeline(cells, lake, _body(catalog_root, "reuse", True))
    assert all(reused[kind] == original[kind] for kind in original["stored"]["contents"])


def test_empty_metadata_answer_is_a_successful_query(catalog_root, monkeypatch):
    import sys

    original = _catalog_answer
    monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", lambda kind: [] if kind == "foreign_keys" else original(kind))
    cells, lake = _source_cells(), SourceLake()
    _pipeline(cells, lake, _body(catalog_root, "empty-catalog-answer", True))
    measured = _pipeline(cells, lake, _body(catalog_root, "empty-catalog-answer", False))
    assert measured["stored"]["status"] == "ok" and measured["relationships"] == []


def test_unsized_views_disclose_unknown_cost_and_only_issue_row_capped_measurements(catalog_root, monkeypatch):
    import sys

    metadata, answer = _catalog_answer, _answer
    queries = []

    def views(kind):
        rows = metadata(kind)
        return [dict(row, table_type="VIEW", bytes=None, row_count=None) for row in rows] if kind == "tables" else rows

    def observe(item):
        if not item["name"].startswith("meta_"):
            queries.append(item["query"])
        return answer(item)

    monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", views)
    monkeypatch.setattr(sys.modules[__name__], "_answer", observe)
    cells, lake = _source_cells(), SourceLake()
    for size_only in (True, False):
        req = _body(catalog_root, "capped-reads", size_only)
        req["budget"].update(sample_rows=19, max_scan_bytes_total=1, max_scan_bytes_per_source=1, exact_row_count=True)
        result = _pipeline(cells, lake, req)
        if size_only:
            lines, total, *_ = kit_result.source_plan(result)
            assert total is None and all("would read unknown bytes" in line for line in lines)
            assert all(table["strategy"] == "capped" and table["est_scan_bytes"] is None for table in result["tables"])
            assert not queries and all("first 19 rows" in line and "entire input" in line and "unknown" in line for line in lines)
    assert queries and all(f"SELECT TOP ({req['budget']['sample_rows']}) * FROM" in q for q in queries)
    assert all(t["rows_total"] is None for t in result["tables"])


def test_comma_in_single_column_key_is_drafted_after_store_readback(catalog_root, monkeypatch):
    import sys

    metadata = _catalog_answer

    def renamed(kind):
        rows = metadata(kind)
        if kind == "foreign_keys":
            return [dict(row, column_name="Account,ID") if row["column_name"] == "AccountID" else row for row in rows]
        return rows

    monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", renamed)
    values = SOURCE["crm.Contact"]["AccountID"]
    monkeypatch.delitem(SOURCE["crm.Contact"], "AccountID")
    monkeypatch.setitem(SOURCE["crm.Contact"], "Account,ID", values)
    monkeypatch.setitem(TYPES, "Account,ID", "int")
    cells, lake = _source_cells(), SourceLake()
    _pipeline(cells, lake, _body(catalog_root, "comma-key", True))
    _pipeline(cells, lake, _body(catalog_root, "comma-key", False))
    reused = _pipeline(cells, lake, _body(catalog_root, "reused-comma", True))
    assert {"from": "crm.Contact[Account,ID]", "to": "crm.Account[AccountID]"} in kit_relationships.source_related(reused, 0, 200)["joins"]


def test_cli_finalizes_partial_profile_and_can_refresh_again_after_columns_return(catalog_root, tenant, capsys):
    cells, lake, missing = _source_cells(), SourceLake(), set()

    def service(body):
        return _pipeline(cells, lake, body, missing=missing)

    setup = _ready(tenant, capsys, service)
    code, first, err = drive(setup["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and first["joins"] == 2, err
    home = connection.home(catalog_root, SQL["id"])
    work = home / WORK_DIR / DISCOVERY_DIR
    draft = work / "model.draft.yaml"
    initial = draft.read_text()
    args = ["connection", "discover", SQL["id"], "--workspace", WS, "--refresh"]
    missing.add("meta_columns")
    code, result, err = drive(args, tenant, capsys)
    assert code == 0 and result["status"] == "partial" and result["joins"] == 0, err
    summary = json.loads((work / "profile.json").read_text())
    assert not summary["joins"] and any("enforces it" in note for note in summary["notes"])
    assert "partial" in (home / PROFILE_FILE).read_text()
    assert draft.read_text() != initial and "crm.Contact[Account ID]" not in draft.read_text()
    assert not _held(catalog_root)["kit_run"]
    missing.clear()
    code, recovered, err = drive(args, tenant, capsys)
    assert code == 0 and recovered["status"] == "ok" and recovered["joins"] == first["joins"], err
    assert draft.read_text() == initial and not _held(catalog_root)["kit_run"]


@pytest.mark.parametrize("defect", ["empty", "missing_measure", "duplicate", "invalid_count"])
def test_sql_aggregate_must_answer_each_requested_measure_before_replacing_the_profile(catalog_root, monkeypatch, defect):
    import sys

    cells, lake = _source_cells(), SourceLake()

    def collect(run, refresh):
        for plan in (True, False):
            result = _pipeline(cells, lake, _body(catalog_root, run, plan, refresh=refresh))
        return result

    original = collect("complete", False)
    answer = _answer

    def incomplete(item):
        rows = answer(item)
        if "_measures_" not in item["name"]:
            return rows
        if defect == "empty":
            return []
        if defect == "missing_measure":
            return rows[:-1]
        if defect == "duplicate":
            return rows[:-1] + rows[:1]
        return [dict(r, value="-1") if r["measure"] == "rows" else r for r in rows]

    with monkeypatch.context() as mp:
        mp.setattr(sys.modules[__name__], "_answer", incomplete)
        partial = collect("incomplete", True)
    assert partial["status"] == partial["stored"]["attempt"]["status"] == "partial"
    assert all(t["status"] == "failed" and t["error"] for t in partial["tables"])
    reused = _pipeline(cells, lake, _body(catalog_root, "reuse", True))
    assert reused["stored"]["contents"] == original["stored"]["contents"] and reused["tables"] == original["tables"]
    assert collect("recovered", True)["status"] == "ok"


def test_aggregate_aliases_distinguish_missing_values_from_null_and_a_zero_count():
    cells = _source_cells()
    q = {"answer": "json", "aliases": {"n": ["", "rows"], "lo": ["Key", "min"]}}
    source = {"aggregate": {"result_list": "value"}}
    assert cells["measure_triples"](q, {"value": [{"n": 0, "lo": None}]}, source) == [("", "rows", 0), ("Key", "min", None)]
    assert not cells["measure_triples"](q, {"value": [{"n": 0}]}, source)


def test_draft_render_failure_keeps_previous_local_files_and_the_completed_run_can_be_retried(catalog_root, tenant, capsys, monkeypatch):
    from spotultra.core.discovery import draft

    cells, lake = _source_cells(), SourceLake()
    setup = _ready(tenant, capsys, lambda body: _pipeline(cells, lake, body))
    code, _, err = drive(setup["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0, err
    home = connection.home(catalog_root, SQL["id"])
    folder = home / WORK_DIR / DISCOVERY_DIR
    files = [home / PROFILE_FILE, folder / "profile.json", folder / "model.draft.yaml"]
    before = [p.read_bytes() for p in files]
    argv = ["connection", "discover", SQL["id"], "--workspace", WS, "--refresh"]

    def fail(*args):
        raise ProjectError("draft render failed")

    with monkeypatch.context() as mp:
        mp.setattr(draft, "model_yaml", fail)
        code, _, err = drive(argv, tenant, capsys)
    assert code != 0 and "draft render failed" in err
    assert [p.read_bytes() for p in files] == before and _held(catalog_root)["kit_run"]
    code, output, err = drive(argv, tenant, capsys)
    assert code == 0 and output["status"] == "ok" and not _held(catalog_root)["kit_run"], err


def test_empty_catalog_refresh_and_reuse_retire_only_the_generated_draft(catalog_root, tenant, capsys, monkeypatch):
    import sys

    cells, lake = _source_cells(), SourceLake()
    setup = _ready(tenant, capsys, lambda body: _pipeline(cells, lake, body))
    code, original, err = drive(setup["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and original["tables"] == 2, err
    home = connection.home(catalog_root, SQL["id"])
    work = home / WORK_DIR / DISCOVERY_DIR
    authored, generated = home / "model.yaml", work / "model.draft.yaml"
    previous = generated.read_bytes()
    authored.write_text("owned by the user")
    argv = ["connection", "discover", SQL["id"], "--workspace", WS]
    with monkeypatch.context() as mp:
        mp.setattr(sys.modules[__name__], "_catalog_answer", lambda kind: [])
        code, empty, err = drive([*argv, "--refresh"], tenant, capsys)
    assert code == 0 and empty["tables"] == 0 and empty["status"] == "ok", err
    assert not generated.exists() and json.loads((work / "profile.json").read_text())["tables"] == []
    code, reused, err = drive(argv, tenant, capsys)
    assert code == 0 and reused["tables"] == 0 and not generated.exists(), err
    assert authored.read_text() == "owned by the user" and not _held(catalog_root)["kit_run"]
    code, recovered, err = drive([*argv, "--refresh"], tenant, capsys)
    assert code == 0 and recovered["tables"] == 2 and generated.read_bytes() == previous, err


@pytest.mark.parametrize(
    ("metric", "bad"), [("nonnull", "-1"), ("nonnull", "4"), ("distinct", "4"), ("blank", "4"), ("cast_integer", "-1"), ("max_len", "1.5")]
)
def test_invalid_column_counts_preserve_complete_versions_and_can_be_refreshed(catalog_root, monkeypatch, metric, bad):
    import sys

    cells, lake = _source_cells(), SourceLake()

    def collect(run):
        _pipeline(cells, lake, _body(catalog_root, run, True, refresh=True))
        return _pipeline(cells, lake, _body(catalog_root, run, False, refresh=True))

    original = collect("counts-good")
    answer = _answer

    def damaged(item):
        rows = answer(item)
        return [dict(row, value=bad) if (row.get("column_name"), row.get("measure")) == ("Status", metric) else row for row in rows]

    with monkeypatch.context() as mp:
        mp.setattr(sys.modules[__name__], "_answer", damaged)
        incomplete = collect("counts-bad")
    assert incomplete["status"] == "partial" and incomplete["stored"]["attempt"]["status"] == "partial"
    reused = _pipeline(cells, lake, _body(catalog_root, "counts-reuse", True))
    assert reused["columns"] == original["columns"] and reused["stored"]["contents"] == original["stored"]["contents"]
    assert collect("counts-retry")["status"] == "ok"


def test_counts_use_configured_text_normalization_and_distinguish_estimates_and_lengths():
    cells = _source_cells()
    assert cells["count_answer"]("\ufeff23") == 23 and cells["count_answer"]("  \ufeff0  ") == 0
    assert cells["count_answer"]("\ufeff-1") is None
    target = {"rows": 3, "columns": {}}
    cells["measured_columns"](target, [("C", "nonnull", "2"), ("C", "distinct_approx", "4"), ("C", "max_len", "10"), ("C", "min", None)], "first")
    assert "incomplete" not in target
    cells["measured_columns"](target, [("C", "distinct", "3")], "second")
    assert target["incomplete"] == "second" and "distinct" not in target["columns"]["C"]


@pytest.mark.parametrize("frequency", [-1, 5])
def test_invalid_top_value_counts_are_not_saved_as_measurements(frequency):
    cells = _source_cells()
    measured = {"tables": {"T": {"rows": 3, "top": {}, "failed": []}}}
    q = {"name": "top", "kind": "top_values", "object": "T", "columns": ["C"]}
    cells["absorb"](measured, [q], {"top": [{"column_name": "C", "value": "A", "frequency": frequency}]}, set(), {})
    assert measured["tables"]["T"]["incomplete"] == "top" and not measured["tables"]["T"]["top"]


def test_invalid_database_definition_stops_before_refresh_and_its_repair_allows_retry(catalog_root, tenant, capsys):

    cells, lake = _source_cells(), SourceLake()
    setup = _ready(tenant, capsys, lambda req: _pipeline(cells, lake, req))
    code, original, err = drive(setup["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and original["tables"] == 2, err
    saved = dict(lake.lake.files)
    definition = _body(catalog_root, "check", True)["source"]["resolved"]
    definition["name"] = "custom-sql"
    table_question = definition["metadata"].pop("tables")
    _, entry = entries.entry(catalog_root, "SQL")

    def install():
        _add_user(catalog_root, "custom-sql", definition, "SQL", dict(entry, source="custom-sql"))

    install()
    argv = ["connection", "discover", SQL["id"], "--workspace", WS]
    for flags in (["--refresh"], []):
        tenant.calls.clear()
        code, _, err = drive([*argv, *flags], tenant, capsys)
        assert code != 0 and "metadata.tables.query" in err
        assert "run_item_job" not in _tools(tenant) and lake.lake.files == saved and not _held(catalog_root)["kit_run"]
    definition["metadata"]["tables"] = table_question
    install()
    code, restored, err = drive([*argv, "--refresh"], tenant, capsys)
    assert code == 0 and restored["status"] == "ok" and restored["tables"] == 2, err


@pytest.mark.parametrize(("suffix", "field"), [("_orphans", "orphan_rows"), ("_duplicates", "duplicate_keys")])
def test_scalar_relationship_evidence_is_unambiguous_through_refresh_reuse_and_retry(catalog_root, monkeypatch, suffix, field):
    import sys

    module = sys.modules[__name__]
    metadata, answer = _catalog_answer, _answer
    if field == "duplicate_keys":

        def without_parent_key(kind):
            rows = metadata(kind)
            return [r for r in rows if r["table_name"] != "Account"] if kind == "keys" else rows

        monkeypatch.setattr(module, "_catalog_answer", without_parent_key)
    monkeypatch.setitem(SOURCE["crm.Contact"], "OwnerAccountID", [1, 1, 2, 3])
    cells, lake = _source_cells(), SourceLake()

    def collect(run, refresh):
        _pipeline(cells, lake, _body(catalog_root, run, True, refresh=refresh))
        return _pipeline(cells, lake, _body(catalog_root, run, False, refresh=refresh))

    original = collect("scalar-original", False)
    link = {"from": "crm.Contact[OwnerAccountID]", "to": "crm.Account[AccountID]"}
    assert original["status"] == "ok" and link in kit_relationships.source_related(original, 0, 200)["joins"]
    with monkeypatch.context() as mp:
        mp.setattr(module, "_answer", lambda item: [{field: 0}, {field: 1}] if item["name"].endswith(suffix) else answer(item))
        failed = collect("scalar-conflict", True)
    assert failed["status"] == "partial" and failed["stored"]["attempt"]["status"] == "partial"
    assert _by_column(failed["relationships"])["OwnerAccountID"]["outcome"] == "failed"
    assert link not in kit_relationships.source_related(failed, 0, 200)["joins"]
    reused = _pipeline(cells, lake, _body(catalog_root, "scalar-reuse", True))
    assert reused["relationships"] == original["relationships"] and reused["stored"]["contents"] == original["stored"]["contents"]
    assert collect("scalar-retry", True)["status"] == "ok"


def test_scalar_counts_require_one_row_and_one_unambiguous_count_field():
    read = _source_cells()["scalar_count"]
    for answer in ([], [{"row_count": 2}, {"row_count": 2}], [{}], [{"row_count": 2, "ROW_COUNT": 3}], [None], [{"row_count": -1}]):
        assert read(answer, "row_count", "row_count") is None
    assert read([{"ROW_COUNT": 0}], "row_count", "row_count") == 0


def test_grouped_counts_respect_both_populations_and_preserve_valid_null_buckets():
    read = _source_cells()["top_frequencies"]
    table = {"rows": 5, "columns": {"C": {"nonnull_any": 2}}}

    def groups(*counts):
        return read([{"column_name": "C", "value": v, "frequency": n} for v, n in counts], ["C"], table)

    assert groups(("a", 1), ("b", 1), (None, 3)) == {"C": [["a", 1], ["b", 1], [None, 3]]}
    assert groups(("a", 2)) == {"C": [["a", 2]]}
    assert groups(("a", 1), ("b", 2)) is None
    assert groups((None, 4)) is None
    assert groups(("a", 1), ("a", 1)) is None


@pytest.mark.parametrize("histogram", [False, True])
def test_sql_server_long_values_survive_queries_and_profile_reload(catalog_root, monkeypatch, histogram):
    cells, lake = _source_cells(), SourceLake()
    prefix = ("x" if histogram else "界") * 4000
    low, high = prefix + "A", prefix + "Z"
    monkeypatch.setitem(SOURCE["crm.Account"], "Status", [low, high, low])
    monkeypatch.setitem(TYPES, "Status", "varchar" if histogram else "nvarchar")
    stats = dict(
        schema_name="crm",
        table_name="Account",
        column_name="Status",
        stats_name="status",
        last_updated="2026-11-27",
        stats_rows=3,
        rows_sampled=3,
        modification_counter=0,
    )

    def catalog(kind):
        if histogram and kind == "statistics":
            return [dict(stats, null_rows=0, distinct_estimate=2, min_value=low, max_value=high)]
        if histogram and kind == "frequent_values":
            return [
                dict(stats, distinct_values=2, value=value, frequency=count, value_rank=rank) for rank, (value, count) in enumerate([(low, 2), (high, 1)], 1)
            ]
        return _catalog_answer(kind)

    queries = {}

    def answer(item):
        queries[item["name"]] = item["query"].lower()
        return sql_answer(item, catalog)

    for size_only in (True, False):
        measured = drive_pipeline(cells, lake, _body(catalog_root, "long-values", size_only), answer)
    assert measured["status"] == "ok"
    saved = drive_pipeline(cells, lake, _body(catalog_root, "reload-long-values", True), answer)
    summary = kit_relationships.profile(saved)
    account = next(t for t in summary["tables"] if t["name"] == "crm.Account")
    column = next(c for c in account["columns"] if c["name"] == "Status")
    assert (column["min"], column["max"]) == (low, high)
    assert column["values"] == [{"value": low, "count": 2}, {"value": high, "count": 1}]
    assert all(f"convert(nvarchar(max), {key}.k)" in queries["meta_statistics"] for key in ("lo", "hi"))
    assert "convert(nvarchar(max), f.k)" in queries["meta_frequent_values"]
    if not histogram:
        measures = " ".join(query for name, query in queries.items() if "_measures_" in name)
        assert all(f"n'status', n'{metric}', convert(nvarchar(max)," in measures for metric in ("min", "max"))
        assert any(
            "n'status', convert(nvarchar(max)," in query and "group by u.column_name, u.value" in query for name, query in queries.items() if "_top_" in name
        )


def test_impossible_column_frequency_does_not_replace_the_stored_values(catalog_root, monkeypatch):
    import sys

    cells, lake = _source_cells(), SourceLake()
    monkeypatch.setitem(SOURCE["crm.Account"], "Status", ["A", None, None])
    original_answer = _answer

    def collect(run, refresh, invalid):
        def reply(item):
            rows = original_answer(item)
            if "_top_" in item["name"]:
                return [dict(row, frequency=3) if invalid and row["column_name"] == "Status" else row for row in rows if row["value"] is not None]
            return rows

        with monkeypatch.context() as mp:
            mp.setattr(sys.modules[__name__], "_answer", reply)
            _pipeline(cells, lake, _body(catalog_root, run, True, refresh=refresh))
            return _pipeline(cells, lake, _body(catalog_root, run, False, refresh=refresh))

    good = collect("frequency-good", False, False)
    assert good["status"] == "ok" and any(v["column_name"] == "Status" and v["count"] == 1 for v in good["values"])
    partial = collect("frequency-bad", True, True)
    assert partial["status"] == partial["stored"]["attempt"]["status"] == "partial"
    reused = _pipeline(cells, lake, _body(catalog_root, "frequency-reuse", True))
    assert reused["values"] == good["values"] and reused["stored"]["contents"] == good["stored"]["contents"]
    assert collect("frequency-retry", True, False)["status"] == "ok"


@pytest.mark.parametrize("stats_nulls", [False, True])
@pytest.mark.parametrize("stats_values", [False, True])
def test_publication_checks_the_selected_frequency_against_the_selected_null_count(catalog_root, monkeypatch, stats_nulls, stats_values):
    import sys

    cells, lake = _source_cells(), SourceLake()
    metadata, answer = _catalog_answer, _answer
    monkeypatch.setitem(SOURCE["crm.Account"], "Status", ["A", None, None])
    stat = {
        "schema_name": "crm",
        "table_name": "Account",
        "column_name": "Status",
        "stats_name": "status_histogram",
        "last_updated": "2026-11-27",
        "stats_rows": 3,
        "rows_sampled": 3,
        "modification_counter": 0,
    }

    def collect(run, frequency):
        def catalog(kind):
            if kind == "statistics" and stats_nulls:
                return [dict(stat, null_rows=2, distinct_estimate=1, min_value="A", max_value="A")]
            if kind == "frequent_values" and stats_values:
                return [dict(stat, distinct_values=1, value="A", value_rank=1, frequency=frequency)]
            return metadata(kind)

        def reply(item):
            rows = answer(item)
            if "_top_" not in item["name"]:
                return rows
            return [dict(row, frequency=frequency) if row["column_name"] == "Status" else row for row in rows if row["value"] is not None]

        with monkeypatch.context() as mp:
            mp.setattr(sys.modules[__name__], "_catalog_answer", catalog)
            mp.setattr(sys.modules[__name__], "_answer", reply)
            _pipeline(cells, lake, _body(catalog_root, run, True, refresh=True))
            return _pipeline(cells, lake, _body(catalog_root, run, False, refresh=True))

    good = collect("initial", 1)
    assert good["status"] == "ok"
    failed = collect("inconsistent", 3)
    assert failed["status"] == failed["stored"]["attempt"]["status"] == "partial"
    assert not any(v["count"] == 3 for v in failed["values"] if v["column_name"] == "Status")
    reused = _pipeline(cells, lake, _body(catalog_root, "reuse", True))
    assert reused["stored"]["contents"] == good["stored"]["contents"]
    assert reused["values"] == good["values"] and reused["columns"] == good["columns"]
    assert collect("corrected", 1)["status"] == "ok"


@pytest.mark.parametrize(("rows", "width"), [(5_000_001, 1), (250, 31)])
@pytest.mark.parametrize("approximate", [False, True])
def test_distinct_precision_respects_preference_at_any_size(catalog_root, rows, width, approximate):
    cells = _source_cells()
    req = _body(catalog_root, "distinct", False)
    opts = req["options"]
    assert opts["approximate_distinct"] is False
    opts["approximate_distinct"] = approximate
    src = req["source"]["resolved"]
    columns = [{"name": f"c{i}", "type_class": "string", "nullable": True} for i in range(width)]
    obj = {"columns": columns, "keys": [], "indexes": [], "key": "T"}
    model = {"statistics": {}, "frequent": {}}
    entry = {"est_rows": rows, "strategy": "whole"}
    _, asks = cells["table_plan"](obj, entry, model, src, req["budget"], opts)
    measure = "distinct_approx" if approximate else "distinct"
    assert [c["name"] for c, m in asks if m == measure] == [c["name"] for c in columns]

    class FileEngine:
        dialect = "spark"

        def columns(self, view):
            return [(c["name"], "string") for c in columns]

        def query(self, sql):
            assert ("approx_count_distinct(" in sql.lower()) is approximate
            return [{f"c{i}_distinct": 200 for i in range(width)}]

    profiled, _ = cells["profile_columns"](FileEngine(), "v", rows, opts)
    assert [c["distinct_exact"] for c in profiled] == [not approximate] * width


def test_stats_estimate_requires_opt_in_and_profile_labels_it(catalog_root):
    cells = _source_cells()
    req = _body(catalog_root, "distinct_stats", False)
    opts, src = req["options"], req["source"]["resolved"]
    col = {"name": "Code", "type_class": "numeric", "nullable": True}
    obj = {"columns": [col], "keys": [], "indexes": [], "key": "T"}
    stat = {"rows": 10, "rows_sampled": 10, "modification_counter": 0, "distinct_estimate": 7}
    model = {"statistics": {("T", "Code"): [stat]}, "frequent": {}}
    e = {"strategy": "whole"}
    plan, asks = cells["table_plan"](obj, e, model, src, req["budget"], opts)
    assert "distinct" not in plan["Code"]["covered"] and (col, "distinct") in asks
    opts["approximate_distinct"] = True
    plan, asks = cells["table_plan"](obj, e, model, src, req["budget"], opts)
    assert plan["Code"]["covered"]["distinct"] == "statistics" and (col, "distinct_approx") not in asks
    from spotultra.core.discovery import render

    result = {"source": "T", "column_name": "Code", "data_type": "int", "type_class": "numeric", "distinct_count": 7, "distinct_exact": False}
    shown = kit_result._column(result, {})
    assert shown["distinct"] == 7 and shown["distinct_exact"] is False
    assert "7 (estimate)" in render._row(shown)
    src["measures"].pop("distinct_approx")
    _, asks = cells["table_plan"](obj, {"strategy": "sample"}, model, src, req["budget"], opts)
    assert (col, "distinct") in asks
    req["options"]["approximate_distinct"] = "false"
    with pytest.raises(ValueError, match="approximate_distinct"):
        cells["parse_request"](req)


def test_cli_approved_sample_estimate_matches_the_measures_and_top_value_queries(catalog_root, tenant, capsys, monkeypatch):
    import sys

    cells, lake, queries = _source_cells(), SourceLake(), []
    original_catalog, answer = _catalog_answer, _answer

    def catalog(kind):
        rows = original_catalog(kind)
        if kind == "tables":
            return [dict(row, bytes=1000000, row_count=10000) for row in rows]
        if kind == "statistics":
            return [
                {
                    "schema_name": "crm",
                    "table_name": "Account",
                    "column_name": "Status",
                    "stats_name": "full",
                    "stats_rows": 10000,
                    "rows_sampled": 10000,
                    "modification_counter": 0,
                    "null_rows": 9500,
                    "distinct_estimate": 2,
                }
            ]
        return rows

    def reply(item):
        if not item["name"].startswith("meta_"):
            queries.append(item["query"])
        return answer(item)

    monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", catalog)
    monkeypatch.setattr(sys.modules[__name__], "_answer", reply)
    settings = catalog_root / "_settings" / "discovery.yaml"
    given = yaml.safe_load(settings.read_text())
    given["sample_rows"] = 10
    given["profiling"]["budget"].update(full_scan_max_bytes=1000, max_scan_bytes_total=10000, max_scan_bytes_per_source=5000, exact_row_count=False)
    settings.write_text(yaml.safe_dump(given))
    setup = _ready(tenant, capsys, lambda body: _pipeline(cells, lake, body))
    code, pause, err = drive(setup["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and not queries, err
    text = pause["needs_user"]["text"]
    assert "sample" in text and "about 4000 bytes" in text
    code, done, err = drive(pause["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0 and done["status"] == "ok", err
    assert len(queries) == 4 and all("TABLESAMPLE SYSTEM (10 ROWS)" in q for q in queries)
    definition = _body(catalog_root, "definition", True)["source"]["resolved"]
    _, entry = entries.entry(catalog_root, "SQL")
    sample = definition["reads"]["sample"]

    clause = definition["sampling_clause"]

    def install(read, sampling=clause):
        definition["reads"]["sample"] = read
        definition["sampling_clause"] = sampling
        _add_user(catalog_root, "sample-control", dict(definition, name="sample-control"), "SQL", dict(entry, source="sample-control"))

    argv = ["connection", "discover", SQL["id"], "--workspace", WS, "--refresh"]
    for read in (definition["reads"]["whole"], "  " + definition["reads"]["whole"] + "  "):
        queries.clear()
        install(read)
        code, _, err = drive(argv, tenant, capsys)
        assert code != 0 and "reads.sample" in err and not queries
    install(sample, clause.replace(" ROWS", " PERCENT"))
    tenant.calls.clear()
    code, result, err = drive(argv, tenant, capsys, authorize=False)
    assert code != 0 and "sampling_clause" in err and "run_item_job" not in _tools(tenant)
    assert not queries and not (isinstance(result, dict) and "needs_user" in result)
    install(sample)
    code, retried, err = drive(argv, tenant, capsys)
    assert code == 0 and retried["status"] == "ok" and queries and all("TABLESAMPLE SYSTEM (10 ROWS)" in q for q in queries), err


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("sampling_clause", "TABLESAMPLE SYSTEM ({rows} PERCENT) REPEATABLE ({seed})"),
        ("sampling_clause", "TABLESAMPLE SYSTEM ({rows}) REPEATABLE ({seed})"),
        ("sampling_clause", "SAMPLE {rows} BLOCKS"),
        ("sampling_clause", "TABLESAMPLE SYSTEM ({rows}00 ROWS) REPEATABLE ({seed})"),
        ("sampling_clause", "TABLESAMPLE SYSTEM ({seed} ROWS) REPEATABLE ({rows})"),
        ("sample", "{table} TABLESAMPLE SYSTEM ({rows} PERCENT) /* {sampling_clause} */"),
        ("capped", "(SELECT TOP ({rows}) PERCENT * FROM {table}) r"),
        ("capped", "(SELECT * FROM {table} LIMIT {rows} * 1000) r"),
    ],
)
def test_unverified_units_are_rejected_by_checker_and_packaged_query_generator(catalog_root, path, form):

    from spotultra.core.profiling import validate
    from spotultra.errors import SpecError

    body = _body(catalog_root, "unit-test", True)
    source = body["source"]["resolved"]
    if path == "sampling_clause":
        source[path] = form
    else:
        source["reads"][path] = form
    _add_user(catalog_root, "unit-test", dict(source, name="unit-test"))
    with pytest.raises(SpecError, match="row-count"):
        validate.check(catalog_root, _run_settings(), "unit-test")
    cells = _source_cells()
    engine = cells["questions_for"](source, body["budget"], body["options"])
    table = {"schema": "crm", "name": "Contact"}
    with pytest.raises(ValueError, match="row-count"):
        engine.read(table, "capped" if path == "capped" else "sample")


def test_row_unit_estimate_rounds_up_at_the_budget_boundary(catalog_root):
    body = _body(catalog_root, "round-up", True)
    budget = dict(body["budget"], full_scan_max_bytes=0, sample_rows=2, max_scan_bytes_total=1)
    source = body["source"]["resolved"]
    cells = _source_cells()
    questions = cells["questions_for"](source, budget, body["options"])
    table = {"schema": "crm", "name": "Account", "is_view": False, "bytes": 11, "row_count": 20}
    assert cells["plan_read"](table, questions, source, budget, 0)["strategy"] == "skip"
    budget["max_scan_bytes_total"] = 2
    plan = cells["plan_read"](table, questions, source, budget, 0)
    assert (plan["strategy"], plan["est_rows"], plan["est_bytes"]) == ("sample", 2, 2)
    assert "TABLESAMPLE SYSTEM (2 ROWS)" in questions.read(table, plan["strategy"])


def test_sample_limit_uses_the_same_integer_for_the_plan_and_the_rendered_read(catalog_root):
    body = _body(catalog_root, "size", True)
    source = body["source"]["resolved"]
    cells = _source_cells()
    table = {"schema": "crm", "name": "Account", "is_view": False, "bytes": 100, "row_count": 3}
    budget = dict(body["budget"], full_scan_max_bytes=1, sample_rows=8)
    questions = cells["questions_for"](source, budget, body["options"])
    plan = cells["plan_read"](table, questions, source, budget, 0)
    assert (plan["est_rows"], plan["est_bytes"]) == (3, 100)
    assert "TABLESAMPLE SYSTEM (3 ROWS)" in questions.read(table, plan["strategy"])
    for invalid in (-1, 0, True, 1.5, "8 PERCENT"):
        budget["sample_rows"] = invalid
        with pytest.raises(ValueError, match="integer"):
            cells["plan_read"](table, questions, source, budget, 0)
    budget.update(sample_rows=8, sample_seed="invalid")
    with pytest.raises(ValueError, match="seed"):
        questions.read(table, "sample")


def test_source_completion_uses_the_route_label_in_notebook_and_cli(catalog_root, tmp_path, monkeypatch, request):
    from spotultra import config, datafiles

    copied = shutil.copytree(config.corpus_root() / "cli", tmp_path / "corpus" / "cli")
    route_file = copied.joinpath(*datafiles.PROFILING_KIT_ROUTE)
    route = yaml.safe_load(route_file.read_text())
    previous = route["result"]["done"]
    route["result"]["done"] = "finished-by-config"
    route_file.write_text(yaml.safe_dump(route))
    monkeypatch.setenv("SPOTULTRA_CORPUS_ROOT", str(copied.parent))
    config.data.cache_clear()
    request.addfinalizer(config.data.cache_clear)
    cells, lake = _source_cells(), SourceLake()
    plan = _body(catalog_root, "configured-completion", True)
    measure = _body(catalog_root, "configured-completion", False)
    _pipeline(cells, lake, plan)
    result = _pipeline(cells, lake, measure)
    assert result["stage"] == route["result"]["done"] and result["status"] == "ok" and result["stored"]
    assert kit_result.progress({"stage": result["stage"], "questions": result["questions"]})[0]
    assert not kit_result.progress({"stage": previous})[0]
    assert cells["status_doc"]({"run_id": measure["run_id"], "stage": result["stage"], "asked": [], "empty": []}, [], set())["done"]
    asked = list(lake.asked)
    repeated = _pipeline(cells, lake, measure)
    assert repeated == result and lake.asked == asked


@pytest.mark.parametrize("previous,empty", [(False, False), (True, False), (True, True), (False, True)])
def test_database_kit_record_failure_restores_files_and_reuses_completed_measurement(catalog_root, tenant, capsys, monkeypatch, previous, empty):
    import sys

    from spotultra.core import raw

    cells, lake = _source_cells(), SourceLake()
    plan = _ready(tenant, capsys, lambda body: _pipeline(cells, lake, body))
    argv = plan["needs_user"]["then"][1:]
    if previous:
        code, first, err = drive(argv, tenant, capsys)
        assert code == 0 and first["tables"] == 2, err
        argv = ["connection", "discover", SQL["id"], "--workspace", WS, "--refresh"]
    if empty:
        monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", lambda kind: [])
    home = connection.home(catalog_root, SQL["id"])
    folder = home / WORK_DIR / DISCOVERY_DIR
    paths = [home / PROFILE_FILE, folder / "profile.json", folder / "model.draft.yaml"]
    before = [p.read_bytes() if p.exists() else None for p in paths]
    record = home / connection.RECORD_FILE
    old_record = record.read_bytes()
    write_json = raw.write_json

    def interrupt(path, content):
        if path == record and "profile" in content:
            raise ProjectError("connection publication interrupted")
        write_json(path, content)

    with monkeypatch.context() as mp:
        mp.setattr(raw, "write_json", interrupt)
        code, _, err = drive(argv, tenant, capsys)
    assert code == 2 and "connection publication interrupted" in err
    assert record.read_bytes() == old_record and _held(catalog_root)["kit_run"]
    assert [p.read_bytes() if p.exists() else None for p in paths] == before
    measured = list(lake.asked)
    versions = {path: len(history) for path, history in lake.lake.delta.items()}
    tenant.calls.clear()
    code, result, err = drive(argv, tenant, capsys)
    assert code == 0 and result["status"] == "ok", err
    assert lake.asked == measured and {path: len(history) for path, history in lake.lake.delta.items()} == versions
    assert not any(tool in {"deploy_item", "run_item_job"} for tool, _ in tenant.calls), [tool for tool, _ in tenant.calls]
    assert paths[-1].exists() is not empty and not _held(catalog_root)["kit_run"]


def test_columns_only_store_reuses_versioned_facts_and_remeasures_unknown_identity(catalog_root, tenant, capsys):
    source_name = "column-observations"
    entry = {**entries.entry(catalog_root, "SQL")[1], "source": source_name, "structure": "column-facts"}
    _add_user(catalog_root, source_name, {"name": source_name, "extends": "tsql"}, "SQL", entry)
    manifest = _user(catalog_root) / "manifest.json"
    definition = json.loads(manifest.read_text())
    definition.setdefault("structures", {})["column-facts"] = {"columns": {"holds": "per-column observations"}}
    manifest.write_text(json.dumps(definition))
    code, _, err = drive(["profile-source", "check", source_name], tenant, capsys)
    assert code == 0, err
    cells, lake, results = _source_cells(), SourceLake(), []

    def pipeline(body):
        results.append(drive_pipeline(cells, lake, body))
        return results[-1]

    initial = _ready(tenant, capsys, pipeline)
    argv = ["connection", "discover", SQL["id"], "--workspace", WS]

    def discover(args):
        code, result, err = drive(args, tenant, capsys)
        assert code == 0 and result["status"] == "ok", err
        return results[-1]

    first = discover(initial["needs_user"]["then"][1:])
    assert set(first["stored"]["contents"]) == {"columns"} and first["columns"] and "tables" not in first
    lake.asked.clear()
    repeated = discover(argv)
    assert not lake.asked and repeated["columns"] == first["columns"] and repeated["stored"] == first["stored"]

    record = dict(first["stored"])
    del record[cells["settings"]()["inventory_provenance"]["field"]]
    folder = cells["folder_of"](record["details"]["type"], record["connection"])
    lake.files[cells["record_path"](folder)] = json.dumps(record)
    recovered = discover(argv)
    assert "meta_tables" in lake.asked and recovered["columns"] == first["columns"]
    assert recovered["stored"]["contents"]["columns"] > record["contents"]["columns"]
    lake.asked.clear()
    assert discover(argv)["stored"] == recovered["stored"] and not lake.asked


def test_large_tables_use_the_configured_preview_only_within_the_scan_budget(catalog_root):
    body = _body(catalog_root, "fallback", True)
    cells = _source_cells()
    source = dict(body["source"]["resolved"], sampling_clause="")
    budget = dict(body["budget"], sample_rows=13, full_scan_max_bytes=50, max_scan_bytes_per_source=100, max_scan_bytes_total=100)
    table = {"key": "crm.Account", "schema": "crm", "name": "Account", "is_view": False, "bytes": 1_500_000_000_000, "row_count": 500_000_000_000}
    questions = cells["questions_for"](source, budget, body["options"])
    plan = cells["plan_read"](table, questions, source, budget, 0)
    assert (plan["strategy"], plan["est_rows"], plan["est_bytes"]) == ("capped", 13, 39)
    assert "TOP (13)" in questions.read(table, plan["strategy"]) and "first 13 rows" in plan["note"]
    assert cells["plan_read"](table, questions, source, budget, 62)["strategy"] == "skip"
    source["capped_read_cost"] = "whole"
    plan = cells["plan_read"](table, questions, source, budget, 0)
    assert plan["strategy"] == "skip" and "over the per-source budget" in plan["note"]
    assert cells["plan_read"](dict(table, bytes=80), questions, source, budget, 0)["strategy"] == "capped"
    source["reads"] = dict(source["reads"], capped="")
    plan = cells["plan_read"](table, questions, source, budget, 0)
    assert plan["strategy"] == "skip" and "neither a native sample nor a bounded row read" in plan["note"]


def test_capped_source_profile_uses_the_same_limit_for_measurements_and_top_values(catalog_root):
    cells, lake, sent = _source_cells(), SourceLake(), []

    def answer(item):
        if item["name"] == "meta_tables":
            return [dict(table, bytes=1_500_000_000_000, row_count=500_000_000_000) for table in _answer(item)]
        if not item["name"].startswith("meta_"):
            sent.append(item["query"])
        return _answer(item)

    req = _body(catalog_root, "bounded-preview", False)
    req["source"]["resolved"]["sampling_clause"] = ""
    req["budget"].update(full_scan_max_bytes=1, sample_rows=7)
    result = drive_pipeline(cells, lake, req, answer)
    assert result["status"] == "ok"
    assert sent and all("SELECT TOP (7) * FROM" in query for query in sent)
    assert all(t["strategy"] == "capped" and t["sampled"] and t["rows_profiled"] is not None for t in result["tables"])
    summary = kit_relationships.source_related(result, 0, 200)
    assert any("first 7 rows" in note and "rows profiled" in note for note in summary["notes"])


@pytest.mark.parametrize("capability", ["streaming", "whole", "unavailable"])
def test_cli_explains_unknown_size_before_any_data_query(catalog_root, tenant, capsys, monkeypatch, capability):
    import sys

    original = _catalog_answer

    def metadata(kind):
        rows = original(kind)
        return [dict(row, bytes=None, row_count=37) for row in rows] if kind == "tables" else rows

    monkeypatch.setattr(sys.modules[__name__], "_catalog_answer", metadata)
    cells, lake, queries = _source_cells(), SourceLake(), []

    def reply(q):
        if not q["name"].startswith("meta_"):
            queries.append(q["query"])
        return _answer(q)

    definition = _body(catalog_root, "definition", True)["source"]["resolved"]
    definition["capped_read_cost"] = "whole" if capability == "whole" else "streaming"
    if capability == "unavailable":
        definition["reads"]["capped"] = ""
    _, entry = entries.entry(catalog_root, "SQL")
    _add_user(catalog_root, "unsized-reader", dict(definition, name="unsized-reader"), "SQL", dict(entry, source="unsized-reader"))
    path = catalog_root / "_settings" / "discovery.yaml"
    settings = yaml.safe_load(path.read_text())
    settings["sample_rows"] = 19
    path.write_text(yaml.safe_dump(settings))
    setup = _ready(tenant, capsys, lambda req: drive_pipeline(cells, lake, req, reply))
    code, pause, error = drive(setup["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and not queries, error
    notice = pause["needs_user"]["text"]
    assert "crm.Account" in notice
    if capability == "streaming":
        assert "first 19 rows" in notice and "byte" in notice.lower() and "unknown" in notice
    else:
        assert "full scan" in notice and "metadata" in notice and "skip" in notice
    code, result, error = drive(pause["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0, error
    if capability == "streaming":
        assert queries and all("TOP (19)" in q for q in queries)
    else:
        assert not queries and result["tables"] == 0
        home = connection.home(catalog_root, SQL["id"])
        markdown = read_utf8(home / PROFILE_FILE)
        assert "Source metadata for datasets without a row scan" in markdown and "Status (nvarchar)" in markdown
        saved = json.loads((home / WORK_DIR / DISCOVERY_DIR / "profile.json").read_text())
        assert not saved["tables"] and {e["table"]["rows_total"] for e in saved["metadata_only"]} == {37}


def test_lookup_batch_uses_utf8_envelope_row_limit_and_separate_copy_input():
    cells = _source_cells()
    budget = {"batch_max_questions": 10000, "batch_max_bytes": None}

    def question(i, query):
        return cells["new_question"]({"answer": "parquet", "query": query}, f"q{i}", "measures", object="schema.Table")

    qs = [question(i, "é" * 167500) for i in range(19)]
    batch = cells["cut_batch"](qs, budget)
    wire = {"count": len(batch), "value": [cells["pipeline_item"](q) for q in batch]}
    actual = len(json.dumps(wire, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert 2_000_000 < actual <= 4 * 1024**2 and len(batch) < len(qs)
    wire.update(count=len(batch) + 1, value=wire["value"] + [cells["pipeline_item"](qs[len(batch)])])
    assert len(json.dumps(wire, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 4 * 1024**2
    assert len(cells["cut_batch"]([question(i, "x") for i in range(5001)], budget)) == 5000
    assert cells["cut_batch"]([question(0, "x" * 1_005_000)], budget)


def test_generated_measure_and_top_value_parts_split_without_losing_metrics(catalog_root):
    cells = _source_cells()
    req = _body(catalog_root, "group-limit", True)
    source, budget = req["source"]["resolved"], req["budget"]
    o = {"name": "Account", "schema": "crm", "key": "crm.Account", "row_count": 80}
    asks = [({"name": "column_" + str(i), "type_class": "string", "data_type": "nvarchar"}, "distinct") for i in range(80)]
    engine = cells["questions_for"](source, budget, req["options"])
    original = list(engine.measure_parts(o, "whole", asks, 1))
    assert len(original) == 1
    budget["batch_max_bytes"] = 3400
    parts = list(engine.measure_parts(o, "whole", asks, 1))
    assert len(parts) > 1 and len({q["name"] for q in parts}) == len(parts)
    assert [metric for q in parts for metric in q["expected"]] == original[0]["expected"]
    for q in parts:
        assert cells["cut_batch"]([cells["new_question"](q, q["name"], "measures")], budget)
    columns = [c for c, _ in asks]
    tops = list(engine.top_values_parts(o, "whole", columns, 3, 1))
    assert len(tops) > 2 and [name for q in tops for name in q["columns"]] == [c["name"] for c in columns]


def test_source_recovers_truncated_and_rejected_work_without_repeating_completed_questions(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    req = _body(catalog_root, "lookup-recovery", False)
    rid = req["run_id"]
    settings = cells["settings"]()
    cells["run_request"](lake, req, 0)
    executed = []
    truncated = lookup_failed = copy_failed = False
    for i in range(1, 40):
        pending = json.loads(lake.files[cells["run_file"](rid, "next")])
        if not pending and json.loads(lake.files[cells["run_file"](rid, "result")])["stage"] == settings["source_done_stage"]:
            break
        errors = []
        if len(pending) > 1 and not lookup_failed:
            approved = []
            feedback = ["Failed", "0", "The size of Lookup activity result exceeds the limitation 4194304", "Skipped", "", []]
            lookup_failed = True
        else:
            approved = pending
            if len(pending) > 1 and not truncated:
                approved = pending[:1]
                truncated = True
            for item in approved:
                if "_measures_" in item["name"] and not copy_failed:
                    errors.append([item["name"], "Activity payload size exceeds the limit"])
                    copy_failed = True
                    continue
                assert item["name"] not in executed
                executed.append(item["name"])
                lake.answers[cells["answers_folder"](rid) + "/" + item["file"]] = _answer(item)
            feedback = ["Succeeded", str(len(approved)), "", "Succeeded", "", errors]
        cells["run_request"](lake, dict(req, _batch_feedback=feedback), i)
    result = json.loads(lake.files[cells["run_file"](rid, "result")])
    assert lookup_failed and truncated and copy_failed
    assert result["stage"] == settings["source_done_stage"] and result["status"] == "ok"
    assert any("_measures_" in n and n.endswith("_b") for n in executed)
    assert [t["rows_profiled"] for t in result["tables"]] == [3, 4]


def test_indivisible_metadata_question_reports_its_size_and_independent_work_finishes(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    req = _body(catalog_root, "too-wide", False)
    req["source"]["resolved"]["metadata"]["statistics"]["query"] = "X" * 4_300_000
    result = drive_pipeline(cells, lake, req, _answer)
    assert result["stage"] == "done" and result["status"] == "partial"
    assert "meta_statistics" not in lake.asked
    assert "Fabric Lookup output" in result["transport_errors"]["meta_statistics"]
    assert [t["rows_profiled"] for t in result["tables"]] == [3, 4]


def test_one_downstream_size_failure_preserves_siblings_and_names_the_measurement(catalog_root):
    cells, lake = _source_cells(), SourceLake()
    req = _body(catalog_root, "isolated-copy-failure", False)
    req["source"]["resolved"]["metadata"]["statistics"]["query"] = "SELECT 'may be rejected'"
    rid, executed = req["run_id"], []
    cells["run_request"](lake, req, 0)
    for i in range(1, 40):
        batch = json.loads(lake.files[cells["run_file"](rid, "next")])
        errors = []
        for item in batch:
            assert item["name"] not in executed
            executed.append(item["name"])
            if item["name"] == "meta_statistics":
                errors.append([item["name"], "HTTP 413: request payload too large"])
            else:
                lake.answers[cells["answers_folder"](rid) + "/" + item["file"]] = _answer(item)
        cells["run_request"](lake, dict(req, _batch_feedback=["Succeeded", str(len(batch)), "", "Succeeded", "", errors]), i)
        result = json.loads(lake.files[cells["run_file"](rid, "result")])
        if result["stage"] == "done":
            break
    assert result["status"] == "partial" and result["stage"] == "done"
    detail = result["transport_errors"]["meta_statistics"]
    assert "Copy activity" in detail and "413" in detail and "Serialized question" in detail
    assert [t["rows_profiled"] for t in result["tables"]] == [3, 4]


def test_json_copy_answer_accepts_the_fabric_utf8_byte_order_mark():
    cells, lake = _source_cells(), SourceLake()
    q = cells["new_question"]({"answer": "json"}, "probe", "measures")
    lake.files[cells["answers_folder"]("run") + "/probe.json"] = '\ufeff{"value": [1]}'
    assert cells["read_answers"](lake, "run", [q], {"probe.json"}) == {"probe": {"value": [1]}}


def test_measurement_continues_across_advancing_batches_and_stops_on_repeated_checkpoint():
    source = object.__new__(kit_source.Source)
    total = kit_names.route()["runs_at_most"] + 3
    states = iter(
        [{"stage": "measure", "questions": {"answered": i}, "batch_progress": [1, 0, 0]} for i in range(total)]
        + [{"stage": "done", "questions": {"answered": total}}]
    )
    source._ask = lambda _: next(states)
    source._unfinished = lambda name: ValueError(name)
    assert source.measure("test", {})["questions"]["answered"] == total
    source._ask = lambda _: {"stage": "measure", "questions": {"answered": 1}, "batch_progress": [1, 0, 0]}
    with pytest.raises(ValueError, match="stalled"):
        source.measure("stalled", {})
