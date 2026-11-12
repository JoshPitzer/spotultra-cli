import base64
import json
from copy import deepcopy

from spotultra.cli import app
from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report.fields import Fields, field_list


def test_prebound_treemap_preview_keeps_bindings_and_colours_actual_groups(catalog_root, monkeypatch, capsys):
    folder = catalog_records.report_template_dir(catalog_root)
    colours = ["#112233", "#AABBCC"]
    settings.set_values(
        folder,
        {
            "layout": {
                "slots": [
                    {
                        "role": "visual",
                        "x": 24,
                        "y": 80,
                        "width": 1100,
                        "height": 500,
                        "visual": {
                            "kind": "chart",
                            "visual": "treemap",
                            "palette": colours,
                            "objects": {},
                            "container": {},
                            "gradient": False,
                            "heatmap": False,
                            "databars": [],
                        },
                    }
                ]
            }
        },
    )
    model, bound = library_loading.load(catalog_root)
    fixed = deepcopy(bound.describe("treemap")["definition"])
    saved = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    model_path = catalog_content.preview_dir(catalog_root) / "model.yaml"
    model_bytes = model_path.read_bytes()
    queries, deployments = [], []

    def execute(workspace, identity, query):
        queries.append((workspace, identity, query))
        return [{"value": value} for value in ("Hardware", "Services", "Software")]

    def deploy(workspace, item_type, name, parts, existing):
        deployments.append((item_type, parts))
        return {"id": f"preview-{item_type}"}

    monkeypatch.chdir(catalog_root)
    monkeypatch.setattr(preview_deploy.fabric, "workspace_id", lambda workspace: "preview-workspace")
    monkeypatch.setattr(preview_deploy.fabric, "workspace_name", lambda workspace: "Preview")
    monkeypatch.setattr(preview_deploy.fabric, "find", lambda *args: None)
    monkeypatch.setattr(preview_deploy.fabric, "deploy", deploy)
    monkeypatch.setattr(preview_deploy.powerbi, "refresh", lambda *args: {"status": "Completed"})
    monkeypatch.setattr(preview_deploy.powerbi, "report_url", lambda *args: "preview-url")
    monkeypatch.setattr(preview_deploy.powerbi, "execute_dax", execute)

    app.main(["report-template", "preview", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["warnings"] == [] and result["url"] == "preview-url"
    assert queries == [
        (
            "preview-workspace",
            "preview-SemanticModel",
            "EVALUATE SELECTCOLUMNS(VALUES('Product'[Category]), \"value\", 'Product'[Category]) ORDER BY [value]",
        )
    ]
    report_parts = next(parts for item_type, parts in deployments if item_type == "Report")
    natives = [json.loads(base64.b64decode(part["payload"]))["visual"] for part in report_parts if part["path"].endswith("/visual.json")]
    treemaps = [visual for visual in natives if visual["visualType"] == "treemap"]
    assert treemaps
    fields = Fields(model)
    for visual in treemaps:
        state = visual["query"]["queryState"]
        assert set(state) == {"Group", "Details", "Values"}
        for name, role in bound.registry["treemap"]["roles"].items():
            if name in fixed:
                assert [item["field"] for item in state[role]["projections"]] == [fields.ref(value).field() for value in field_list(fixed[name])]
        entries = [entry for entry in visual["objects"]["dataPoint"] if entry.get("selector", {}).get("data")]
        assert [entry["selector"]["data"][0]["scopeId"]["Comparison"]["Right"]["Literal"]["Value"] for entry in entries] == [
            "'Hardware'",
            "'Services'",
            "'Software'",
        ]
        assert all(entry["selector"]["data"][0]["scopeId"]["Comparison"]["Left"] == fields.ref(fixed["group"]).field() for entry in entries)
        assert [entry["properties"]["fill"]["solid"]["color"]["expr"]["Literal"]["Value"] for entry in entries] == [
            "'#112233'",
            "'#AABBCC'",
            "'#112233'",
        ]
    assert bound.describe("treemap")["definition"] == fixed
    assert model_path.read_bytes() == model_bytes
    assert all(path.read_bytes() == contents for path, contents in saved.items())
