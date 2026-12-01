import itertools
import json
import re
from pathlib import Path

import pytest
from catalog_test_support import MODEL_PROJECT, TENANT, WORKSPACE
from exchange_test_support import drive, replay, serving

from spotultra import config
from spotultra.cli import app
from spotultra.commands.develop import check, ship
from spotultra.commands.develop.evidence import command as evidence
from spotultra.commands.shared import state
from spotultra.commands.shared.publish import building, deployment, loading
from spotultra.commands.shared.session import opening
from spotultra.errors import ProjectError, ServiceError
from spotultra.exchange import layout

CONNECTION = "00000000-0000-4000-8000-0000000000c1"
OTHER_CONNECTION = "00000000-0000-4000-8000-0000000000c2"
DEPLOYED = "00000000-0000-4000-8000-0000000000d1"
SQL = {"type": "SQL", "path": "s.database.windows.net;d"}
MODEL_DEPLOY = [["deploy_item", "read_data_sources", "read_connections"], ["bind_connections", "refresh_model"]]
UNCHANGED = [["read_refresh_history", "read_data_sources", "read_connections"]]
CHECKS = [["run_queries"]]
EVIDENCE = [["read_model", "read_data_sources", "read_refresh_history", "read_refresh_schedule", "read_connections"]]


def _execute(query):
    if "'Customer'[Broken]" in query:
        raise Exception("The calculated column 'Customer'[Broken] cannot be determined")
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{name: (0 if name == "c0" else 1) for name in re.findall(r'"(\w+)", ', query)}]


@pytest.fixture
def served(project_dir, tenant, monkeypatch):
    tenant.query = _execute
    tenant.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "s.database.windows.net", "database": "d"}, "datasourceId": "x"}]
    tenant.item_connections = [{"id": "x", "connectivityType": "PersonalCloud", "connectionDetails": SQL}]
    tenant.connections = [{"id": CONNECTION, "displayName": "c", "connectivityType": "ShareableCloud", "connectionDetails": SQL}]
    tenant.model = {"name": "Shop"}
    monkeypatch.setattr(config, "get", _xmla_only(config.get))
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 0, source: structural}\n')
    return tenant


def _xmla_only(original):
    return lambda section, key: "powerbi://example" if key == "powerbi_xmla" else original(section, key)


def _ship(tenant, project_dir, log=lambda m: None, **options):
    return replay(tenant, project_dir, lambda project, work: ship.run(project, work, log=log, **options))


def _evidence(tenant, project_dir):
    return replay(tenant, project_dir, lambda project, work: evidence.run(project, work), command="evidence")


def _deploys(tenant):
    return [tool for tool, _ in tenant.calls if tool in ("deploy_item", "refresh_model")]


def _work(project_dir):
    return opening.open_project(project_dir).work


def _rounds(project_dir):
    found = {}
    for step in json.loads((_work(project_dir) / "run" / "run.json").read_text())["steps"]:
        found.setdefault(step["round"], []).append(step["tool"])
    return list(found.values())


def _runs(project_dir):
    return [json.loads(line) for line in (_work(project_dir) / "runlog.jsonl").read_text().splitlines()]


def _readme(project_dir):
    return (opening.open_project(project_dir).evidence / "README.md").read_text()


def _deployed(project_dir):
    state.record(opening.open_project(project_dir), "semantic_model", item_id=DEPLOYED, workspace_id=WORKSPACE, name="Shop")


def _settings(project_dir, more=""):
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\n{more}")


def _reports(tenant):
    return [arguments for tool, arguments in tenant.calls if tool == "deploy_item" and arguments["type"] == "Report"]


def test_first_ship_deploys_everything_and_writes_evidence(project_dir, served):
    result = _ship(served, project_dir)
    assert _deploys(served) == ["deploy_item", "refresh_model"]
    assert _rounds(project_dir) == MODEL_DEPLOY + CHECKS + EVIDENCE
    assert result["checks"]["passed"] == 1 and "report" not in result and "visuals" not in result["verify"]
    folder = opening.open_project(project_dir).evidence
    assert {p.name for p in folder.iterdir()} >= {"README.md", "inspect.json", "binding.json", "verify.json", "ship.json", "state.json"}
    readme = (folder / "README.md").read_text()
    assert "## Data source binding" in readme and "| SQL | s.database.windows.net;d | c | ShareableCloud |" in readme


