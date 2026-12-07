import base64
import json
from copy import deepcopy
from pathlib import Path

import pytest
from catalog_test_support import BOUND_MODEL, WORKSPACE
from exchange_test_support import drive, replay
from pbip_test_support import published_tree

from spotultra import config, datafiles
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.commands.develop import ship
from spotultra.commands.shared import target
from spotultra.commands.shared.publish import deployment
from spotultra.core import pbip
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog.layout import REPORT_KIND


def _part(path, value):
    return {"path": path, "payload": base64.b64encode(json.dumps(value).encode()).decode(), "payloadType": "InlineBase64"}


def _binding(parts):
    return json.loads(base64.b64decode(next(part["payload"] for part in parts if part["path"] == "definition.pbir")))


def _sent(tenant):
    return _binding(tenant.sent[-1][2])


def _report(out_dir):
    definition = {
        "version": "4.0",
        "datasetReference": {"byConnection": {"connectionString": "Data Source=desktop-only;Initial Catalog=Model With Spaces;semanticmodelid=old-model"}},
    }
    folder = pbip.store(out_dir, REPORT_KIND, "Publication", {"definition.pbir": json.dumps(definition).encode()})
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


def test_direct_report_publication_uses_service_binding_and_preserves_local_build(report_dir, tenant, monkeypatch, tmp_path):
    built = _report(report_dir / "build")
    local = (published_tree(Path(built["folder"]), tmp_path) / "definition.pbir").read_bytes()
    monkeypatch.setattr(deployment, "build_report", lambda *args: built)
    replay(tenant, report_dir, lambda project, work: deployment.deploy_report(project, work), command="report")
    assert _sent(tenant)["datasetReference"] == {"byConnection": {"connectionString": f"semanticmodelid={BOUND_MODEL}"}}
    assert (published_tree(Path(built["folder"]), tmp_path) / "definition.pbir").read_bytes() == local


def test_preview_publication_uses_service_binding_and_preserves_local_build(catalog_root, tenant, capsys, tmp_path):
    code, result, _ = drive(["report-template", "preview", "--workspace", WORKSPACE], tenant, capsys)
    assert code == 0
    home = catalog_content.preview_dir(catalog_root)
    sent = _sent(tenant)
    assert sent["datasetReference"] == {"byConnection": {"connectionString": f"semanticmodelid={result['model']['id']}"}}
    stored = home / preview_stored.WORK_DIR / preview_stored.BUILD_DIR / "Report"
    assert pbip.identify(stored) == ("Report", result["report"]["name"])
    folder = published_tree(stored, tmp_path)
    local = json.loads((folder / "definition.pbir").read_text())
    assert "Data Source=" in local["datasetReference"]["byConnection"]["connectionString"]


def test_ship_hashes_the_transmitted_binding_for_unchanged_detection(report_dir, tenant, monkeypatch):
    built = _report(report_dir / "build")
    monkeypatch.setattr(ship.building, "build_report", lambda *args: built)
    found = target.ModelTarget(WORKSPACE, BOUND_MODEL)

    def report(project, work):
        return ship._report(project, work, WORKSPACE, work.shape(found)[0], False, None, found)

    first = replay(tenant, report_dir, report)
    assert first["created"] is True and [tool for tool, _ in tenant.calls].count("deploy_item") == 1
    tenant.calls.clear()
    result = replay(tenant, report_dir, report)
    assert result["skipped"] == "definition unchanged and bound to the model"
    assert [tool for tool, _ in tenant.calls if tool == "deploy_item"] == []


def test_service_binding_uses_its_own_format(monkeypatch):
    values = config.data(*datafiles.FORMATS_PBIR)["definition_values"]
    monkeypatch.setitem(values, "service_connection_string", "bound:{model_id}")
    part = _part("definition.pbir", {"datasetReference": {}})
    result = _binding(pbip.bind_for_service([part], "  model  "))
    assert result["datasetReference"]["byConnection"]["connectionString"] == "bound:model"
