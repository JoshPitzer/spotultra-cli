import json
import ntpath
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotultra.commands.shared.session import opening
from spotultra.core import pbip, storage
from spotultra.errors import ProjectError, Restart, Uncertain
from spotultra.exchange import layout, outcomes, requests, runs


@pytest.mark.parametrize("prefix", ["", "run/002/", "run\\002\\", "C:\\answers\\run\\002\\", "C:/answers\\run/002\\"])
def test_response_matches_separators_without_changing_access_path(prefix):
    path = prefix + "model\\properties.json"
    answer = outcomes.Answers(None, 1, {"files": [path]})
    assert answer.file("model", "properties.json") == Path(path)
    assert answer.file("model/properties.json") == Path(path)
    assert answer.file("model\\properties.json") == Path(path)


@pytest.mark.parametrize("path", ["model/properties.json", "run/002/model/properties.json", "C:/answers/run/002/model/properties.json"])
def test_response_matches_forward_paths(path):
    assert outcomes.Answers(None, 1, {"files": [path]}).file("model", "properties.json") == Path(path)


@pytest.mark.parametrize("path", ["othermodel/properties.json", "model/properties.json.old", "model/otherproperties.json", "model/child/properties.json"])
def test_response_does_not_match_adjacent_names(path):
    assert outcomes.Answers(None, 1, {"files": [path.replace('/', '\\')]}).file("model", "properties.json") is None


@pytest.mark.parametrize("prefix", ["", "C:\\answers\\run\\002\\", "run/002/"])
def test_response_listing_compares_the_parent_with_either_separator(prefix):
    names = ("queries\\shape\\tables.json", "queries/shape/columns.json", "queries\\shape\\nested\\x.json", "queries/othershape/x.json")
    files = [prefix + name for name in names]
    answer = outcomes.Answers(None, 1, {"files": files})
    assert answer.listing("queries", "shape") == sorted(Path(f) for f in files[:2])
    assert answer.listing("queries\\shape") == sorted(Path(f) for f in files[:2])


def test_response_still_reads_the_native_file(tmp_path):
    path = tmp_path / "run" / "model" / "properties.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"answer": {"name": "Shop"}}))
    answer = outcomes.Answers(None, 1, {"files": [str(path)]})
    assert answer.exists("model", "properties.json")
    assert answer.answer("model", "properties.json") == {"name": "Shop"}


@pytest.mark.parametrize(
    ("path", "expected"),
    [(r"C:\catalog\payload", r"\\?\C:\catalog\payload"), (r"\\server\share\payload", r"\\?\UNC\server\share\payload"),
     (r"\\?\C:\catalog\payload", r"\\?\C:\catalog\payload"), (r"\\?\UNC\server\share\payload", r"\\?\UNC\server\share\payload")],
)
def test_windows_filesystem_spelling_handles_drives_unc_and_existing_prefix(monkeypatch, path, expected):
    monkeypatch.setattr(storage, "os", SimpleNamespace(name="nt", path=ntpath))
    assert str(storage.filesystem_path(Path(path))) == str(Path(expected))


def test_other_platforms_keep_native_path_spelling(tmp_path):
    if os.name != "nt":
        assert storage.filesystem_path(tmp_path) == tmp_path


def _subject(project_dir):
    project = opening.open_project(project_dir)
    return layout.project_subject(project.kind, project.guid, project.work)


def _payload():
    return "Example.Report", [pbip.definition_part("definition/pages/detail/page.json", b'{"name":"detail"}'), pbip.definition_part("definition.pbir", b'{}')]


def _deploy(payload=None, foreign=None):
    return runs.Ask(
        "deploy", {"workspace": "workspace", "type": "Report"}, request={"display_name": "Example", "payload": "Example.Report"},
        payload=payload or _payload(), foreign=foreign,
    )


def _run(subject, approved=True):
    runs.finish(complete=False)
    return runs.Run(subject, "staging-test", {}, runs.Options(True, approved, [], None))


def _read(run):
    run.round([runs.Ask("workspace", {"workspace": "workspace"})])[0].ok()


