import json

import yaml
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra import config
from spotultra.core import library, project, settings
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer


def test_new_visual_type_is_data_only(project_dir, report_dir, tmp_path):
    visuals = {
        **settings.report_template(catalog_roots.catalog_root())["visuals"],
        "ribbon": {"visual": "ribbonChart", "style": "chart", "roles": {"category": "Category", "values": "Y", "series": "Series"}},
    }
    report = yaml.safe_load((report_dir / "report.yaml").read_text())
    report["pages"][0]["visuals"].append({"ribbon": "Ranked", "category": "Customer[Segment]", "values": "Revenue"})
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    result = writer.write(
        report, model, tmp_path / "out", {**settings.report_template(catalog_roots.catalog_root()), "visuals": visuals}, "powerbi://example/ws"
    )
    types = [json.loads(p.read_text())["visual"]["visualType"] for p in published_tree(result["folder"], tmp_path / "tree").rglob("visual.json")]
    assert "ribbonChart" in types


def test_new_source_and_settings_are_data_only(project_dir, tmp_path, monkeypatch):
    root = tmp_path / "data"
    (root / "library" / "sources").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "config" / "settings.yaml").write_text("cloud: {fabric_api: https://fabric.example}\n")
    (root / "library" / "sources" / "rest.yaml").write_text(
        "parameters: {Base: {}}\nsource_m: Json.Document(Web.Contents(Base))\nlist_m: Source[tables]\ntable_m: 'Record.Field(Source, \"{{Name}}\")'\n"
    )
    monkeypatch.setenv("SPOTULTRA_DATA_ROOT", str(root))
    config.clear()
    library.sources.cache_clear()
    try:
        assert config.get("cloud", "fabric_api") == "https://fabric.example"
        source = project.resolve_source(
            project.Project(project_dir, "P", "W", {"template": "rest", "params": {"Base": "https://api.example"}}), templates=library.sources()
        )
        assert source["expressions"]["Source"] == "Json.Document(Web.Contents(Base))"
        assert source["expressions"]["Base"].startswith('"https://api.example" meta')
    finally:
        config.clear()
        library.sources.cache_clear()


def test_card_and_grid_rules_are_data_only(project_dir, report_dir, tmp_path):
    rules = {"card_zero": {"suffix": " zero", "functions": ["sum"]}, "grid_cost": {"style": "grid", "min_columns": 2, "min_tables": 1}}
    model, _ = model_spec.load(project_dir / "model.yaml", rules={**template_rules(), **rules})
    assert [m.name for m in model.table("_Measures").measures] == ["Revenue", "Orders", "Revenue zero"]
    report = yaml.safe_load((report_dir / "report.yaml").read_text())
    report["pages"][0]["visuals"].append({"table": "Two columns", "values": "Order[Id], Order[Amount]"})
    template = settings.report_template(catalog_roots.catalog_root())
    template["rules"].update(rules)
    result = writer.write(report, model, tmp_path / "out", template, "powerbi://example/ws")
    assert [w[: len("table 'Two columns': 2 columns from 1 tables")] for w in result["warnings"]] == ["table 'Two columns': 2 columns from 1 tables"]
    cards = [json.loads(p.read_text()) for p in published_tree(result["folder"], tmp_path / "tree").rglob("visual.json")]
    bound = {
        c["visual"]["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"] for c in cards if c["visual"]["visualType"] == "cardVisual"
    }
    assert bound == {"Revenue zero", "Orders"}