def test_unchanged_project_skips_deploy_and_refresh(project_dir, served):
    _ship(served, project_dir)
    served.calls.clear()
    result = _ship(served, project_dir)
    assert _deploys(served) == []
    assert result["model"]["skipped"] and _rounds(project_dir) == UNCHANGED + CHECKS + EVIDENCE


def test_changed_model_redeploys(project_dir, served):
    _ship(served, project_dir)
    served.calls.clear()
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: {type: decimal, desc: Net amount.}"))
    result = _ship(served, project_dir)
    assert _deploys(served) == ["deploy_item", "refresh_model"]
    assert "report" not in result and served.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel", "item": served.items["Shop"]})


def test_skip_uses_service_refresh_ids_not_clocks(project_dir, served):
    _ship(served, project_dir)
    served.history[0] = {**served.history[0], "endTime": "2000-01-01T00:00:00Z"}
    served.calls.clear()
    assert _ship(served, project_dir)["model"]["skipped"] and _deploys(served) == []
    served.history.insert(0, {"status": "Completed", "id": 1, "requestId": "older"})
    served.calls.clear()
    _ship(served, project_dir)
    assert "deploy_item" in _deploys(served)


def test_in_progress_refresh_is_awaited_then_skipped(project_dir, served, monkeypatch):
    from spotultra.exchange import runs

    _ship(served, project_dir)
    served.history.insert(0, {"status": "Unknown"})
    served.calls.clear()
    waited = []
    original = served._run

    def run(tool, step, arguments, folder, work, run_id):
        entry = original(tool, step, arguments, folder, work, run_id)
        if tool == "read_refresh_history" and served.history[0]["status"] == "Unknown":
            served.history[0] = {"status": "Completed", "id": 102, "requestId": "scheduled-1"}
        return entry

    served._run = run
    monkeypatch.setattr(runs.time, "sleep", waited.append)
    result = _ship(served, project_dir)
    assert waited == [10] and _deploys(served) == [] and result["model"]["skipped"]
    assert _rounds(project_dir) == [*UNCHANGED, ["read_refresh_history"], *CHECKS, *EVIDENCE]


def test_failed_last_refresh_or_missing_item_redeploys(project_dir, served, capsys):
    _ship(served, project_dir)
    served.history.insert(0, {"status": "Failed", "endTime": "2999-01-01T00:00:00Z"})
    served.calls.clear()
    _ship(served, project_dir)
    assert "deploy_item" in _deploys(served)
    served.failures["read_refresh_history"] = {"code": "item_not_found", "message": "gone"}
    code, _, err = drive(["ship", "-p", str(project_dir)], served, capsys)
    assert code == 2 and "no longer in the tenant" in err
    served.failures.clear()
    result = _ship(served, project_dir)
    assert result["model"]["created"] is True


def test_deploy_without_refresh_is_refreshed_by_ship(project_dir, served):
    replay(served, project_dir, lambda project, work: deployment.deploy_model(project, work, refresh=False), command="model")
    served.calls.clear()
    _ship(served, project_dir, until="model")
    assert _deploys(served) == ["deploy_item", "refresh_model"]


def test_refresh_flag_refreshes_unchanged_model_without_deploying(project_dir, served):
    _ship(served, project_dir)
    served.calls.clear()
    _ship(served, project_dir, refresh=True)
    assert _deploys(served) == ["refresh_model"]


def test_checks_failure_stops_before_report(project_dir, served):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 7, source: structural}\n')
    result = _ship(served, project_dir)
    assert _reports(served) == []
    assert "stopped" in result and result["checks"]["failed"][0]["name"] == "rows"


def test_column_errors_lead_the_stop_message(project_dir, served):
    path = project_dir / "model.yaml"
    added = "      SegmentSort: int64 hidden\n      Broken: {type: int64, expr: 'Order[Amount]'}\n"
    path.write_text(path.read_text().replace("      SegmentSort: int64 hidden\n", added))
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 7, source: structural}\n')
    result = _ship(served, project_dir)
    error = "The calculated column 'Customer'[Broken] cannot be determined"
    assert result["checks"]["column_errors"] == {"Customer[Broken]": error} and _reports(served) == []
    assert result["stopped"] == f"ship stopped:\ncalculated column Customer[Broken]: {error}\nchecks or measures failed; fix them and run ship again"
    assert result["verify"]["column_errors"] == {"Customer[Broken]": error}
    assert json.loads((opening.open_project(project_dir).evidence / "verify.json").read_text())["column_errors"] == {"Customer[Broken]": error}


