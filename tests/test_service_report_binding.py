import base64
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotultra import config
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.commands.develop import ship
from spotultra.commands.shared import publish, target
from spotultra.core import pbip
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.project import load


def _part(path, value):
    return {"path": path, "payload": base64.b64encode(json.dumps(value).encode()).decode(), "payloadType": "InlineBase64"}


def _binding(parts):
    return json.loads(base64.b64decode(next(part["payload"] for part in parts if part["path"] == "definition.pbir")))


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


def test_direct_report_publication_uses_service_binding_and_preserves_local_build(report_dir, monkeypatch):
    project = load(report_dir)
    built = _report(report_dir / "build" / "Publication.Report")
    local = Path(built["folder"], "definition.pbir").read_bytes()
    sent = []
    model = SimpleNamespace(name="Model With Spaces")
    bound = target.ModelTarget("model-workspace", "bound-model", model.name)
    monkeypatch.setattr(publish, "model_for_report", lambda project: (model, bound))
    monkeypatch.setattr(publish, "build_report", lambda *args: built)
    monkeypatch.setattr(publish.fabric, "workspace_id", lambda name: "report-workspace")
    monkeypatch.setattr(publish.fabric, "workspace_name", lambda identifier: "Model Workspace")
    monkeypatch.setattr(publish.fabric, "find", lambda *args: None)

    def deploy(workspace, kind, name, parts, existing):
        sent.extend(parts)
        return {"type": kind, "name": name, "id": "report-id", "created": True}

    monkeypatch.setattr(publish.fabric, "deploy", deploy)
    monkeypatch.setattr(publish.powerbi, "report_url", lambda *args: "review")
    publish.deploy_report(project)
    assert _binding(sent)["datasetReference"] == {"byConnection": {"connectionString": "semanticmodelid=bound-model"}}
    assert Path(built["folder"], "definition.pbir").read_bytes() == local


def test_preview_publication_uses_service_binding_and_preserves_local_build(catalog_root, monkeypatch):
    sent = []
    items = {}
    monkeypatch.setattr(preview_deploy.fabric, "workspace_id", lambda name: "workspace")
    monkeypatch.setattr(preview_deploy.fabric, "workspace_name", lambda identifier: "Personal workspace")
    monkeypatch.setattr(preview_deploy.fabric, "find", lambda workspace, kind, name: items.get(kind))
    monkeypatch.setattr(preview_deploy.powerbi, "refresh", lambda *args: {"status": "Completed"})
    monkeypatch.setattr(preview_deploy.powerbi, "report_url", lambda *args: "review")

    def deploy(workspace, kind, name, parts, existing):
        identity = "model-id" if kind == "SemanticModel" else "report-id"
        items[kind] = identity
        if kind == "Report":
            sent.extend(parts)
        return {"type": kind, "name": name, "id": identity, "created": existing is None}

    monkeypatch.setattr(preview_deploy.fabric, "deploy", deploy)
    with config.scope({"tenant": {"id": catalog_roots.read(catalog_root)["tenant_id"]}}):
        result = preview_deploy.preview(catalog_root, None, None, False)
    assert _binding(sent)["datasetReference"] == {"byConnection": {"connectionString": "semanticmodelid=model-id"}}
    folder = catalog_content.preview_dir(catalog_root) / preview_stored.WORK_DIR / preview_stored.BUILD_DIR / f"{result['report']['name']}.Report"
    local = json.loads((folder / "definition.pbir").read_text())
    assert "Data Source=" in local["datasetReference"]["byConnection"]["connectionString"]


def test_ship_hashes_the_transmitted_binding_for_unchanged_detection(report_dir, monkeypatch):
    project = load(report_dir)
    built = _report(report_dir / "build" / "Publication.Report")
    sent = []
    existing = None
    monkeypatch.setattr(ship.publish, "build_report", lambda *args: built)
    monkeypatch.setattr(ship.fabric, "workspace_name", lambda *args: "Display Name")
    monkeypatch.setattr(ship.fabric, "find", lambda *args: existing)
    monkeypatch.setattr(ship.powerbi, "report", lambda *args: {"datasetId": "bound-model"})
    monkeypatch.setattr(ship.powerbi, "report_url", lambda *args: "review")

    def deploy(workspace, kind, name, parts, prior):
        sent.extend(parts)
        return {"type": kind, "name": name, "id": "report-id", "created": prior is None}

    monkeypatch.setattr(publish.fabric, "deploy", deploy)
    found = target.ModelTarget("model-workspace", "bound-model", "Model")
    ship._report(project, "report-workspace", SimpleNamespace(name="Model"), False, False, found)
    existing = "report-id"
    sent.clear()
    result = ship._report(project, "report-workspace", SimpleNamespace(name="Model"), False, False, found)
    assert result["skipped"] == "definition unchanged and bound to the model"
    assert sent == []