def _pending(run, ask):
    ask.step = run.count + 1
    k = run.keys
    run.record[k["steps"]].append({
        k["step"]: ask.step, k["round"]: run.rounds + 1, k["tool"]: layout.tool_name(ask.tool),
        k["step_arguments"]: run.arguments_of(ask), k["digest"]: requests.digest(ask.request, ask.payload),
        k["settled"]: False, k["applied"]: False,
    })
    run._save()
    folder = layout.payload_root(run.subject) / ask.payload[0]
    folder.mkdir(parents=True)
    (folder / "partial.json").write_text("{}")
    return folder


def test_payload_is_published_complete_and_replaces_stale_parts(project_dir):
    subject, payload = _subject(project_dir), _payload()
    requests.write_payload(subject, payload)
    folder = layout.payload_root(subject) / payload[0]
    (folder / "stale.json").write_text("{}")
    requests.write_payload(subject, payload)
    assert pbip.digest(pbip.parts(folder)) == pbip.digest(payload[1])
    requests.clear(subject)
    assert not layout.payload_root(subject).exists()


def test_failed_payload_stage_preserves_the_previous_complete_payload(project_dir, monkeypatch):
    subject, payload = _subject(project_dir), _payload()
    requests.write_payload(subject, payload)
    folder = layout.payload_root(subject) / payload[0]
    old = pbip.parts(folder)
    original = Path.write_bytes

    def fail(path, data):
        if path.name == "definition.pbir":
            raise OSError("staging interrupted")
        return original(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail)
    with pytest.raises(OSError, match="staging interrupted"):
        requests.write_payload(subject, payload)
    assert pbip.parts(folder) == old
    assert sorted(p.name for p in folder.parent.iterdir()) == [payload[0]]


@pytest.mark.parametrize("name", ["../outside", "/outside", "C:\\outside", "nested\\outside"])
def test_payload_cannot_escape_the_staging_root(project_dir, name):
    subject = _subject(project_dir)
    with pytest.raises(ProjectError):
        requests.write_payload(subject, (name, _payload()[1]))
    with pytest.raises(ProjectError):
        requests.write_payload(subject, ("Example.Report", [pbip.definition_part(name, b"{}")]))


@pytest.mark.skipif(os.name != "nt", reason="requires the native Windows filesystem")
@pytest.mark.parametrize("item", ["Example.Report", "Example.SemanticModel", "files"])
def test_native_windows_long_payload_staging_replacement_and_cleanup(tmp_path, item):
    root = tmp_path / "long"
    work = root.joinpath(*(["nested-project-" + "x" * 35] * 6))
    subject = layout.Subject({"kind": "preview"}, work, ())
    parts = [pbip.definition_part("definition/pages/detail/visuals/chart/visual.json", b"{}"), pbip.definition_part("definition.pbir", b"{}")]
    try:
        assert len(str(work)) > 260
        requests.write_payload(subject, (item, parts))
        folder = storage.filesystem_path(layout.payload_root(subject) / item)
        assert pbip.digest(pbip.parts(folder)) == pbip.digest(parts)
        requests.write_payload(subject, (item, parts[-1:]))
        assert pbip.parts(folder) == parts[-1:]
        requests.clear(subject)
        assert not storage.filesystem_path(layout.payload_root(subject)).exists()
    finally:
        if storage.filesystem_path(root).exists():
            shutil.rmtree(storage.filesystem_path(root))


def test_fresh_staging_failure_does_not_record_or_send_a_deploy_step(project_dir, tenant, monkeypatch):
    subject = _subject(project_dir)
    run = _run(subject)
    _read(run)
    original = requests.write_payload

    def fail(subject, payload):
        raise OSError("staging interrupted")

    monkeypatch.setattr(requests, "write_payload", fail)
    with pytest.raises(OSError, match="staging interrupted"):
        run.round([_deploy()])
    record = json.loads(layout.run_file(subject).read_text())
    assert [step["tool"] for step in record["steps"]] == ["read_workspace"]
    assert not tenant.sent
    monkeypatch.setattr(requests, "write_payload", original)
    resumed = _run(subject)
    _read(resumed)
    resumed.round([_deploy()])[0].ok()
    assert tenant.sent == [("Report", "Example", _payload()[1])]


