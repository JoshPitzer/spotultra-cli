import base64
import json

import pytest

from spotultra.cli import parser
from spotultra.commands import extract
from spotultra.core import pbip
from spotultra.errors import ProjectError, ServiceError
from spotultra.service import http, powerbi


def part(path: str, content) -> dict:
    raw = content if isinstance(content, bytes) else json.dumps(content).encode() if isinstance(content, dict) else content.encode()
    return {"path": path, "payload": base64.b64encode(raw).decode(), "payloadType": "InlineBase64"}


PBIR = {"version": "4.0", "datasetReference": {"byConnection": {"connectionString": "semanticmodelid=imported"}}}
PLATFORM = part(".platform", "{}")
MODEL_PARTS = [
    part("definition.pbism", {"version": "4.0"}),
    part("definition/model.tmdl", "model Model"),
    part("definition/tables/Sales.tmdl", "table Sales"),
    PLATFORM,
]
REPORT_PARTS = [part("definition.pbir", PBIR), part("definition/pages/p1/page.json", {}), part("definition/pages/p1/visuals/v1/visual.json", {}), PLATFORM]
LEGACY_PARTS = [part("definition.pbir", PBIR), part("report.json", {"sections": [{"visualContainers": [{}, {}]}, {"visualContainers": [{}]}]})]


class Service:
    def __init__(self, monkeypatch, report_format="PBIR", report_parts=REPORT_PARTS):
        self.calls = []
        self.report_format = report_format
        self.report_parts = report_parts
        self.refuse_report = False
        monkeypatch.setattr(extract.fabric, "workspace_id", lambda w: self.calls.append(("workspace", w)) or "ws")
        monkeypatch.setattr(extract.fabric, "definition", self.definition)
        monkeypatch.setattr(extract.powerbi, "import_file", self.import_file)
        monkeypatch.setattr(extract.powerbi, "delete_report", lambda ws, i: self.calls.append(("delete Report", i)))
        monkeypatch.setattr(extract.powerbi, "delete_model", lambda ws, i: self.calls.append(("delete SemanticModel", i)))

    def import_file(self, workspace, name, data):
        self.calls.append(("import", name))
        return {"reports": [{"id": f"r-{name}"}], "datasets": [{"id": f"m-{name}"}]}

    def definition(self, workspace, kind, item_id, definition_format=None):
        self.calls.append(("definition", kind, definition_format))
        if kind == "SemanticModel":
            return {"parts": MODEL_PARTS, "format": "TMDL"}
        if self.refuse_report:
            raise ServiceError("Report Workload failed to export the report")
        return {"parts": self.report_parts, "format": self.report_format}


@pytest.fixture
def pbix_tree(tmp_path):
    source = tmp_path / "competitions"
    (source / "a" / "2025").mkdir(parents=True)
    (source / "a" / "2025" / "alpha.pbix").write_bytes(b"alpha")
    (source / "b").mkdir()
    (source / "b" / "beta.PBIX").write_bytes(b"beta")
    (source / ".hidden").mkdir()
    (source / ".hidden" / "skip.pbix").write_bytes(b"skip")
    return source


def test_write_decodes_parts_skips_dot_files_and_round_trips(tmp_path):
    written = pbip.write(tmp_path / "Shop.SemanticModel", MODEL_PARTS)
    assert written == ["definition.pbism", "definition/model.tmdl", "definition/tables/Sales.tmdl"]
    assert (tmp_path / "Shop.SemanticModel" / "definition" / "tables" / "Sales.tmdl").read_text() == "table Sales"
    assert not (tmp_path / "Shop.SemanticModel" / ".platform").exists()
    assert pbip.digest(pbip.parts(tmp_path / "Shop.SemanticModel")) == pbip.digest(MODEL_PARTS[:3])


@pytest.mark.parametrize("path", ["../escape.json", "/abs.json", "definition/../../x", "a\\b"])
def test_write_rejects_unsafe_paths_before_writing_anything(tmp_path, path):
    with pytest.raises(ValueError):
        pbip.write(tmp_path / "Shop.Report", [part("definition.pbir", PBIR), part(path, "x")])
    assert not (tmp_path / "Shop.Report").exists()


def test_bind_by_path_rewrites_only_the_dataset_reference():
    bound = pbip.bind_by_path(REPORT_PARTS, "Shop.SemanticModel")
    pbir = json.loads(base64.b64decode(bound[0]["payload"]))
    assert pbir == {"version": "4.0", "datasetReference": {"byPath": {"path": "../Shop.SemanticModel"}}}
    assert bound[1:] == REPORT_PARTS[1:]


