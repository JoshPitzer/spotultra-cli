import json
from copy import deepcopy

from conftest import WORKSPACE, drive

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report.fields import Fields, field_list
from spotultra.exchange import layout as exchange_layout


def test_prebound_treemap_preview_keeps_bindings_and_colours_actual_groups(catalog_root, tenant, capsys):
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
    queries = []

    def execute(query):
        queries.append(query)
        return [{"value": value} for value in ("Hardware", "Services", "Software")]

    tenant.query = execute
    code, result, _ = drive(["report-template", "preview", "--workspace", WORKSPACE], tenant, capsys)
    assert code == 0 and result["warnings"] == [] and result["url"] == tenant.report["webUrl"]
    assert [arguments for tool, arguments in tenant.calls if tool == "run_queries"] == [{"workspace": WORKSPACE, "item": result["model"]["id"]}]
    assert queries == ["EVALUATE SELECTCOLUMNS(VALUES('Product'[Category]), \"value\", 'Product'[Category]) ORDER BY [value]"]
    subject = exchange_layout.preview_subject(catalog_content.preview_dir(catalog_root) / preview_stored.WORK_DIR)
    report = next(exchange_layout.payload_root(subject).glob("*.Report"))
    natives = [json.loads(path.read_text())["visual"] for path in sorted(report.rglob("visual.json"))]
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