def test_until_model_and_from_order(project_dir, served):
    result = _ship(served, project_dir, until="model")
    assert "report" not in result and "checks" in result and _reports(served) == []
    with pytest.raises(ProjectError):
        _ship(served, project_dir, start="verify", until="model")


def test_offline_check_failure_stops_before_service(project_dir, served):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order[Missing])", source: structural}\n')
    with pytest.raises(Exception, match="unknown column"):
        _ship(served, project_dir)
    assert served.calls == []


def test_cli_appends_run_log_and_evidence_tables_it(project_dir, served, capsys):
    app.main(["check", "-p", str(project_dir)])
    with pytest.raises(SystemExit):
        app.main(["check", "-p", str(project_dir / "missing")])
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order[Nope])", source: structural}\n')
    with pytest.raises(SystemExit):
        app.main(["check", "-p", str(project_dir)])
    runs = _runs(project_dir)
    assert [r["outcome"][:5] for r in runs] == ["ok", "error"] and runs[0]["argv"] == ["check", "-p", str(project_dir)]
    _deployed(project_dir)
    _evidence(served, project_dir)
    readme = _readme(project_dir)
    assert "## Elapsed time" in readme and "| check -p" in readme and "Token usage is not visible" in readme


def test_evidence_inspect_is_concise(project_dir, served):
    _deployed(project_dir)
    served.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "s"}, "datasourceId": "x"}]
    served.model = {"id": DEPLOYED, "name": "Shop", "createReportEmbedURL": "https://embed.example", "@odata.context": "ctx"}
    served.history = [{"status": "Completed", "requestId": "r", "refreshAttempts": [{"attemptId": 1}], "startTime": "s", "endTime": "e"}]
    _evidence(served, project_dir)
    assert _rounds(project_dir) == EVIDENCE
    assert all(arguments == {"workspace": WORKSPACE, "item": DEPLOYED} for tool, arguments in served.calls if tool != "read_connections")
    concise = json.loads((opening.open_project(project_dir).evidence / "inspect.json").read_text())
    assert concise["model"] == {"name": "Shop"} and concise["model_id"] == DEPLOYED and concise["workspace_id"] == WORKSPACE
    assert concise["refresh_history"] == [{"status": "Completed", "startTime": "s", "endTime": "e"}]
    assert concise["datasources"] == [{"type": "Sql", "server": "s"}]
    assert "createReportEmbedURL" not in json.dumps(concise) and "refreshAttempts" not in json.dumps(concise)


def test_ship_evidence_includes_its_own_run(project_dir, served, capsys):
    code, _, _ = drive(["ship", "-p", str(project_dir)], served, capsys)
    readme = _readme(project_dir)
    assert code == 0 and "| ship -p" in readme and "running (this run)" in readme
    runs = [(r["command"], r["outcome"]) for r in _runs(project_dir)]
    assert runs[-1] == ("ship", "ok") and {outcome for _, outcome in runs[:-1]} <= {"needs_user", "needs_mcp"}
    assert {command for command, _ in runs} == {"ship"}


def test_inspect_keeps_each_full_refresh_error(project_dir, served):
    _deployed(project_dir)
    served.data_sources = []
    description = "Expression.Error: column missing. " * 20 + "Missing column: Revenue."
    error = json.dumps({"errorCode": "ProcessingError", "errorDescription": description})
    served.history = [
        {"status": "Failed", "serviceExceptionJson": error},
        {"status": "Completed"},
        {"status": "Failed", "serviceExceptionJson": json.dumps({"errorCode": "Timeout", "errorDescription": "Gateway timed out."})},
    ]
    served.schedule = {"enabled": True, "days": ["Monday", "Friday"], "times": ["06:30"]}
    _evidence(served, project_dir)
    concise = json.loads((opening.open_project(project_dir).evidence / "inspect.json").read_text())
    assert concise["refresh_history"] == [
        {"status": "Failed", "error": f"ProcessingError: {description}"},
        {"status": "Completed"},
        {"status": "Failed", "error": "Timeout: Gateway timed out."},
    ]
    assert concise["refresh_schedule"]["days"] == "Monday, Friday"