def test_outline_counts_tables_pages_and_visuals_in_both_report_formats():
    assert pbip.outline(MODEL_PARTS) == {"tables": 1}
    assert pbip.outline(REPORT_PARTS) == {"pages": 1, "visuals": 1}
    assert pbip.outline(LEGACY_PARTS) == {"pages": 2, "visuals": 3}


def test_multipart_wraps_file_bytes():
    body, content_type = http.multipart("file", 'a"b.pbix', b"\x00data")
    boundary = content_type.split("boundary=")[1]
    assert content_type.startswith("multipart/form-data; ")
    assert body.startswith(f"--{boundary}\r\n".encode()) and body.endswith(f"\r\n--{boundary}--\r\n".encode())
    assert b'filename="ab.pbix"' in body and b"\r\n\r\n\x00data\r\n" in body


def test_polls_start_short_and_grow_to_the_service_hint():
    delays = http.polls(20)
    assert [next(delays) for _ in range(9)] == [1, 1.5, 2.25, 3.375, 5.0625, 7.59375, 11.390625, 17.0859375, 20]


def test_operation_result_returns_body_or_follows_the_operation(monkeypatch):
    assert http.operation_result(http.Response(200, {}, {"definition": 1}), "read") == {"definition": 1}
    polls, slept = [], []

    def request(method, url, *a, **k):
        polls.append((method, url))
        return http.Response(200, {}, {"status": "Running" if len(polls) == 1 else "Succeeded"} if url == "op" else {"definition": 2})

    monkeypatch.setattr(http, "request", request)
    monkeypatch.setattr(http.time, "sleep", slept.append)
    assert http.operation_result(http.Response(202, {"Location": "op", "Retry-After": "20"}, ""), "read") == {"definition": 2}
    assert polls == [("GET", "op"), ("GET", "op"), ("GET", "op/result")]
    assert slept == [1, 1.5]


def test_import_file_posts_once_retrying_only_throttling_and_waits(monkeypatch):
    calls = []
    states = iter([{"importState": "Publishing"}, {"importState": "Succeeded", "reports": [{"id": "r"}]}])

    def call(method, path, body=None, retry=True, content_type="application/json", retry_status=None):
        calls.append((method, path, retry_status, content_type))
        return http.Response(202, {}, {"id": "imp"}) if method == "POST" else http.Response(200, {}, next(states))

    monkeypatch.setattr(powerbi, "_call", call)
    monkeypatch.setattr(powerbi.time, "sleep", lambda s: None)
    monkeypatch.setattr(powerbi.fabric, "is_personal", lambda w: False)
    assert powerbi.import_file("ws", "Shop", b"pbix")["reports"] == [{"id": "r"}]
    method, path, retry_status, content_type = calls[0]
    assert method == "POST" and "nameConflict=GenerateUniqueName" in path and "datasetDisplayName=Shop" in path
    assert retry_status == {429} and content_type.startswith("multipart/form-data")
    assert [c[1] for c in calls[1:]] == ["/groups/ws/imports/imp"] * 2


def test_request_retries_only_the_statuses_it_is_given(monkeypatch):
    replies = [http.Response(429, {"Retry-After": "0"}, ""), http.Response(500, {}, "")]
    calls = []
    monkeypatch.setattr(http, "_send", lambda *a: calls.append(a) or replies[len(calls) - 1])
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    monkeypatch.setattr(http.auth, "resource", lambda name: "aud")
    assert http.request("POST", "u", b"x", retry_status={429}).status == 500
    assert len(calls) == 2


def test_import_file_reports_a_failed_import(monkeypatch):
    replies = iter([http.Response(202, {}, {"id": "imp"}), http.Response(200, {}, {"importState": "Failed", "error": {"code": "PackageNotValid"}})])
    monkeypatch.setattr(powerbi, "_call", lambda *a, **k: next(replies))
    monkeypatch.setattr(powerbi.time, "sleep", lambda s: None)
    monkeypatch.setattr(powerbi.fabric, "is_personal", lambda w: False)
    with pytest.raises(ServiceError, match="PackageNotValid"):
        powerbi.import_file("ws", "Shop", b"pbix")


def mapping(out) -> dict:
    return {e["source"]: e for e in json.loads((out / "mapping.json").read_text())["conversions"]}


def quiet(**options) -> dict:
    return {"log": lambda line: None, **options}


