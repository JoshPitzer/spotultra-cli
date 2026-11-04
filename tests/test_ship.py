import json
import re
from datetime import datetime, timezone

import pytest

from spotultra import cli
from spotultra.commands import evidence, manage, publish, ship, target, verify
from spotultra.core.project import load
from spotultra.errors import ProjectError, ServiceError


class Service:
    def __init__(self):
        self.items, self.calls, self.last_refresh, self.refresh_status = {}, [], None, "Completed"

    def workspace_id(self, workspace):
        return "ws"

    def workspace_name(self, workspace):
        return "Test"

    def find(self, workspace, item_type, name):
        return self.items.get(item_type)

    def deploy(self, workspace, item_type, name, parts, existing):
        self.calls.append(("deploy", item_type))
        self.items[item_type] = existing or f"{item_type}-id"
        return {"type": item_type, "name": name, "id": self.items[item_type], "created": existing is None}

    def refresh(self, workspace, model):
        self.calls.append(("refresh",))
        self.refresh_count = getattr(self, "refresh_count", 0) + 1
        end = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self.last_refresh = {"status": self.refresh_status, "endTime": end, "id": 100 + self.refresh_count, "requestId": f"req-{self.refresh_count}"}
        return {"status": self.refresh_status, "seconds": 1, "id": self.last_refresh["id"], "requestId": self.last_refresh["requestId"]}

    def latest_refresh(self, workspace, model):
        return self.last_refresh

    def wait_refresh(self, workspace, model):
        self.calls.append(("wait",))
        self.refresh_count = getattr(self, "refresh_count", 0) + 1
        self.last_refresh = {"status": "Completed", "id": 100 + self.refresh_count, "requestId": f"scheduled-{self.refresh_count}"}
        return self.last_refresh

    def report(self, workspace, report_id):
        return {"datasetId": self.items.get("SemanticModel")}

    def report_url(self, workspace, report_id):
        return "url"

    def execute_dax(self, workspace, model, query):
        if "'Customer'[Broken]" in query:
            raise ServiceError("The calculated column 'Customer'[Broken] cannot be determined")
        if "SUMMARIZECOLUMNS" in query:
            return [{"x": 1}]
        return [{name: (0 if name == "c0" else 1) for name in re.findall(r'"(\w+)", ', query)}]


@pytest.fixture
def service(project_dir, monkeypatch):
    fake = Service()
    for module in (ship, publish, target):
        monkeypatch.setattr(module, "fabric", fake)
        monkeypatch.setattr(module, "powerbi", fake)
    monkeypatch.setattr(verify, "powerbi", fake)
    monkeypatch.setattr(publish.connect, "bind", lambda *a: [])
    monkeypatch.setattr(publish.connect, "plan", lambda *a: [])
    monkeypatch.setattr(publish.config, "get", lambda section, key: "powerbi://example")
    monkeypatch.setattr(evidence.manage, "inspect", lambda p: {"workspace_id": "ws", "model_id": fake.items.get("SemanticModel"), "model": {"name": "Shop"}})
    monkeypatch.setattr(evidence.operate, "connections", lambda p: [{"type": "Sql", "path": "s;d", "connection_name": "c", "connectivity": "ShareableCloud"}])
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 0, source: structural}\n')
    return fake


def _deploys(service):
    return [c for c in service.calls if c[0] in ("deploy", "refresh")]


def test_first_ship_deploys_everything_and_writes_evidence(project_dir, service):
    result = ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == [("deploy", "SemanticModel"), ("refresh",), ("deploy", "Report")]
    assert result["checks"]["passed"] == 1 and result["verify"]["visuals"]["errors"] == []
    folder = project_dir / ".spotultra" / "evidence"
    assert {p.name for p in folder.iterdir()} >= {"README.md", "inspect.json", "binding.json", "verify.json", "ship.json", "state.json"}
    assert "## Data source binding" in (folder / "README.md").read_text()


def test_model_ship_prints_the_report_guide_until_report_yaml_exists(project_dir, service):
    spec = (project_dir / "report.yaml").read_text()
    (project_dir / "report.yaml").unlink()
    lines = []
    ship.run(load(project_dir), until="model", log=lines.append)
    assert lines[-1].startswith("## report.yaml") and "## Visual types" in lines[-1]
    (project_dir / "report.yaml").write_text(spec)
    lines.clear()
    ship.run(load(project_dir), until="model", log=lines.append)
    assert not any(line.startswith("## report.yaml") for line in lines)