def test_changed_connection_rebinds_and_refreshes_without_redeploy(project_dir, served):
    _ship(served, project_dir)
    served.calls.clear()
    served.connections = [{"id": OTHER_CONNECTION, "displayName": "c2", "connectivityType": "ShareableCloud", "connectionDetails": SQL}]
    result = _ship(served, project_dir)
    bound = [tool for tool, _ in served.calls if tool == "bind_connections"]
    assert _deploys(served) == ["refresh_model"] and len(bound) == 1 and result["model"]["rebound"]
    assert result["model"]["connections"] == [{**SQL, "connection": "c2", "connection_id": OTHER_CONNECTION}]
    served.calls.clear()
    _ship(served, project_dir)
    assert _deploys(served) == []


def test_changed_connection_setting_rebinds(project_dir, served):
    _ship(served, project_dir)
    served.calls.clear()
    _settings(project_dir, f"connection: {CONNECTION}\n")
    result = _ship(served, project_dir)
    assert _deploys(served) == ["refresh_model"] and result["model"]["rebound"]


def test_cli_json_ship_stdout_is_json(project_dir, served, capsys):
    code, printed, err = drive(["ship", "-p", str(project_dir)], served, capsys)
    assert code == 0 and printed["model"]["id"] == served.items["Shop"] and "model: deployed" in err


def test_stage_seconds_are_unrounded_and_sum_with_outside_row(project_dir, served):
    result = _ship(served, project_dir)
    stages = result["stages"]
    assert {"check", "build", "model", "checks", "verify save", "evidence"} <= set(stages) and "report" not in stages
    assert all(isinstance(v, float) for v in stages.values())
    data = json.loads((opening.open_project(project_dir).evidence / "ship.json").read_text())
    assert set(data["stages"]) >= {"model", "verify save"}


def test_cli_ship_readme_has_stage_table(project_dir, served, capsys):
    drive(["ship", "-p", str(project_dir)], served, capsys)
    readme = _readme(project_dir)
    assert "## Ship stages" in readme and "| outside stages |" in readme and "| verify save |" in readme
    run = _runs(project_dir)[-1]
    assert run["stages"]["model"] >= 0 and "." in run["start"]
    drive(["evidence", "-p", str(project_dir)], served, capsys)
    readme = _readme(project_dir)
    rows = {
        line.split(" | ")[0]: float(line.split(" | ")[1].rstrip(" |"))
        for line in readme.split("## Ship stages")[1].splitlines()
        if line.startswith("| ") and "---" not in line and "stage |" not in line
    }
    total = rows.pop("| total")
    assert abs(sum(rows.values()) - total) < 0.3, rows


def test_stopped_ship_logs_stopped_and_exits_1(project_dir, served, capsys):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 5, source: structural}\n')
    code, _, _ = drive(["ship", "-p", str(project_dir)], served, capsys)
    run = _runs(project_dir)[-1]
    assert code == 1 and run["outcome"].startswith("stopped: checks or measures failed")


def test_stage_exception_writes_ids_and_evidence_then_raises(project_dir, served, monkeypatch, capsys):
    message = "Checks rejected. " * 24 + "Missing column: Revenue."

    def broken(*a, **k):
        raise ServiceError(message)

    monkeypatch.setattr(ship.verify, "run", broken)
    code, _, _ = drive(["ship", "-p", str(project_dir)], served, capsys)
    run = _runs(project_dir)[-1]
    assert code == 2 and run["ids"].get("model.id") == served.items["Shop"] and run["outcome"] == f"error: {message}"
    shipped = json.loads((opening.open_project(project_dir).evidence / "ship.json").read_text())
    assert shipped["failed"] == f"checks: {message}" and "model" in shipped


def test_failed_cli_run_logs_nested_ids(project_dir, monkeypatch):
    def failed_check(*args):
        error = ServiceError("refresh failed")
        error.partial = {
            "model": {"id": DEPLOYED},
            "refresh": {"attempts": [{"details": {"operation_id": "first", "status": "failed"}}, {"details": {"operation_id": "second", "count_id": 2}}]},
            "refresh.attempts[0]": {"details": {"operation_id": "literal key"}},
            "provider": {"response": {"activity": {"details": {"request_id": "deep"}}}},
        }
        raise error

    monkeypatch.setattr(check, "run", failed_check)
    with pytest.raises(SystemExit) as stopped:
        app.main(["check", "-p", str(project_dir)])
    assert stopped.value.code == 2
    assert _runs(project_dir)[-1]["ids"] == {
        "model.id": DEPLOYED,
        "refresh.attempts[0].details.operation_id": "first",
        "refresh.attempts[1].details.operation_id": "second",
        '["refresh.attempts[0]"].details.operation_id': "literal key",
        "provider.response.activity.details.request_id": "deep",
    }


