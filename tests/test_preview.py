import json
from pathlib import Path

import yaml

from spotultra.core import catalog, settings
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import writer

PREVIEW_DIR = "preview"
UNSHOWN_KINDS = {"azure_map"}


def _preview(root: Path) -> Path:
    return root / catalog.SETTINGS_DIR / PREVIEW_DIR


def _kinds_used(spec: dict, visuals: dict) -> set[str]:
    used: set[str] = set()

    def walk(rows):
        for row in rows or []:
            for visual in row.get("visuals") or []:
                used.update(k for k in visual if k in visuals)

    for page in spec["pages"]:
        walk(page.get("rows"))
        walk(page.get("tooltip"))
        for view in page.get("views") or []:
            walk(view.get("rows"))
    return used


def test_init_writes_the_preview_model_and_report_from_the_package(catalog_root):
    shipped = catalog.settings_source() / PREVIEW_DIR
    written = _preview(catalog_root)
    assert sorted(p.name for p in written.iterdir()) == ["model.yaml", "report.yaml"]
    for name in ("model.yaml", "report.yaml"):
        assert (written / name).read_text() == (shipped / name).read_text()


def test_the_preview_model_has_no_source_and_builds_with_every_measure_kind(catalog_root, tmp_path):
    rules = catalog.report_template(catalog_root)["rules"]
    model, warnings = model_spec.load(_preview(catalog_root) / "model.yaml", rules=rules)
    assert warnings == []
    raw = yaml.safe_load((_preview(catalog_root) / "model.yaml").read_text())
    assert all("m" in table and "source" not in table for table in raw["tables"].values())
    assert "Source" not in (raw.get("expressions") or {})
    names = {m.name for t in model.tables for m in t.measures}
    assert {"Revenue", "Margin %", "Orders", "Orders (card)", "Revenue Prior Year", "Revenue vs Prior Year", "Data As-Of Label", "Headline"} <= names
    folder = tmdl.write(model, tmp_path / "model")
    assert (folder / "definition" / "tables" / "Sales.tmdl").is_file()
    assert "Source" not in (folder / "definition" / "tables" / "Sales.tmdl").read_text().split("partition")[1].split("source")[0]


def test_the_preview_report_shows_every_visual_kind_and_follows_the_template(catalog_root, tmp_path):
    template = catalog.report_template(catalog_root)
    model, _ = model_spec.load(_preview(catalog_root) / "model.yaml", rules=template["rules"])
    spec = writer.load(_preview(catalog_root) / "report.yaml")
    assert set(template["visuals"]) - UNSHOWN_KINDS <= _kinds_used(spec, template["visuals"])
    assert spec["banner"] and any(page.get("headline") for page in spec["pages"]) and any(page.get("tooltip") for page in spec["pages"])
    assert (
        any(page.get("views") for page in spec["pages"])
        and any(page.get("open") for page in spec["pages"])
        and any(page.get("drillthrough") for page in spec["pages"])
    )
    rows = [row for page in spec["pages"] for row in page["rows"]]
    assert any("strip" in row for row in rows) and any("slicers" in row for row in rows)
    visuals = [v for row in rows for v in row.get("visuals") or []]
    assert any(v.get("databars") for v in visuals) and any(v.get("heatmap") for v in visuals) and any("text" in v for v in visuals)
    assert any(v.get("reference") for v in visuals) and any(v.get("subtitle") for v in visuals) and any(v.get("top") for v in visuals)
    modes = {word for row in rows for s in row.get("slicers") or [] for word in s.split() if word in template["rules"]["slicers"]["modes"]}
    assert modes == set(template["rules"]["slicers"]["modes"])
    built = writer.write(spec, model, tmp_path / "default", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert built["warnings"] == [] and built["pages"] == len(spec["pages"]) + 1 and built["visuals"] > 60
    theme_file = built["folder"] / "StaticResources" / "RegisteredResources" / f"{template['theme']['name']}.json"
    assert json.loads(theme_file.read_text())["dataColors"] == template["theme"]["data_colors"]
    settings.set_values(
        catalog.report_template_dir(catalog_root),
        {
            "theme": {"name": "House", "data_colors": ["#102030", "#405060"], "colors": {"accent": "#102030"}, "layout": {"columns": 4}},
            "rules": {"labels": {"default": False}},
        },
    )
    changed = catalog.report_template(catalog_root)
    rebuilt = writer.write(spec, model, tmp_path / "house", changed, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert rebuilt["warnings"] == [] and rebuilt["visuals"] == built["visuals"]
    house = json.loads((rebuilt["folder"] / "StaticResources" / "RegisteredResources" / "House.json").read_text())
    assert house["dataColors"] == ["#102030", "#405060"] and not theme_file.with_name("House.json").exists()
