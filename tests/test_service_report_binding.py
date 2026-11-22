import base64
import json
from copy import deepcopy
from pathlib import Path

import pytest
from conftest import BOUND_MODEL, WORKSPACE, drive, replay

from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.commands.develop import ship
from spotultra.commands.shared import publish, session, target
from spotultra.core import pbip
from spotultra.core.catalog import content as catalog_content
from spotultra.exchange import layout as exchange_layout


def _part(path, value):
    return {"path": path, "payload": base64.b64encode(json.dumps(value).encode()).decode(), "payloadType": "InlineBase64"}


def _binding(parts):
    return json.loads(base64.b64decode(next(part["payload"] for part in parts if part["path"] == "definition.pbir")))


def _sent(subject, folder):
    return json.loads((exchange_layout.payload_root(subject) / folder / "definition.pbir").read_text())


def _report(folder):
    folder.mkdir(parents=True)
    definition = {
        "version": "4.0",
        "datasetReference": {"byConnection": {"connectionString": "Data Source=desktop-only;Initial Catalog=Model With Spaces;semanticmodelid=old-model"}},
    }
    (folder / "definition.pbir").write_text(json.dumps(definition))
    return {"folder": str(folder), "pages": 1, "visuals": 1, "warnings": []}


def test_service_binding_changes_only_the_model_reference_and_copies_parts():
    parts = [
        _part("definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": "../Local.SemanticModel"}}}),
        _part("definition/pages/p1/visuals/v1/visual.json", {"visual": {"query": {"Target": "same"}, "objects": {"labels": {"fontSize": 15}}}}),
    ]
    before = deepcopy(parts)
    result = pbip.bind_for_service(parts, "bound-model")
    assert parts == before
    assert _binding(result) == {"version": "4.0", "datasetReference": {"byConnection": {"connectionString": "semanticmodelid=bound-model"}}}
    assert result[1] == parts[1]
    assert all(actual is not original for actual, original in zip(result, parts, strict=True))


@pytest.mark.parametrize("model_id", [None, "", "  ", "model;other=value", "model\nother", 1])
def test_service_binding_requires_an_explicit_model_id(model_id):
    with pytest.raises(ValueError, match="explicit semantic model ID"):
        pbip.bind_for_service([_part("definition.pbir", {"version": "4.0"})], model_id)


def test_service_binding_requires_a_report_definition():
    with pytest.raises(ValueError, match=r"definition\.pbir"):
        pbip.bind_for_service([_part("definition.pbism", {})], "model")


def test_direct_report_publication_uses_service_binding_and_preserves_local_build(report_dir, tenant, monkeypatch):
    built = _report(report_dir / "build" / "Publication.Report")
    local = Path(built["folder"], "definition.pbir").read_bytes()
    monkeypatch.setattr(publish, "build_report", lambda *args: built)
    replay(tenant, report_dir, lambda project, work: publish.deploy_report(project, work), command="report")
    found = session.open_project(report_dir)
    subject = exchange_layout.project_subject(found.kind, found.guid, found.work)
    assert _sent(subject, "Publication.Report")["datasetReference"] == {"byConnection": {"connectionString": f"semanticmodelid={BOUND_MODEL}"}}
    assert Path(built["folder"], "definition.pbir").read_bytes() == local


def test_preview_publication_uses_service_binding_and_preserves_local_build(catalog_root, tenant, capsys):
    code, result, _ = drive(["report-template", "preview", "--workspace", WORKSPACE], tenant, capsys)
    assert code == 0
    home = catalog_content.preview_dir(catalog_root)
    subject = exchange_layout.preview_subject(home / preview_stored.WORK_DIR)
    sent = _sent(subject, f"{result['report']['name']}.Report")
    assert sent["datasetReference"] == {"byConnection": {"connectionString": f"semanticmodelid={result['model']['id']}"}}
    folder = home / preview_stored.WORK_DIR / preview_stored.BUILD_DIR / f"{result['report']['name']}.Report"
    local = json.loads((folder / "definition.pbir").read_text())
    assert "Data Source=" in local["datasetReference"]["byConnection"]["connectionString"]


def test_ship_hashes_the_transmitted_binding_for_unchanged_detection(report_dir, tenant, monkeypatch):
    built = _report(report_dir / "build" / "Publication.Report")
    monkeypatch.setattr(ship.publish, "build_report", lambda *args: built)
    found = target.ModelTarget(WORKSPACE, BOUND_MODEL)

    def report(project, work):
        return ship._report(project, work, WORKSPACE, work.shape(found)[0], False, None, found)

    first = replay(tenant, report_dir, report)
    assert first["created"] is True and [tool for tool, _ in tenant.calls].count("deploy_item") == 1
    tenant.calls.clear()
    result = replay(tenant, report_dir, report)
    assert result["skipped"] == "definition unchanged and bound to the model"
    assert [tool for tool, _ in tenant.calls if tool == "deploy_item"] == []