def test_evidence_project_error_keeps_the_ship_result(project_dir, served, monkeypatch):
    def broken(*a, **k):
        raise ProjectError("bad evidence folder")

    monkeypatch.setattr(ship.evidence, "run", broken)
    result = _ship(served, project_dir)
    assert result["evidence"] == "not written: bad evidence folder" and result["verify"]


def test_bad_runlog_lines_are_skipped(project_dir, served):
    log = _work(project_dir) / "runlog.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    good = {"command": "check", "argv": ["check"], "start": "2026-10-28T10:00:00Z", "end": "2026-10-28T10:00:02Z", "seconds": 2.0, "outcome": "ok", "ids": {}}
    bad = [
        "not json",
        json.dumps([1]),
        json.dumps({**good, "command": 1}),
        json.dumps({**good, "argv": "check"}),
        json.dumps({**good, "start": "2026-10-28T10:00:00"}),
        json.dumps({**good, "seconds": True}),
        json.dumps({**good, "seconds": -1}),
        json.dumps({**good, "stages": {"model": "x"}}),
        json.dumps({**good, "outcome": None}),
    ]
    log.write_text("\n".join([json.dumps(good), *bad, json.dumps({**good, "seconds": float("inf")}).replace("Infinity", "1e999")]) + "\n")
    result = _ship(served, project_dir)
    assert result["verify"] and _readme(project_dir).count("| check |") == 1


def test_evidence_cells_are_sanitised_and_wall_time_uses_extremes(project_dir, served):
    log = _work(project_dir) / "runlog.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    runs = [
        {
            "command": "query",
            "argv": ["query", "a|b\nc" + "x" * 100],
            "start": "2026-10-28T10:05:00Z",
            "end": "2026-10-28T10:05:01Z",
            "seconds": 1.0,
            "outcome": "error: x\ny|z",
        },
        {"command": "check", "argv": ["check"], "start": "2026-10-28T10:00:00Z", "end": "2026-10-28T10:00:02Z", "seconds": 2.0, "outcome": "ok"},
    ]
    log.write_text("".join(json.dumps({**r, "ids": {}}) + "\n" for r in runs))
    _deployed(project_dir)
    _evidence(served, project_dir)
    readme = _readme(project_dir)
    row = next(line for line in readme.splitlines() if line.startswith("| query"))
    assert row.split(" | ")[0] == "| query a\\|b c" + "x" * 100
    assert "error: x y\\|z" in row
    assert "Wall time from the first to the last command: 301 s" in readme


def test_corrupt_state_names_the_file(project_dir, served):
    path = _work(project_dir) / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    with pytest.raises(ProjectError, match=r"state\.json is not valid JSON"):
        state.read(opening.open_project(project_dir))


def test_ship_builds_the_model_once(project_dir, served, monkeypatch):
    calls, runs = [], []
    original = loading.load_model
    for module in (loading, building, deployment):
        monkeypatch.setattr(module, "load_model", lambda p: calls.append(1) or original(p))
    replay(served, project_dir, lambda project, work: runs.append(1) or ship.run(project, work, log=lambda m: None))
    assert len(calls) == len(runs)


def test_evidence_lists_the_kept_ship_json(project_dir, served):
    _ship(served, project_dir)
    result = _evidence(served, project_dir)
    assert "ship.json (kept from the last ship)" in result["files"]


def test_cli_text_rounds_stage_seconds(project_dir, served, capsys):
    drive(["ship", "-p", str(project_dir)], served, capsys)
    with serving(served):
        app.main(["ship", "-p", str(project_dir)])
    out = capsys.readouterr().out
    stage_lines = out.split("stages:\n")[1].split("\n")
    shown = list(itertools.takewhile(lambda line: line.startswith("  "), stage_lines))
    assert shown and all(len(line.split(": ")[1].split(".")[1]) == 1 for line in shown), shown


def test_readme_explains_evidence_time_during_ship(project_dir, served, capsys):
    drive(["ship", "-p", str(project_dir)], served, capsys)
    readme = _readme(project_dir)
    assert "counted under outside stages here" in readme
    shipped = json.loads((opening.open_project(project_dir).evidence / "ship.json").read_text())
    assert shipped["stages"]["evidence"] >= 0
    drive(["evidence", "-p", str(project_dir)], served, capsys)
    readme = _readme(project_dir)
    assert "| evidence |" in readme and "counted under outside stages here" not in readme


