import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

from spotultra.cli import app
from spotultra.cli import parser as cli_parser
from spotultra.commands.design.visuals.visual_catalog import command as visual_catalog
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.errors import ProjectError


def _hashes(folder):
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.rglob("*") if path.is_file()}


def _preview(root):
    return catalog_content.preview_dir(root)


def _authoring(root, native):
    index = root / catalog_layout.SETTINGS_DIR / catalog_layout.VISUAL_AUTHORING_FILE
    shared = yaml.safe_load(index.read_text())
    path = index.parent / shared["visuals"][native]
    return shared, path, yaml.safe_load(path.read_text())


def test_visual_catalog_cli_routes_actions_and_component_ids(monkeypatch, capsys):
    monkeypatch.setattr(visual_catalog, "run", lambda action=None, component=None, slot=None: {"action": action, "component": component, "slot": slot})
    app.main(["visual-catalog", "list", "--id", "column-month", "--json"])
    assert json.loads(capsys.readouterr().out) == {"action": "list", "component": "column-month", "slot": None}
    app.main(["visual-catalog", "list", "--id", "bar", "--slot", "legend", "--json"])
    assert json.loads(capsys.readouterr().out) == {"action": "list", "component": "bar", "slot": "legend"}
    assert cli_parser.build().parse_args(["visual-catalog"]).action is None
    assert cli_parser.build().parse_args(["visual-catalog", "install"]).action == "install"