def test_unchanged_project_skips_deploy_and_refresh(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.calls.clear()
    result = ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == []
    assert result["model"]["skipped"] and result["report"]["skipped"]


def test_changed_model_redeploys(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.calls.clear()
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: {type: decimal, desc: Net amount.}"))
    result = ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == [("deploy", "SemanticModel"), ("refresh",)]
    assert result["report"]["skipped"]


def test_skip_uses_service_refresh_ids_not_clocks(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.last_refresh = {**service.last_refresh, "endTime": "2000-01-01T00:00:00Z"}
    service.calls.clear()
    assert ship.run(load(project_dir), log=lambda m: None)["model"]["skipped"] and _deploys(service) == []
    service.last_refresh = {"status": "Completed", "id": 1, "requestId": "older"}
    service.calls.clear()
    ship.run(load(project_dir), log=lambda m: None)
    assert ("deploy", "SemanticModel") in service.calls


def test_in_progress_refresh_is_awaited_then_skipped(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.last_refresh = {"status": "Unknown"}
    service.calls.clear()
    result = ship.run(load(project_dir), log=lambda m: None)
    assert ("wait",) in service.calls and _deploys(service) == [] and result["model"]["skipped"]


def test_failed_last_refresh_or_missing_item_redeploys(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.last_refresh = {"status": "Failed", "endTime": "2999-01-01T00:00:00Z"}
    service.calls.clear()
    ship.run(load(project_dir), log=lambda m: None)
    assert ("deploy", "SemanticModel") in service.calls
    service.items.pop("SemanticModel")
    service.calls.clear()
    result = ship.run(load(project_dir), log=lambda m: None)
    assert result["model"]["created"] is True


def test_deploy_without_refresh_is_refreshed_by_ship(project_dir, service):
    publish.deploy_model(load(project_dir), refresh=False)
    service.calls.clear()
    ship.run(load(project_dir), until="model", log=lambda m: None)
    assert _deploys(service) == [("deploy", "SemanticModel"), ("refresh",)]


def test_refresh_flag_refreshes_unchanged_model_without_deploying(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    service.calls.clear()
    ship.run(load(project_dir), refresh=True, log=lambda m: None)
    assert _deploys(service) == [("refresh",)]


def test_checks_failure_stops_before_report(project_dir, service):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 7, source: structural}\n')
    result = ship.run(load(project_dir), log=lambda m: None)
    assert ("deploy", "Report") not in service.calls
    assert "stopped" in result and result["checks"]["failed"][0]["name"] == "rows"


def test_column_errors_lead_the_stop_message(project_dir, service):
    path = project_dir / "model.yaml"
    added = "      SegmentSort: int64 hidden\n      Broken: {type: int64, expr: 'Order[Amount]'}\n"
    path.write_text(path.read_text().replace("      SegmentSort: int64 hidden\n", added))
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 7, source: structural}\n')
    result = ship.run(load(project_dir), log=lambda m: None)
    error = "The calculated column 'Customer'[Broken] cannot be determined"
    assert result["checks"]["column_errors"] == {"Customer[Broken]": error} and ("deploy", "Report") not in service.calls
    assert result["stopped"] == f"calculated column Customer[Broken]: {error}; checks or measures failed; fix them and run ship again"
    assert result["verify"]["column_errors"] == {"Customer[Broken]": error}
    assert json.loads((project_dir / ".spotultra" / "evidence" / "verify.json").read_text())["column_errors"] == {"Customer[Broken]": error}


def test_until_model_and_from_order(project_dir, service):
    result = ship.run(load(project_dir), until="model", log=lambda m: None)
    assert "report" not in result and "checks" in result and ("deploy", "Report") not in service.calls
    with pytest.raises(ProjectError):
        ship.run(load(project_dir), start="verify", until="model", log=lambda m: None)


def test_offline_check_failure_stops_before_service(project_dir, service):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order[Missing])", source: structural}\n')
    with pytest.raises(Exception, match="unknown column"):
        ship.run(load(project_dir), log=lambda m: None)
    assert service.calls == []


def test_cli_appends_run_log_and_evidence_tables_it(project_dir, service, capsys):
    cli.main(["check", "-p", str(project_dir)])
    with pytest.raises(SystemExit):
        cli.main(["check", "-p", str(project_dir / "missing")])
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order[Nope])", source: structural}\n')
    with pytest.raises(SystemExit):
        cli.main(["check", "-p", str(project_dir)])
    runs = [json.loads(line) for line in (project_dir / ".spotultra" / "runlog.jsonl").read_text().splitlines()]
    assert [r["outcome"][:5] for r in runs] == ["ok", "error"] and runs[0]["argv"] == ["check", "-p", str(project_dir)]
    evidence.run(load(project_dir))
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert "## Elapsed time" in readme and "| check -p" in readme and "Token usage is not visible" in readme


class Response:
    def __init__(self, body):
        self.body = body

    def ok(self, action):
        return self.body


def test_inspect_is_concise_by_default(project_dir, monkeypatch):
    monkeypatch.setattr(manage, "_target", lambda p, m: ("ws", "model"))
    monkeypatch.setattr(manage.fabric, "find", lambda *a: None)
    monkeypatch.setattr(manage.powerbi, "datasources", lambda *a: [{"datasourceType": "Sql", "connectionDetails": {"server": "s"}, "datasourceId": "x"}])
    payload = {"id": "model", "name": "Shop", "createReportEmbedURL": "https://embed.example", "@odata.context": "ctx"}
    refreshes = {"value": [{"status": "Completed", "requestId": "r", "refreshAttempts": [{"attemptId": 1}], "startTime": "s", "endTime": "e"}]}

    def call(method, path, body=None):
        return Response(refreshes if "/refreshes" in path else payload)

    monkeypatch.setattr(manage.powerbi, "_call", call)
    concise = manage.inspect(load(project_dir))
    assert concise["model"] == {"name": "Shop"} and concise["model_id"] == "model"
    assert concise["refresh_history"] == [{"status": "Completed", "startTime": "s", "endTime": "e"}]
    assert concise["datasources"] == [{"type": "Sql", "server": "s"}]
    assert manage.inspect(load(project_dir), full=True)["model"]["createReportEmbedURL"] == "https://embed.example"
    assert len(json.dumps(concise)) < len(json.dumps(manage.inspect(load(project_dir), full=True)))


def test_ship_evidence_includes_its_own_run(project_dir, service, capsys):
    cli.main(["ship", "-p", str(project_dir)])
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert "| ship -p" in readme and "running (this run)" in readme
    runs = [json.loads(line) for line in (project_dir / ".spotultra" / "runlog.jsonl").read_text().splitlines()]
    assert [(r["command"], r["outcome"]) for r in runs] == [("ship", "ok")]


def test_concise_inspect_summarises_refresh_errors(project_dir, monkeypatch):
    monkeypatch.setattr(manage, "_target", lambda p, m: ("ws", "model"))
    monkeypatch.setattr(manage.fabric, "find", lambda *a: None)
    monkeypatch.setattr(manage.powerbi, "datasources", lambda *a: [])
    error = json.dumps({"errorCode": "ProcessingError", "errorDescription": "Expression.Error: column missing. " * 20})
    refreshes = {"value": [{"status": "Failed", "serviceExceptionJson": error}, {"status": "Failed", "serviceExceptionJson": error}]}
    schedule = {"enabled": True, "days": ["Monday", "Friday"], "times": ["06:30"]}
    monkeypatch.setattr(
        manage.powerbi, "_call", lambda m, path, b=None: Response(refreshes if "/refreshes" in path else schedule if "Schedule" in path else {})
    )
    concise = manage.inspect(load(project_dir))
    first, second = concise["refresh_history"]
    assert first["error"].startswith("ProcessingError: Expression.Error") and len(first["error"]) < 140 and "error" not in second
    assert concise["refresh_schedule"]["days"] == "Monday, Friday"


def test_changed_connection_rebinds_and_refreshes_without_redeploy(project_dir, service, monkeypatch):
    from spotultra.core.connections import Match

    ship.run(load(project_dir), log=lambda m: None)
    service.calls.clear()
    bound = []
    other = Match("AzureDataLakeStorage", "https://a.example/c", "conn-2", "c2", "ShareableCloud")
    monkeypatch.setattr(publish.connect, "plan", lambda *a: [other])
    monkeypatch.setattr(
        publish.connect, "bind", lambda *a: bound.append(a) or [{"type": other.type, "path": other.path, "connection": "c2", "connection_id": "conn-2"}]
    )
    result = ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == [("refresh",)] and len(bound) == 1 and result["model"]["rebound"]
    service.calls.clear()
    ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == []


def test_changed_connection_setting_rebinds(project_dir, service, monkeypatch):
    ship.run(load(project_dir), log=lambda m: None)
    service.calls.clear()
    text = (project_dir / "spotultra.yaml").read_text()
    (project_dir / "spotultra.yaml").write_text(text + "connection: other\n")
    result = ship.run(load(project_dir), log=lambda m: None)
    assert _deploys(service) == [("refresh",)] and result["model"]["rebound"]


def test_cli_json_ship_stdout_is_json(project_dir, service, capsys):
    cli.main(["ship", "--json", "-p", str(project_dir)])
    captured = capsys.readouterr()
    assert json.loads(captured.out)["model"]["id"] and "model: deployed" in captured.err


def test_stage_seconds_are_unrounded_and_sum_with_outside_row(project_dir, service):
    result = ship.run(load(project_dir), log=lambda m: None)
    stages = result["stages"]
    assert {"check", "workspace", "build", "model", "checks", "report", "verify", "verify save", "evidence"} <= set(stages)
    assert all(isinstance(v, float) for v in stages.values())
    data = json.loads((project_dir / ".spotultra" / "evidence" / "ship.json").read_text())
    assert set(data["stages"]) >= {"model", "verify save"}


def test_cli_ship_readme_has_stage_table(project_dir, service, capsys):
    cli.main(["ship", "-p", str(project_dir)])
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert "## Ship stages" in readme and "| outside stages |" in readme and "| verify save |" in readme
    run = json.loads((project_dir / ".spotultra" / "runlog.jsonl").read_text().splitlines()[0])
    assert run["stages"]["model"] >= 0 and "." in run["start"]
    cli.main(["evidence", "-p", str(project_dir)])
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    rows = {
        line.split(" | ")[0]: float(line.split(" | ")[1].rstrip(" |"))
        for line in readme.split("## Ship stages")[1].splitlines()
        if line.startswith("| ") and "---" not in line and "stage |" not in line
    }
    total = rows.pop("| total")
    assert abs(sum(rows.values()) - total) < 0.3, rows


def test_stopped_ship_logs_stopped_and_exits_1(project_dir, service, capsys):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 5, source: structural}\n')
    with pytest.raises(SystemExit) as e:
        cli.main(["ship", "-p", str(project_dir)])
    run = json.loads((project_dir / ".spotultra" / "runlog.jsonl").read_text().splitlines()[-1])
    assert e.value.code == 1 and run["outcome"].startswith("stopped: checks or measures failed")


def test_stage_exception_writes_ids_and_evidence_then_raises(project_dir, service, monkeypatch, capsys):
    def broken(*a, **k):
        raise ship.ServiceError("report deploy rejected")

    monkeypatch.setattr(ship, "_report", broken)
    with pytest.raises(SystemExit) as e:
        cli.main(["ship", "-p", str(project_dir)])
    run = json.loads((project_dir / ".spotultra" / "runlog.jsonl").read_text().splitlines()[-1])
    assert e.value.code == 2 and run["ids"].get("model.id") == "SemanticModel-id" and run["outcome"].startswith("error: report deploy rejected")
    shipped = json.loads((project_dir / ".spotultra" / "evidence" / "ship.json").read_text())
    assert shipped["failed"].startswith("report: report deploy rejected") and "model" in shipped


def test_evidence_project_error_keeps_the_ship_result(project_dir, service, monkeypatch):
    def broken(*a, **k):
        raise ProjectError("bad evidence folder")

    monkeypatch.setattr(ship.evidence, "run", broken)
    result = ship.run(load(project_dir), log=lambda m: None)
    assert result["evidence"] == "not written: bad evidence folder" and result["verify"]


def test_bad_runlog_lines_are_skipped(project_dir, service):
    log = project_dir / ".spotultra" / "runlog.jsonl"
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
    result = ship.run(load(project_dir), log=lambda m: None)
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert result["verify"] and readme.count("| check |") == 1


def test_evidence_cells_are_sanitised_and_wall_time_uses_extremes(project_dir, service):
    log = project_dir / ".spotultra" / "runlog.jsonl"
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
    evidence.run(load(project_dir))
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    row = next(line for line in readme.splitlines() if line.startswith("| query"))
    assert "a\\|b c" in row and "error: x y\\|z" in row and len(row.split(" | ")[0]) <= 83
    assert "Wall time from the first to the last command: 301 s" in readme


def test_corrupt_state_names_the_file(project_dir, service):
    from spotultra.commands import state

    path = project_dir / ".spotultra" / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    with pytest.raises(ProjectError, match=r"state\.json is not valid JSON"):
        state.read(load(project_dir))


def test_ship_builds_the_model_once(project_dir, service, monkeypatch):
    calls = []
    original = publish.load_model
    monkeypatch.setattr(publish, "load_model", lambda p: calls.append(1) or original(p))
    ship.run(load(project_dir), log=lambda m: None)
    assert len(calls) == 1


def test_evidence_lists_the_kept_ship_json(project_dir, service):
    ship.run(load(project_dir), log=lambda m: None)
    result = evidence.run(load(project_dir))
    assert "ship.json (kept from the last ship)" in result["files"]


def test_cli_text_rounds_stage_seconds(project_dir, service, capsys):
    cli.main(["ship", "-p", str(project_dir)])
    out = capsys.readouterr().out
    stage_lines = out.split("stages:\n")[1].split("\n")
    shown = [line for line in stage_lines[:9] if line.startswith("  ")]
    assert shown and all(len(line.split(": ")[1].split(".")[1]) == 1 for line in shown), shown


def test_readme_explains_evidence_time_during_ship(project_dir, service, capsys):
    cli.main(["ship", "-p", str(project_dir)])
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert "counted under outside stages here" in readme
    shipped = json.loads((project_dir / ".spotultra" / "evidence" / "ship.json").read_text())
    assert shipped["stages"]["evidence"] >= 0
    cli.main(["evidence", "-p", str(project_dir)])
    readme = (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    assert "| evidence |" in readme and "counted under outside stages here" not in readme


@pytest.mark.parametrize("start, expected", [("model", 0), ("model", 7), ("report", 0), ("verify", 7)])
def test_ship_check_summary_is_not_duplicated(project_dir, service, start, expected):
    if start != "model":
        ship.run(load(project_dir), until="model", log=lambda m: None)
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: ' + str(expected) + ", source: structural}\n")
    result = ship.run(load(project_dir), start=start, log=lambda m: None)
    if "checks" in result:
        assert "checks" not in result["verify"]
        assert result["verify"]["checks_ref"] == "#/checks"
        summary = result["checks"]
    else:
        assert "checks_ref" not in result["verify"]
        summary = result["verify"]["checks"]
    assert summary["passed"] == int(expected == 0)
    assert len(summary["failed"]) == int(expected != 0)
    folder = project_dir / ".spotultra" / "evidence"
    assert json.loads((folder / "ship.json").read_text())["verify"] == result["verify"]
    details = json.loads((folder / "verify.json").read_text())["checks"]
    assert len(details) == 1 and details[0]["name"] == "rows"
    assert details[0]["got"] == 0 and details[0]["expect"] == expected


def test_prototype_ship_ends_with_the_review_handover(project_dir, service):
    (project_dir / "checks.yaml").unlink()
    lines = []
    result = ship.run(load(project_dir), log=lines.append)
    assert result["workflow"] == "prototype" and result["next"] == lines[-1]
    assert lines[-1].startswith("prototype ready for review: url (report Report-id, model SemanticModel-id); 0 errors. STOP")
    assert "spotultra workflow production" in lines[-1]
    assert result["checks"]["passed"] == 0 and result["check"].get("checks") is None
    assert "- Workflow: prototype" in (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    lines.clear()
    ship.run(load(project_dir), until="model", log=lines.append)
    assert not any(line.startswith("prototype ready") for line in lines)


def test_production_ship_reports_checks_and_check_warns_without_them(project_dir, service):
    from spotultra.commands import check

    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\nworkflow: production\n")
    lines = []
    result = ship.run(load(project_dir), log=lines.append)
    assert result["workflow"] == "production"
    assert lines[-1].startswith("production ship complete: url (report Report-id, model SemanticModel-id); 1 checks passed, 0 failed")
    assert "- Workflow: production" in (project_dir / ".spotultra" / "evidence" / "README.md").read_text()
    (project_dir / "checks.yaml").unlink()
    assert any("workflow production without checks.yaml" in w for w in check.run(load(project_dir))["warnings"])
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\n")
    assert check.run(load(project_dir))["warnings"] == []


def test_catalog_model_project_ship_hands_over_to_the_report_project(project_dir, service, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(project_dir / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    (project_dir / "report.yaml").unlink()
    (project_dir / "checks.yaml").unlink()
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\nrequirement: r-1\n")
    lines = []
    result = ship.run(load(project_dir), until="model", log=lines.append)
    assert result["workflow"] == "prototype" and result["next"] == lines[-1] and "report" not in result
    assert lines[-1].startswith("model ready: Shop in workspace Test (model SemanticModel-id); 0 checks passed, 0 errors.")
    assert 'spotultra init --requirement r-1 --model "Shop" --workspace Test' in lines[-1] and "Never put report.yaml here" in lines[-1]
    assert not any(line.startswith("## report.yaml") for line in lines)
    lines.clear()
    result = ship.run(load(project_dir), log=lines.append)
    assert result["next"].startswith("model ready: Shop") and "report" not in result and ("deploy", "Report") not in service.calls