@pytest.mark.parametrize("expected", [0, 7])
def test_ship_check_summary_is_not_duplicated(project_dir, served, expected):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: ' + str(expected) + ", source: structural}\n")
    result = _ship(served, project_dir)
    assert "checks" not in result["verify"] and result["verify"]["checks_ref"] == "#/checks"
    summary = result["checks"]
    with pytest.raises(ProjectError, match="a semantic model project has no report stage"):
        _ship(served, project_dir, start="report")
    assert summary["passed"] == int(expected == 0)
    assert len(summary["failed"]) == int(expected != 0)
    folder = opening.open_project(project_dir).evidence
    assert json.loads((folder / "ship.json").read_text())["verify"] == result["verify"]
    details = json.loads((folder / "verify.json").read_text())["checks"]
    assert len(details) == 1 and details[0]["name"] == "rows"
    assert details[0]["got"] == 0 and details[0]["expect"] == expected


def test_prototype_model_ship_ends_with_the_report_project_handover(project_dir, served):
    (project_dir / "checks.yaml").unlink()
    lines = []
    result = _ship(served, project_dir, log=lines.append)
    model = served.items["Shop"]
    assert result["workflow"] == "prototype" and result["next"] == lines[-1]
    assert lines[-1].startswith(f"model ready: Shop in workspace {WORKSPACE} (model {model}); 0 checks passed, 0 errors.")
    assert f"spotultra init --requirement <id> --model {model} --workspace {WORKSPACE}" in lines[-1] and "Never put report.yaml here" in lines[-1]
    assert result["checks"]["passed"] == 0 and result["check"].get("checks") is None
    assert "- Workflow: prototype" in _readme(project_dir)
    assert not any(line.startswith("prototype ready") for line in lines)


def test_production_ship_reports_checks_and_check_warns_without_them(project_dir, served):
    _settings(project_dir, "workflow: production\n")
    lines = []
    result = _ship(served, project_dir, log=lines.append)
    assert result["workflow"] == "production"
    assert lines[-1].startswith(f"model ready: Shop in workspace {WORKSPACE} (model {served.items['Shop']}); 1 checks passed, 0 errors.")
    assert "- Workflow: production" in _readme(project_dir)
    (project_dir / "checks.yaml").unlink()
    assert any("workflow production without checks.yaml" in w for w in check.run(opening.open_project(project_dir), None)["warnings"])
    _settings(project_dir)
    assert check.run(opening.open_project(project_dir), None)["warnings"] == []


def test_catalog_model_project_ship_hands_over_to_the_report_project(project_dir, served):
    (project_dir / "checks.yaml").unlink()
    _settings(project_dir, "requirement: r-1\n")
    lines = []
    result = _ship(served, project_dir, until="model", log=lines.append)
    model = served.items["Shop"]
    assert result["workflow"] == "prototype" and result["next"] == lines[-1] and "report" not in result
    assert lines[-1].startswith(f"model ready: Shop in workspace {WORKSPACE} (model {model}); 0 checks passed, 0 errors.")
    assert f"spotultra init --requirement r-1 --model {model} --workspace {WORKSPACE}" in lines[-1] and "Never put report.yaml here" in lines[-1]
    assert not any(line.startswith("## report.yaml") for line in lines)
    lines.clear()
    result = _ship(served, project_dir, log=lines.append)
    assert result["next"].startswith("model ready: Shop") and "report" not in result and _reports(served) == []
    (project_dir / "report.yaml").write_text("name: Shop\npages: []\n")
    with pytest.raises(ProjectError, match=r"report\.yaml does not belong in a semantic model project"):
        opening.open_project(project_dir)


