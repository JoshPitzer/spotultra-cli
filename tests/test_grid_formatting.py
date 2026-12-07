import copy
import json

import pytest
from pbip_test_support import published_tree

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer


def _build(project_dir, tmp_path, changes=None, heatmap=False, databars=False):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    if changes:
        settings.set_values(folder, changes)
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template["rules"])
    spec = {
        "name": "Shop Report",
        "pages": [
            {
                "name": "Overview",
                "visuals": [
                    {"table": "Segments", "values": "Customer[Segment], Revenue", **({"databars": True} if databars else {})},
                    {"matrix": "Segment totals", "rows": "Customer[Segment]", "values": "Revenue", **({"heatmap": True} if heatmap else {})},
                ],
            }
        ],
    }
    built = writer.write(spec, model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert template == before
    visuals = {}
    for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json"):
        visual = json.loads(path.read_text())["visual"]
        if visual["visualType"] in ("tableEx", "pivotTable"):
            visuals[visual["visualType"]] = visual
    return visuals, template


def _properties(visual, group):
    return next(entry["properties"] for entry in visual["objects"][group] if not entry.get("selector"))


def _literal(properties, key):
    return properties[key]["expr"]["Literal"]["Value"]


def _colour(properties, key):
    return properties[key]["solid"]["color"]["expr"]["Literal"]["Value"]


def _gradient(properties):
    return properties.get("backColor", {}).get("solid", {}).get("color", {}).get("expr", {}).get("FillRule")


@pytest.mark.parametrize(("colour", "size"), [("#254D68", 12), ("#8C4F28", 15)])
def test_table_and_matrix_share_catalog_grid_formatting_despite_divergent_matrix_theme(project_dir, tmp_path, colour, size):
    changes = {
        "theme": {"colors": {"accent_dark": colour}, "fonts": {"grid": size}},
        "power-bi-theme": {
            "visualStyles": {
                "pivotTable": {
                    "*": {
                        "columnHeaders": [
                            {"backColor": {"solid": {"color": "#101112"}}, "fontSize": 24, "fontFamily": "Arial, sans-serif"},
                        ]
                    }
                }
            }
        },
    }
    visuals, _ = _build(project_dir, tmp_path, changes)
    table, matrix = (visuals[kind] for kind in ("tableEx", "pivotTable"))
    table_header, matrix_header = (_properties(visual, "columnHeaders") for visual in (table, matrix))
    assert table_header == matrix_header
    assert _colour(table_header, "backColor") == f"'{colour}'"
    assert _colour(table_header, "fontColor") == "'#FFFFFF'"
    assert _literal(table_header, "fontSize") == f"{size}D"
    assert _properties(table, "values") == _properties(matrix, "values")
    assert _literal(_properties(table, "values"), "fontSize") == f"{size}D"
    assert _properties(table, "grid") == _properties(matrix, "grid")


def test_explicit_shared_grid_styles_override_catalog_base_for_both_visual_types(project_dir, tmp_path):
    changes = {
        "styles": {
            "grid": {
                "objects": {
                    "columnHeaders": [{"properties": {"backColor": {"solid": "#52683A"}, "fontFamily": "Georgia, serif", "fontSize": 14}}],
                    "values": [{"properties": {"fontFamily": "Arial, sans-serif", "fontSize": 13}}],
                    "grid": [{"properties": {"rowPadding": 7, "gridVertical": True}}],
                }
            }
        },
    }
    visuals, _ = _build(project_dir, tmp_path, changes)
    for visual in visuals.values():
        header, values, grid = (_properties(visual, group) for group in ("columnHeaders", "values", "grid"))
        assert _colour(header, "backColor") == "'#52683A'"
        assert _literal(header, "fontFamily") == "'Georgia, serif'" and _literal(header, "fontSize") == "14D"
        assert _literal(values, "fontFamily") == "'Arial, sans-serif'" and _literal(values, "fontSize") == "13D"
        assert _literal(grid, "rowPadding") == "7D" and _literal(grid, "gridVertical") == "true"


def test_heatmap_preserves_shared_grid_typography_with_legacy_font_overrides(project_dir, tmp_path):
    changes = {
        "theme": {"fonts": {"grid": 12}},
        "styles": {
            "grid": {"objects": {"values": [{"properties": {"fontFamily": "Georgia, serif", "fontSize": 14}}]}},
            "heatmap": {"objects": {"values": [{"properties": {"fontSize": 8, "fontFamily": "Arial, sans-serif", "bold": True}}]}},
        },
    }
    visuals, template = _build(project_dir, tmp_path, changes, heatmap=True)
    base = _properties(visuals["tableEx"], "values")
    matrix = visuals["pivotTable"]
    heat = next(entry for entry in matrix["objects"]["values"] if entry.get("selector", {}).get("metadata"))
    assert _literal(base, "fontSize") == _literal(heat["properties"], "fontSize") == "14D"
    assert _literal(base, "fontFamily") == _literal(heat["properties"], "fontFamily") == "'Georgia, serif'"
    assert heat["properties"].get("bold") == base.get("bold")
    assert heat["selector"]["metadata"] == f"{template['rules']['model']['measures_table']}.Revenue"
    assert _gradient(heat["properties"])["Input"]["Measure"]["Property"] == "Revenue"


def test_shared_grid_base_preserves_data_bars_heatmap_and_matrix_specific_theme(project_dir, tmp_path):
    changes = {
        "power-bi-theme": {
            "visualStyles": {
                "pivotTable": {
                    "*": {
                        "rowHeaders": [{"fontFamily": "Georgia, serif", "fontSize": 17, "stepped": False}],
                        "total": [{"fontSize": 18}],
                    }
                }
            }
        },
    }
    visuals, template = _build(project_dir, tmp_path, changes, heatmap=True, databars=True)
    table, matrix = (visuals[kind] for kind in ("tableEx", "pivotTable"))
    bars = table["objects"]["columnFormatting"]
    assert len(bars) == 1 and bars[0]["selector"]["metadata"] == f"{template['rules']['model']['measures_table']}.Revenue"
    assert "dataBars" in bars[0]["properties"]
    assert any(_gradient(entry["properties"]) for entry in matrix["objects"]["values"])
    assert "rowHeaders" not in matrix["objects"] and "total" not in matrix["objects"]
    native = template["power-bi-theme"]["visualStyles"]["pivotTable"]["*"]
    assert native["rowHeaders"] == [{"fontFamily": "Georgia, serif", "fontSize": 17, "stepped": False}]
    assert native["total"] == [{"fontSize": 18}]