def test_run_writes_one_folder_per_conversion_and_a_mapping(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    out = tmp_path / "out"
    lines = []
    result = extract.run(str(pbix_tree), "Workspace", str(out), log=lines.append)
    assert (result["files"], result["extracted"], result["failed"]) == (2, 2, 0) and "stopped" not in result and "failures" not in result
    assert sorted(p.name for p in out.iterdir()) == ["alpha", "beta", "index.md", "mapping.json"]
    assert sorted(p.name for p in (out / "alpha").iterdir()) == ["alpha.Report", "alpha.SemanticModel", "summary.md"]
    assert (out / "beta" / "beta.Report" / "definition" / "pages" / "p1" / "visuals" / "v1" / "visual.json").exists()
    pbir = json.loads((out / "alpha" / "alpha.Report" / "definition.pbir").read_text())
    assert pbir["datasetReference"] == {"byPath": {"path": "../alpha.SemanticModel"}}
    entry = mapping(out)[str(pbix_tree / "a" / "2025" / "alpha.pbix")]
    assert {k: entry[k] for k in ("conversion", "report", "semantic_model", "report_format", "model_format", "pages", "visuals", "tables", "removed")} == {
        "conversion": "alpha",
        "report": "alpha/alpha.Report",
        "semantic_model": "alpha/alpha.SemanticModel",
        "report_format": "PBIR",
        "model_format": "TMDL",
        "pages": 1,
        "visuals": 1,
        "tables": 1,
        "removed": True,
    }
    assert entry["items"] == {"Report": ["r-alpha"], "SemanticModel": ["m-alpha"]} and len(entry["sha256"]) == 64 and entry["seconds"] >= 0
    assert len(lines) == 2 and all(" extracted PBIR 1p/1v/1t " in line for line in lines)
    assert ("definition", "Report", None) in service.calls and ("definition", "SemanticModel", "TMDL") in service.calls
    for name in ("alpha", "beta"):
        removals = [c for c in service.calls if c[0].startswith("delete") and c[1].endswith(name)]
        assert removals == [("delete Report", f"r-{name}"), ("delete SemanticModel", f"m-{name}")]


def test_parallel_conversions_all_land_in_the_mapping(tmp_path, monkeypatch):
    Service(monkeypatch)
    source = tmp_path / "many"
    source.mkdir()
    for n in range(9):
        (source / f"f{n}.pbix").write_bytes(f"file {n}".encode())
    result = extract.run(str(source), "W", str(tmp_path / "out"), **quiet(parallel=4))
    assert result["extracted"] == 9 and len(mapping(tmp_path / "out")) == 9
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [*[f"f{n}" for n in range(9)], "index.md", "mapping.json"]


def test_runs_add_to_one_mapping_and_skip_current_conversions(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    alpha = pbix_tree / "a" / "2025" / "alpha.pbix"
    extract.run(str(alpha), "W", str(tmp_path), **quiet())
    extract.run(str(pbix_tree / "b" / "beta.PBIX"), "W", str(tmp_path), **quiet())
    assert set(mapping(tmp_path)) == {str(alpha), str(pbix_tree / "b" / "beta.PBIX")}
    service.calls.clear()
    again = extract.run(str(pbix_tree), "W", str(tmp_path), **quiet())
    assert again["current"] == 2 and [c[0] for c in service.calls] == ["workspace"]
    alpha.write_bytes(b"alpha v2")
    assert extract.run(str(pbix_tree), "W", str(tmp_path), **quiet())["extracted"] == 1


def test_force_replaces_the_conversion_and_drops_stale_files(pbix_tree, tmp_path, monkeypatch):
    Service(monkeypatch)
    alpha = pbix_tree / "a" / "2025" / "alpha.pbix"
    extract.run(str(alpha), "W", str(tmp_path), **quiet())
    stale = tmp_path / "alpha" / "alpha.Report" / "definition" / "pages" / "old" / "page.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}")
    assert extract.run(str(alpha), "W", str(tmp_path), **quiet(force=True))["extracted"] == 1
    assert not stale.exists() and not list(tmp_path.glob(".*"))


def test_legacy_report_is_saved_in_its_stored_format(pbix_tree, tmp_path, monkeypatch):
    Service(monkeypatch, report_format="PBIR-Legacy", report_parts=LEGACY_PARTS)
    beta = pbix_tree / "b" / "beta.PBIX"
    extract.run(str(beta), "W", str(tmp_path), **quiet())
    entry = mapping(tmp_path)[str(beta)]
    assert entry["report_format"] == "PBIR-Legacy" and (entry["pages"], entry["visuals"]) == (2, 3)
    assert (tmp_path / "beta" / "beta.Report" / "report.json").exists()


def test_failed_definition_removes_published_items_writes_nothing_and_is_retried(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    service.refuse_report = True
    beta = pbix_tree / "b" / "beta.PBIX"
    result = extract.run(str(beta), "W", str(tmp_path), **quiet())
    assert result["stopped"] == "1 of 1 files failed"
    assert result["failures"] == [{"source": "beta.PBIX", "error": "Report Workload failed to export the report"}]
    assert ("delete Report", "r-beta") in service.calls and ("delete SemanticModel", "m-beta") in service.calls
    assert not (tmp_path / "beta").exists() and not list(tmp_path.glob(".*"))
    entry = mapping(tmp_path)[str(beta)]
    assert entry["status"] == "failed" and entry["removed"] is True
    service.refuse_report = False
    assert extract.run(str(beta), "W", str(tmp_path), **quiet())["extracted"] == 1


def test_failed_reextraction_keeps_the_previous_conversion(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    beta = pbix_tree / "b" / "beta.PBIX"
    extract.run(str(beta), "W", str(tmp_path), **quiet())
    service.refuse_report = True
    assert extract.run(str(beta), "W", str(tmp_path), **quiet(force=True))["failed"] == 1
    entry = mapping(tmp_path)[str(beta)]
    assert entry["status"] == "extracted" and "failed to export" in entry["last_error"]
    assert (tmp_path / "beta" / "beta.Report" / "definition.pbir").exists()


def test_keep_leaves_published_items_and_records_their_ids(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    beta = pbix_tree / "b" / "beta.PBIX"
    extract.run(str(beta), "W", str(tmp_path), **quiet(keep=True))
    entry = mapping(tmp_path)[str(beta)]
    assert entry["kept"] == {"Report": ["r-beta"], "SemanticModel": ["m-beta"]} and "removed" not in entry
    assert not [c for c in service.calls if c[0].startswith("delete")]


def test_refuses_folders_the_mapping_does_not_list_and_name_collisions(pbix_tree, tmp_path, monkeypatch):
    service = Service(monkeypatch)
    (tmp_path / "beta").mkdir()
    refused = extract.run(str(pbix_tree / "b" / "beta.PBIX"), "W", str(tmp_path), **quiet())
    assert refused["failed"] == 1 and "--force" in refused["failures"][0]["error"]
    (tmp_path / "beta").rmdir()
    extract.run(str(pbix_tree / "b" / "beta.PBIX"), "W", str(tmp_path), **quiet())
    twin = pbix_tree / "c" / "beta.pbix"
    twin.parent.mkdir()
    twin.write_bytes(b"other")
    service.calls.clear()
    clash = extract.run(str(twin), "W", str(tmp_path), **quiet())
    assert "rename one of the files" in clash["failures"][0]["error"]
    assert not [c for c in service.calls if c[0] == "import"]


def test_same_named_files_in_one_batch_convert_only_the_first(tmp_path, monkeypatch):
    service = Service(monkeypatch)
    for folder in ("a", "b"):
        (tmp_path / "src" / folder).mkdir(parents=True)
        (tmp_path / "src" / folder / "same.pbix").write_bytes(folder.encode())
    result = extract.run(str(tmp_path / "src"), "W", str(tmp_path / "out"), **quiet())
    assert (result["extracted"], result["failed"]) == (1, 1) and [c for c in service.calls if c[0] == "import"] == [("import", "same")]
    assert mapping(tmp_path / "out")[str(tmp_path / "src" / "a" / "same.pbix")]["status"] == "extracted"


def test_no_pbix_bad_mapping_or_parallel_is_refused_before_any_service_call(tmp_path, monkeypatch):
    monkeypatch.setattr(extract.fabric, "workspace_id", lambda w: pytest.fail("must not resolve the workspace"))
    with pytest.raises(ProjectError, match=r"no \.pbix"):
        extract.run(str(tmp_path), "W", str(tmp_path / "out"), **quiet())
    with pytest.raises(ProjectError):
        extract.run(str(tmp_path / "missing.pbix"), "W", str(tmp_path / "out"), **quiet())
    with pytest.raises(ProjectError, match="parallel"):
        extract.run(str(tmp_path), "W", str(tmp_path / "out"), **quiet(parallel=0))
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "mapping.json").write_text("[]")
    with pytest.raises(ProjectError, match="not a conversion mapping"):
        extract.read_mapping(tmp_path / "out")


def test_cli_parses_extract_and_requires_workspace_and_out():
    args = parser().parse_args(["extract", "reports", "--workspace", "Lab", "-o", "out", "--keep", "--parallel", "2"])
    assert (args.source, args.workspace, args.out, args.keep, args.force, args.parallel) == ("reports", "Lab", "out", True, False, 2)
    assert parser().parse_args(["extract", "reports", "--workspace", "Lab", "-o", "out"]).parallel == 4
    with pytest.raises(SystemExit):
        parser().parse_args(["extract", "reports", "-o", "out"])
    with pytest.raises(SystemExit):
        parser().parse_args(["extract", "reports", "--workspace", "Lab"])