DATA_SOURCE = "00000000-0000-4000-8000-0000000000e1"
SOURCES = [
    {"type": "Snowflake", "path": "acme.snowflakecomputing.com;WH"},
    {"type": "Web", "path": "https://api.example/v1"},
    {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/"},
    {"type": "Extension", "path": '{"kind":"Vendor","path":"a/b"}'},
]
GUIDS = [f"00000000-0000-4000-8000-00000000010{n}" for n in range(len(SOURCES))]


def _sources(served, details, connectivity="ShareableCloud"):
    served.item_connections = [{"id": f"ds{n}", "connectionDetails": d} for n, d in enumerate(details)]
    served.connections = [
        {"id": GUIDS[n], "displayName": f"named{n}", "connectivityType": connectivity, "connectionDetails": {"type": d["type"], "path": "elsewhere"}}
        for n, d in enumerate(details)
    ]


def _entries(details):
    return "connections:\n" + "".join(f"  - {{type: {d['type']}, path: '{d['path']}', connection: {GUIDS[n]}}}\n" for n, d in enumerate(details))


def test_each_data_source_binds_the_connection_its_entry_names(project_dir, served):
    _sources(served, SOURCES)
    _settings(project_dir, _entries(SOURCES))
    result = _ship(served, project_dir)
    assert result["model"]["connections"] == [{**d, "connection": f"named{n}", "connection_id": GUIDS[n]} for n, d in enumerate(SOURCES)]
    assert served.bindings == [
        {"connection_id": GUIDS[n], "connectivity_type": "ShareableCloud", "type": d["type"], "path": d["path"]} for n, d in enumerate(SOURCES)
    ]


@pytest.mark.parametrize("details", SOURCES)
def test_the_single_connection_binds_a_model_with_one_data_source(project_dir, served, details):
    _sources(served, [details], "PersonalCloud")
    _settings(project_dir, f"connection: {GUIDS[0]}\n")
    result = _ship(served, project_dir)
    assert result["model"]["connections"] == [{**details, "connection": "named0", "connection_id": GUIDS[0]}]
    assert served.bindings == [{"connection_id": GUIDS[0], "connectivity_type": "PersonalCloud", **details}]


@pytest.mark.parametrize("details", SOURCES)
def test_the_connection_the_catalog_records_binds_a_model_with_one_data_source(project_dir, served, catalog_root, details):
    _sources(served, [details])
    _settings(project_dir, f"data_sources: [{DATA_SOURCE}]\n")
    (catalog_root / "data-sources" / "mapping.json").write_text(json.dumps({DATA_SOURCE: {"connections": {TENANT: [GUIDS[0]]}}}))
    result = _ship(served, project_dir)
    assert result["model"]["connections"] == [{**details, "connection": "named0", "connection_id": GUIDS[0]}]


def test_the_single_connection_is_not_applied_to_a_model_with_several_data_sources(project_dir, served):
    _sources(served, SOURCES[:2])
    _settings(project_dir, f"connection: {GUIDS[0]}\n")
    with pytest.raises(ServiceError, match="add an entry to `connections`") as stopped:
        _ship(served, project_dir)
    assert all(f"`type: {d['type']}` `path: {d['path']}`" in str(stopped.value) for d in SOURCES[:2]) and "bind_connections" not in dict(served.calls)


def test_an_entry_for_one_data_source_leaves_the_other_to_name(project_dir, served):
    _sources(served, SOURCES[:2])
    _settings(project_dir, _entries(SOURCES[:1]) + f"connection: {GUIDS[1]}\n")
    with pytest.raises(ServiceError) as stopped:
        _ship(served, project_dir)
    assert f"`path: {SOURCES[1]['path']}`" in str(stopped.value) and f"`path: {SOURCES[0]['path']}`" not in str(stopped.value)


@pytest.mark.parametrize("details", SOURCES)
def test_a_data_source_no_connection_is_named_for_asks_for_the_guid(project_dir, served, details):
    _sources(served, [details])
    with pytest.raises(ServiceError, match="add the data source to `connections`") as stopped:
        _ship(served, project_dir)
    assert details["type"] in str(stopped.value) and "connection add" in str(stopped.value) and "`connections`" in str(stopped.value)


def test_an_entry_that_is_not_a_listed_guid_is_refused(project_dir, served):
    _settings(project_dir, "connections:\n  - {type: SQL, path: x}\n")
    with pytest.raises(ProjectError, match="`connections` lists the model's data sources"):
        _ship(served, project_dir)
    _settings(project_dir, "connections:\n  - {type: SQL, path: x, connection: lake}\n")
    with pytest.raises(ProjectError, match="must hold a GUID"):
        _ship(served, project_dir)


PUBLISHED = {"type": "AnalysisServices", "path": "powerbi://api.powerbi.com/v1.0/myorg/Sales%20Workspace;Sales Model"}
SIGNED_ON = {"id": "p", "connectivityType": "PersonalCloud", "connectionDetails": PUBLISHED}


def test_a_composite_model_on_a_published_semantic_model_binds_its_other_sources_and_keeps_the_single_sign_on(project_dir, served):
    served.item_connections = [*served.item_connections, SIGNED_ON]
    result = _ship(served, project_dir)
    assert served.bindings == [{"connection_id": CONNECTION, "connectivity_type": "ShareableCloud", **SQL}]
    reason = layout.texts()["refusals"]["bind_single_sign_on"]
    assert result["model"]["connections"][-1] == {**PUBLISHED, "connection": reason, "connection_id": None}


def test_a_model_whose_only_source_is_signed_on_sends_no_bind(project_dir, served):
    served.item_connections = [SIGNED_ON]
    result = _ship(served, project_dir)
    assert "bind_connections" not in [tool for tool, _ in served.calls] and result["model"]["refresh"]["status"] == "Completed"


def test_evidence_last_refresh_is_the_newest_refresh_of_a_documented_type_not_the_direct_lake_framing(project_dir, served):
    _deployed(project_dir)
    framing = {"status": "Completed", "refreshType": "DirectLakeFraming", "startTime": "2026-01-01T10:00:05Z", "endTime": "2026-01-01T10:00:06Z"}
    refreshed = {"status": "Completed", "refreshType": "ViaApi", "startTime": "2026-01-01T10:00:00Z", "endTime": "2026-01-01T10:00:04Z"}
    served.history = [framing, refreshed]
    _evidence(served, project_dir)
    line = next(line for line in _readme(project_dir).splitlines() if line.startswith("- Last refresh"))
    assert refreshed["startTime"] in line and framing["startTime"] not in line


def test_evidence_last_refresh_falls_back_to_the_newest_entry(project_dir, served):
    _deployed(project_dir)
    served.history = [{"status": "Failed", "startTime": "2026-01-01T10:00:00Z", "endTime": "2026-01-01T10:00:01Z"}]
    _evidence(served, project_dir)
    assert any(line.startswith("- Last refresh: Failed") for line in _readme(project_dir).splitlines())


def _ship_texts() -> dict:
    return config.data("messages", "develop.yaml")["ship"]


def test_a_refresh_refused_for_a_dynamic_data_source_names_the_cause(project_dir, served):
    served.refresh_status = "Failed"
    served.refresh_error = json.dumps({"errorCode": "DynamicDataSourcesIsNotSupportedForRefresh"})
    result = _ship(served, project_dir)
    assert result["stopped"] == _ship_texts()["refresh_errors"]["DynamicDataSourcesIsNotSupportedForRefresh"]


@pytest.mark.parametrize("error", [None, "boom", json.dumps({"errorCode": "ProcessingError"})])
def test_any_other_failed_refresh_keeps_the_plain_stop(project_dir, served, error):
    served.refresh_status, served.refresh_error = "Failed", error
    assert _ship(served, project_dir)["stopped"] == _ship_texts()["refresh_incomplete"]


def test_ship_names_the_evidence_and_the_service_answers_it_filed(project_dir, served):
    result = _ship(served, project_dir)
    assert all(Path(f).is_file() for f in result["evidence_files"]) and any(f.endswith("ship.json") for f in result["evidence_files"])
    assert len(result["answer_files"]) == 1
    folder, places = next(iter(result["answer_files"].items()))
    assert {"model/properties.json", "deploy/status.json", "data-sources/list.json", "refresh/history.json", "refresh/schedule.json"} <= set(places)
    assert all(Path(folder, place).exists() for place in places) and Path(folder).parent.name != "run"
    assert json.loads(Path(folder, "refresh/history.json").read_text())["answer"] == served.history


@pytest.mark.parametrize("previous_ship", [False, True])
def test_ship_cli_normalizes_model_replacement_and_does_not_skip_explicit_target(project_dir, served, capsys, previous_ship):
    if previous_ship:
        _ship(served, project_dir)
    served.calls.clear()
    argv = ["ship", "-p", str(project_dir), "--until", "model", "--replace", f"semantic_model={DEPLOYED}"]
    code, _, err = drive(argv, served, capsys)
    assert code == 2 and "did not author" in err and not _deploys(served)
    code, printed, err = drive([*argv, "--approved-by-user", "--authorized-by-user"], served, capsys)
    assert code == 0, err
    assert printed["model"]["id"] == DEPLOYED
    assert [arguments["item"] for tool, arguments in served.calls if tool == "deploy_item"] == [DEPLOYED]
    assert state.item(opening.open_project(project_dir), "semantic_model")["item_id"] == DEPLOYED