def test_visual_catalog_list_and_check_use_only_installed_shared_data(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    before = _hashes(catalog_root)
    monkeypatch.setattr(catalog_packaged, "settings_source", lambda: pytest.fail("catalog inspection must not fall back to package defaults"))
    found = visual_catalog.run()
    checked = visual_catalog.run("check")
    assert checked["ok"] and found["visuals"] > 25
    assert found["model_name"] == yaml.safe_load((_preview(catalog_root) / "model.yaml").read_text())["name"]
    assert found["visual_ids"] and found["figure_ids"] and found["slicer_ids"]
    assert found["inventory_counts"]["total"] == len(found["inventory"]["visuals"])
    assert _hashes(catalog_root) == before


def test_visual_catalog_inspects_fixed_component_definition_without_repeating_inventory(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source = yaml.safe_load((_preview(catalog_root) / "visual-catalog.yaml").read_text())
    first = source["visuals"][0]
    found = visual_catalog.run("list", first["id"])
    assert found["selected"]["definition"] == first["definition"]
    assert found["selected"]["section"] == "visuals"
    assert "inventory" not in found and "visual_ids" not in found
    with pytest.raises(ProjectError, match=r"prebound|catalog"):
        visual_catalog.run("list", "missing-component")


def test_component_and_native_inventory_with_the_same_id(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    app.main(["visual-catalog", "list", "--id", "kpi", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["selected"]["section"] == "visuals"
    assert result["selected"]["definition"]["indicator"] == "Revenue"
    assert result["selected"]["definition"]["trend"] == "Date[Date]"
    assert result["selected"]["definition"]["goal"] == "Target"
    assert visual_catalog.run("list", "kpi", "indicator")["authoring"]["slot"]["id"] == "indicator"
    inventory = visual_catalog.run("list", "inventory:kpi")["selected"]
    assert inventory["section"] == "inventory" and inventory["status"] == "ready" and "kpi" in inventory["catalog_ids"]


def test_visual_catalog_discovers_shared_yaml_authoring_slots_and_typed_controls(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source, _, expected = _authoring(catalog_root, "clusteredBarChart")
    before = _hashes(catalog_root)
    found = visual_catalog.run("list", "bar")
    assert found["authoring"]["palette"] == expected["palette"]
    for name, slot in {**source["shared_slots"], **expected["slots"]}.items():
        assert found["authoring"]["slots"][name] == {"label": slot["label"], "target": slot["target"], "controls": len(slot["properties"])}
    assert "--slot" in found["authoring"]["next"]
    detail = visual_catalog.run("list", "bar", "legend")
    assert detail["authoring"] == {"slot": {"id": "legend", **expected["slots"]["legend"]}}
    assert detail["authoring"]["slot"]["properties"]["show"]["type"] == {"bool": True}
    assert detail["authoring"]["slot"]["properties"]["position"]["type"]["enumeration"]["allMembers"]
    shared = visual_catalog.run("list", "bar", "placement")
    assert shared["authoring"]["slot"] == {"id": "placement", **source["shared_slots"]["placement"]}
    assert _hashes(catalog_root) == before


def test_visual_catalog_uses_yaml_edits_without_python_changes_or_file_writes(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    visual_catalog.run("list", "bar", "legend")
    _, path, source = _authoring(catalog_root, "clusteredBarChart")
    legend = source["slots"]["legend"]
    legend["label"] = "Customized legend controls"
    legend["properties"]["position"]["label"] = "Legend placement"
    path.write_text(yaml.safe_dump(source, sort_keys=False))
    before = _hashes(catalog_root)
    detail = visual_catalog.run("list", "bar", "legend")
    assert detail["authoring"]["slot"] == {"id": "legend", **legend}
    assert visual_catalog.run("list", "bar")["authoring"]["slots"]["legend"]["label"] == legend["label"]
    assert visual_catalog.run("check")["ok"]
    assert _hashes(catalog_root) == before


@pytest.mark.parametrize(
    "action,component,slot,message",
    [
        ("list", "bar", "missing-slot", "no authoring slot"),
        ("list", None, "legend", "--slot requires"),
        ("check", "bar", "legend", "--slot requires"),
        ("install", "bar", "legend", "--slot requires"),
        ("preview", "bar", "legend", "--slot requires"),
    ],
)
def test_visual_catalog_refuses_invalid_slot_requests_without_writes(catalog_root, monkeypatch, action, component, slot, message):
    monkeypatch.chdir(catalog_root)
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match=message):
        visual_catalog.run(action, component, slot)
    assert _hashes(catalog_root) == before


@pytest.mark.parametrize("native", [None, "clusteredBarChart"])
def test_missing_authoring_definitions_require_explicit_install_and_preserve_templates(catalog_root, monkeypatch, native):
    monkeypatch.chdir(catalog_root)
    path = catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.VISUAL_AUTHORING_FILE
    if native:
        _, path, _ = _authoring(catalog_root, native)
    source = path.read_bytes()
    templates = _hashes(catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR)
    path.unlink()
    before = _hashes(catalog_root)
    with monkeypatch.context() as patcher:
        patcher.setattr(catalog_packaged, "settings_source", lambda: pytest.fail("reading authoring controls must not fall back to package data"))
        with pytest.raises(ProjectError, match="visual-catalog install"):
            visual_catalog.run("list", "bar")
        with pytest.raises(ProjectError, match="visual-catalog install"):
            visual_catalog.run("check")
    assert _hashes(catalog_root) == before
    installed = visual_catalog.run("install")
    assert installed["installed"] == [str(path.relative_to(catalog_root / catalog_layout.SETTINGS_DIR))]
    assert path.read_bytes() == source
    assert _hashes(catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR) == templates
    assert visual_catalog.run("list", "bar")["authoring"]["slots"]
    assert visual_catalog.run("check")["ok"]


def test_missing_prebound_catalog_is_an_actionable_setup_error(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    (_preview(catalog_root) / "visual-catalog.yaml").unlink()
    with pytest.raises(ProjectError, match="visual-catalog install"):
        visual_catalog.run("check")


def test_missing_model_rules_does_not_use_template_or_package_rules(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    path = _preview(catalog_root) / "visual-catalog.yaml"
    data = yaml.safe_load(path.read_text())
    data.pop("model_rules")
    path.write_text(yaml.safe_dump(data))
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match="model_rules"):
        visual_catalog.run("check")
    assert _hashes(catalog_root) == before


def test_catalog_install_updates_only_managed_shared_preview_files_and_is_idempotent(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    home = _preview(catalog_root)
    state = home / ".spotultra" / "state.json"
    build = home / ".spotultra" / "build" / "preserve.txt"
    stage = catalog_root / catalog_layout.SETTINGS_DIR / "_processing" / "_images" / "_stage" / "example" / "stage.json"
    raw = catalog_root / catalog_layout.SETTINGS_DIR / "_processing" / "_images" / "_raw" / "image.webp"
    for path, contents in ((state, '{"model_id":"same-model"}'), (build, "same build"), (stage, '{"reviewed":true}'), (raw, "same image")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    templates = _hashes(catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR)
    protected = {str(path): path.read_bytes() for path in (state, build, stage, raw, home / "stand-ins.yaml")}
    model_path = home / "model.yaml"
    prior_name = yaml.safe_load(model_path.read_text())["name"]
    model_path.write_text(model_path.read_text() + "\n# old managed preview copy\n")
    (home / "visual-catalog.yaml").write_text("obsolete shared library\n")
    (home / "report.yaml").write_text("obsolete default preview composition\n")
    first = visual_catalog.run("install")
    assert first["ok"] and {"model.yaml", "visual-catalog.yaml", "report.yaml"} <= set(first["installed"])
    assert (home / "report.yaml").read_bytes() == (catalog_packaged.settings_source() / "preview" / "report.yaml").read_bytes()
    assert yaml.safe_load(model_path.read_text())["name"] == prior_name == first["model_name"]
    assert all(Path(name).read_bytes() == content for name, content in protected.items())
    assert _hashes(catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR) == templates
    assert visual_catalog.run("install")["installed"] == []
    assert visual_catalog.run("check")["ok"]


def test_catalog_install_refuses_to_replace_the_shared_model_with_a_different_name(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    path = _preview(catalog_root) / "model.yaml"
    model = yaml.safe_load(path.read_text())
    model["name"] = "Existing shared model name"
    path.write_text(yaml.safe_dump(model, sort_keys=False))
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match=r"refuses to change.*model name"):
        visual_catalog.run("install")
    assert _hashes(catalog_root) == before


def test_visual_catalog_check_validates_default_composition_without_changing_files(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    path = _preview(catalog_root) / "report.yaml"
    report = yaml.safe_load(path.read_text())
    report["pages"][0]["visuals"][0] = {"catalog": "visuals:missing-component"}
    path.write_text(yaml.safe_dump(report))
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match=r"catalog|prebound"):
        visual_catalog.run("check")
    assert visual_catalog.run("list")["visual_ids"]
    assert _hashes(catalog_root) == before


def test_catalog_install_validates_composition_before_writing(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source = tmp_path / "settings"
    shutil.copytree(catalog_packaged.settings_source() / "preview", source / "preview")
    authoring = Path(catalog_layout.VISUAL_AUTHORING_FILE).parent
    shutil.copytree(catalog_packaged.settings_source() / authoring, source / authoring)
    path = source / "preview" / "report.yaml"
    report = yaml.safe_load(path.read_text())
    report["pages"][0]["figures"][0] = {"catalog": "figures:missing-component"}
    path.write_text(yaml.safe_dump(report))
    monkeypatch.setattr(catalog_packaged, "settings_source", lambda: source)
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match=r"catalog|prebound"):
        visual_catalog.run("install")
    assert _hashes(catalog_root) == before


def test_invalid_catalog_install_arguments_do_not_change_files(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match="--id"):
        visual_catalog.run("install", "table")
    assert _hashes(catalog_root) == before


def test_inventory_cannot_advertise_an_unbound_entry_as_ready(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    path = _preview(catalog_root) / "native-inventory.yaml"
    inventory = yaml.safe_load(path.read_text())
    record = next(record for record in inventory["visuals"] if record["status"] == "ready")
    record["catalog_ids"] = []
    path.write_text(yaml.safe_dump(inventory, sort_keys=False))
    before = _hashes(catalog_root)
    with pytest.raises(ProjectError, match="cannot be ready"):
        visual_catalog.run("check")
    assert _hashes(catalog_root) == before


def test_conditional_inventory_entries_are_visible_but_not_counted_as_ready(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    found = visual_catalog.run("list")
    records = found["inventory"]["visuals"]
    assert found["inventory_counts"]["ready"] == sum(record["status"] == "ready" for record in records)
    assert found["inventory_counts"]["conditional"] == sum(record["status"] == "conditional" for record in records)
    assert found["inventory_counts"]["conditional"] > 0
    assert all("definition" not in entry for entry in found["components"])


def test_native_inventory_identifier_exposes_prerequisites_even_without_ready_recipe(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    result = visual_catalog.run("list", "aiNarratives")
    assert result["selected"]["native"] == "aiNarratives"
    assert result["selected"]["status"] == "conditional"
    assert result["selected"]["section"] == "inventory"


def test_inspecting_a_chart_offers_feature_specific_evidence_and_only_supported_controls(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    combo = visual_catalog.run("list", "combo")["authoring"]
    donut = visual_catalog.run("list", "donut")["authoring"]
    line = next(item for item in combo["observations"] if "lineStyles" in item["appearance_controls"])
    assert "dashed" in {o["value"] for o in line["appearance_controls"]["lineStyles"]["lineStyle"]["enumeration"]["allMembers"]}
    assert "showMarker" in line["appearance_controls"]["lineStyles"]
    ring = next(item for item in donut["observations"] if "slices" in item["appearance_controls"])
    assert "innerRadiusRatio" in ring["appearance_controls"]["slices"] and "labelStyle" in ring["appearance_controls"]["labels"]
    assert all("lineStyles" not in o["appearance_controls"] for o in donut["observations"])
    variants = visual_catalog.run("list", "bar")["authoring"]["preview_variants"]
    assert any(v["id"] == "bar_series" and v["bindings"]["Series"] for v in variants)


def test_staging_vocabulary_id_with_only_variant_recipes_is_inspectable(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    table = visual_catalog.run("list", "table")
    assert table["selected"]["section"] == "vocabulary" and table["selected"]["native"] == "tableEx"
    assert any("Values" in variant["bindings"] for variant in table["authoring"]["preview_variants"])