@pytest.mark.parametrize("prior_read", [False, True])
def test_legacy_pending_unsent_payload_is_fully_restaged_before_send(project_dir, tenant, prior_read):
    subject = _subject(project_dir)
    run = _run(subject)
    if prior_read:
        _read(run)
    else:
        run._start()
    token = run.record[run.keys["start_token"]]
    _pending(run, _deploy())
    resumed = _run(subject)
    if prior_read:
        _read(resumed)
    resumed.round([_deploy()])[0].ok()
    assert tenant.sent == [("Report", "Example", _payload()[1])]
    assert resumed.record[resumed.keys["start_token"]] == token


def test_legacy_unsent_restaging_failure_keeps_the_step_pending(project_dir, tenant, monkeypatch):
    subject = _subject(project_dir)
    run = _run(subject)
    _read(run)
    _pending(run, _deploy())
    resumed = _run(subject)
    _read(resumed)
    monkeypatch.setattr(requests, "write_payload", lambda *args: (_ for _ in ()).throw(OSError("still failing")))
    with pytest.raises(OSError, match="still failing"):
        resumed.round([_deploy()])
    assert not tenant.sent
    assert json.loads(layout.run_file(subject).read_text())["steps"][-1]["settled"] is False


def test_known_completed_write_does_not_restage_or_replay_when_payload_is_gone(project_dir, tenant, monkeypatch):
    subject = _subject(project_dir)
    run = _run(subject)
    _read(run)
    run.round([_deploy()])[0].ok()
    requests.clear(subject)
    monkeypatch.setattr(requests, "write_payload", lambda *args: pytest.fail("completed step must not stage"))
    resumed = _run(subject)
    _read(resumed)
    resumed.round([_deploy()])[0].ok()
    assert len(tenant.sent) == 1


def test_lost_write_run_is_uncertain_without_restaging_or_replaying(project_dir, tenant, monkeypatch):
    subject = _subject(project_dir)
    run = _run(subject)
    _read(run)
    run.round([_deploy()])[0].ok()
    tenant.runs.clear()
    monkeypatch.setattr(requests, "write_payload", lambda *args: pytest.fail("unknown write must not stage"))
    resumed = _run(subject)
    with pytest.raises(Uncertain):
        _read(resumed)
    assert len(tenant.sent) == 1


def test_changed_payload_on_resume_restarts_without_sending(project_dir, tenant):
    subject = _subject(project_dir)
    run = _run(subject)
    _read(run)
    _pending(run, _deploy())
    resumed = _run(subject)
    _read(resumed)
    with pytest.raises(Restart):
        resumed.round([_deploy(("Example.Report", [pbip.definition_part("definition.pbir", b'{"changed":true}')]))])
    assert not tenant.sent


def test_replacement_approval_precedes_staging_or_write(project_dir, tenant, monkeypatch):
    run = _run(_subject(project_dir), approved=False)
    monkeypatch.setattr(requests, "write_payload", lambda *args: pytest.fail("unapproved write must not stage"))
    with pytest.raises(ProjectError, match="did not author"):
        run.round([_deploy(foreign="an item this subject did not author")])
    assert not tenant.sent


def test_running_write_is_polled_without_rebuilding_or_resending_payload(project_dir, tenant, monkeypatch):
    subject = _subject(project_dir)
    call, staged, write = tenant.call, [], requests.write_payload

    def stage(subject, payload):
        staged.append(payload)
        write(subject, payload)

    def running(tool, arguments):
        reply = call(tool, arguments)
        return {**reply, "status": "running"} if tool == "deploy_item" else reply

    monkeypatch.setattr(requests, "write_payload", stage)
    monkeypatch.setattr(tenant, "call", running)
    run = _run(subject)
    _read(run)
    run.round([_deploy()])[0].ok()
    assert len(staged) == 1 and len(tenant.sent) == 1 and tenant.statuses == 1
