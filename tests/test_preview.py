import json
import re
from pathlib import Path

import pytest
import yaml
from conftest import BOUND_MODEL, TENANT, WORKSPACE, drive, prebound_catalog, preview_model

from spotultra.cli import parser as cli_parser
from spotultra.commands.design.templates import report_template
from spotultra.commands.design.templates.library import appearance as library_appearance
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import slots
from spotultra.core.report.fields import Fields
from spotultra.errors import ProjectError
from spotultra.exchange import layout as exchange_layout

PREVIEW_DIR = "preview"
UNSHOWN_KINDS = {"azure_map"}
MODEL_NAME = "SpotUltra Template Preview Semantic Model"
FOREIGN_MODEL = "00000000-0000-4000-8000-0000000000d1"
FOREIGN_REPORT = "00000000-0000-4000-8000-0000000000d2"
OTHER_WORKSPACE = "00000000-0000-4000-8000-0000000000a2"


def _preview(root: Path) -> Path:
    return root / catalog_layout.SETTINGS_DIR / PREVIEW_DIR


def _subject(root: Path) -> exchange_layout.Subject:
    return exchange_layout.preview_subject(_preview(root) / preview_stored.WORK_DIR)


def _sent(root: Path) -> Path:
    return next(exchange_layout.payload_root(_subject(root)).glob("*.Report"))


def _theme_name(folder: Path) -> str:
    return next(folder.rglob("RegisteredResources/*.json")).stem


def _visuals(folder: Path) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted(folder.rglob("visual.json"))]


def _steps(tenant) -> list[tuple[str, str | None]]:
    return [(tool, arguments.get("type")) for tool, arguments in tenant.calls]


def _preview_run(tenant, capsys, *words: str, workspace: str | None = WORKSPACE):
    return drive(["report-template", "preview", *words, *(["--workspace", workspace] if workspace else [])], tenant, capsys)


def _run_id(root: Path) -> str:
    return json.loads(exchange_layout.run_file(_subject(root)).read_text())[exchange_layout.names()["run"]["run_id"]]


def _kinds_used(spec: dict, visuals: dict) -> set[str]:
    used: set[str] = set()

    def walk(holder):
        for visual in (holder or {}).get("visuals") or []:
            used.update(visuals[k]["visual"] for k in visual if k in visuals)

    for page in spec["pages"]:
        walk(page)
        walk(page.get("tooltip"))
        for view in page.get("views") or []:
            walk(view)
    return used


def test_init_installs_the_shared_model_and_complete_prebound_catalog(catalog_root):
    shipped = catalog_packaged.settings_source() / PREVIEW_DIR
    written = _preview(catalog_root)
    expected = {str(path.relative_to(shipped)): path.read_bytes() for path in shipped.rglob("*") if path.is_file()}
    actual = {str(path.relative_to(written)): path.read_bytes() for path in written.rglob("*") if path.is_file()}
    assert actual == expected
    assert {"model.yaml", "visual-catalog.yaml", "native-inventory.yaml", "native-extensions.yaml"} <= set(actual)
    assert any(name.startswith("assets/") for name in actual)


def _stand_in_pool():
    return {
        "name": "Preview",
        "pages": [{"name": "First"}, {"name": "Second"}],
        "slicers": ['Customer[Segment] dropdown "Segment"', 'Order[Id] dropdown "Order"'],
        "figures": ["Revenue"],
        "visuals": [
            {"bar": "Revenue", "category": "Customer[Segment]", "values": "Revenue"},
            {"table": "Orders", "values": "Revenue"},
            {"matrix": "Revenue", "rows": "Customer[Segment]", "values": "Revenue"},
        ],
    }


def test_preview_selects_the_literal_prebound_date_slicer():
    model, bound = prebound_catalog()
    template = catalog_packaged.shipped_report_template()
    held = slots.read(
        [
            {"role": "slicer", "x": 24, "y": index * 100, "width": 300, "height": 80, "slicer": chosen}
            for index, chosen in enumerate([{}, {}, {}, {}, {"mode": "between", "field_type": "date"}])
        ]
    )
    spec = preview_assembly.composed(_stand_in_pool(), held, bound, template["rules"], bound.registry)
    fixed = bound.describe("slicer_between_date")["definition"]
    expected = fixed.replace(" between", "", 1)
    assert all(len(page["slicers"]) == 5 and page["slicers"][-1] == expected for page in spec["pages"])
    assert Fields(model).ref(expected.split("]", 1)[0] + "]").type == "dateTime"


def test_preview_requires_the_installed_prebound_catalog_instead_of_planning_new_bindings():
    held = slots.read([{"role": "slicer", "x": 24, "y": 0, "width": 300, "height": 80, "slicer": {"mode": "between", "field_type": "date"}}])
    with pytest.raises(ProjectError, match="prebound visual catalog"):
        preview_assembly.composed(_stand_in_pool(), held, preview_model())


def test_preview_places_grid_and_chart_stand_ins_in_their_reviewed_families():
    template = catalog_packaged.shipped_report_template()
    held = slots.read(
        [
            {"role": "visual", "x": 24, "y": index * 200, "width": 600, "height": 180, "visual": chosen}
            for index, chosen in enumerate(
                [{"kind": "grid", "visual": "matrix", "heatmap": True}, {"kind": "chart", "visual": "bar"}, {"kind": "grid", "visual": "table"}]
            )
        ]
    )
    _, bound = prebound_catalog()
    spec = preview_assembly.composed(_stand_in_pool(), held, bound, template["rules"], bound.registry)

    for page in spec["pages"]:
        assert "matrix" in page["visuals"][0]
        assert "bar" in page["visuals"][1]
        assert "table" in page["visuals"][2]


def test_preview_copies_a_predefined_visual_even_when_presentation_has_no_visual_bindings():
    pool = {"name": "Preview", "pages": [{"name": "Overview"}]}
    held = slots.read([{"role": "visual", "x": 24, "y": 0, "width": 600, "height": 180, "visual": {"kind": "grid", "visual": "table"}}])
    _, bound = prebound_catalog()
    spec = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)
    definition = spec["pages"][0]["visuals"][0]
    fixed = [bound.describe(identity)["definition"] for identity in bound.summary()["visual_ids"]]
    assert definition in fixed


def test_preview_avoids_pie_stand_ins_for_cartesian_label_placements():
    pool = _stand_in_pool()
    pool["visuals"].insert(0, {"donut": "Categories", "category": "Customer[Segment]", "values": "Revenue"})
    held = slots.read(
        [
            {
                "role": "visual",
                "x": 24,
                "y": 0,
                "width": 600,
                "height": 180,
                "visual": {"kind": "chart", "visual": "bar", "objects": {"labels": [{"properties": {"labelPosition": "Under"}}]}},
            }
        ]
    )
    _, bound = prebound_catalog()
    spec = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)

    assert all("bar" in page["visuals"][0] for page in spec["pages"])


def test_the_preview_model_has_no_source_and_builds_with_every_measure_kind(catalog_root, tmp_path):
    rules = catalog_content.report_template(catalog_root)["rules"]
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


def test_preview_deploys_the_model_once_and_the_report_with_the_named_template(catalog_root, tenant, capsys):
    code, first, _ = _preview_run(tenant, capsys)
    assert code == 0
    assert _steps(tenant) == [("deploy_item", "SemanticModel"), ("refresh_model", None), ("read_workspace", None), ("deploy_item", "Report")]
    model_id, report_id = tenant.items[MODEL_NAME], first["report"]["id"]
    assert tenant.calls[1][1] == {"workspace": WORKSPACE, "item": model_id}
    assert first["model"] == {"name": MODEL_NAME, "id": model_id, "refreshed": True}
    stand_ins = yaml.safe_load((_preview(catalog_root) / "stand-ins.yaml").read_text())
    places = catalog_content.report_template(catalog_root)["layout"]["slots"]
    assert first["report"]["name"] == "SpotUltra Template Preview Report" and first["report"]["pages"] == len(stand_ins["pages"])
    assert first["report"]["visuals"] == len(stand_ins["pages"]) * len(places)
    assert first["url"] == tenant.report["webUrl"] and first["workspace_id"] == WORKSPACE and first["warnings"] == []
    assert first["tenant_id"] == TENANT and report_id == tenant.items["SpotUltra Template Preview Report"]
    assert first["report_template"] == catalog_records.report_template_dir(catalog_root).name and first["name"] == catalog_layout.DEFAULT_TEMPLATE
    assert "report-template compare" in first["next"] and "--example <reviewed-example-id>" in first["next"]
    assert _theme_name(_sent(catalog_root)) == "SpotUltra"
    emitted = {native["visual"]["visualType"] for native in _visuals(_sent(catalog_root))}
    assert {"textbox", "slicer", "advancedSlicerVisual", "cardVisual", "clusteredColumnChart", "clusteredBarChart", "donutChart", "lineChart"} == emitted
    recorded = json.loads((_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).read_text())["tenants"][TENANT]
    assert recorded["model_id"] == model_id and recorded["report_id"] == report_id and recorded["workspace_id"] == WORKSPACE
    assert recorded["report_template"] == first["report_template"] and len(recorded["model_sha256"]) == 64
    assert not (catalog_root / catalog_layout.INVENTORY_FILE).read_text().count("Preview")
    house = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["theme.name=House", 'theme.data_colors=["#102030", "#405060"]', "rules.card_zero.suffix= (zero)"])
    tenant.calls.clear()
    code, second, _ = _preview_run(tenant, capsys, "house", workspace=None)
    assert code == 0 and _steps(tenant) == [("read_workspace", None), ("deploy_item", "Report")]
    assert tenant.calls[1][1] == {"workspace": WORKSPACE, "type": "Report", "item": report_id}
    assert second["model"] == {"name": MODEL_NAME, "id": model_id, "unchanged": True}
    assert second["report_template"] == house["report_template"] and second["name"] == "House" and second["url"] == tenant.report["webUrl"]
    assert second["report"]["id"] == report_id
    assert _theme_name(_sent(catalog_root)) == "House"
    emitted = [native["visual"] for native in _visuals(_sent(catalog_root))]
    assert any(
        visual["visualType"] == "cardVisual"
        and any(
            projection["field"].get("Measure", {}).get("Property") == "Orders (card)"
            for role in visual.get("query", {}).get("queryState", {}).values()
            for projection in role["projections"]
        )
        for visual in emitted
    )
    recorded = json.loads((_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).read_text())["tenants"][TENANT]
    assert recorded["report_template"] == house["report_template"] and recorded["model_id"] == model_id


def test_preview_changes_foreign_items_only_with_approval_refuses_a_failed_refresh_and_moves_with_the_workspace(catalog_root, tenant, capsys):
    code, _, err = _preview_run(tenant, capsys, "--replace", f"model={FOREIGN_MODEL}")
    assert code == 2 and "did not author" in err and FOREIGN_MODEL in err
    assert tenant.calls == [] and not (_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).exists()
    code, replaced, _ = _preview_run(tenant, capsys, "--replace", f"model={FOREIGN_MODEL}", "--approved-by-user", "--authorized-by-user")
    assert code == 0 and replaced["model"]["id"] == FOREIGN_MODEL and replaced["model"]["refreshed"] is True
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel", "item": FOREIGN_MODEL})
    tenant.calls.clear()
    words = ["report-template", "preview", "--replace", f"report={FOREIGN_REPORT}"]
    code, _, err = drive(words, tenant, capsys)
    assert code == 2 and "did not author" in err and FOREIGN_REPORT in err
    assert _steps(tenant) == [("read_workspace", None)]
    code, approved, _ = drive([*words, "--run-id", _run_id(catalog_root), "--approved-by-user"], tenant, capsys)
    assert code == 0 and approved["report"]["id"] == FOREIGN_REPORT and approved["model"]["unchanged"] is True
    assert tenant.calls[-1] == ("deploy_item", {"workspace": WORKSPACE, "type": "Report", "item": FOREIGN_REPORT})
    tenant.calls.clear()
    code, elsewhere, _ = _preview_run(tenant, capsys, workspace=OTHER_WORKSPACE)
    assert (
        code == 0
        and elsewhere["workspace_id"] == OTHER_WORKSPACE
        and tenant.calls
        == [
            ("deploy_item", {"workspace": OTHER_WORKSPACE, "type": "SemanticModel"}),
            ("refresh_model", {"workspace": OTHER_WORKSPACE, "item": elsewhere["model"]["id"]}),
            ("read_workspace", {"workspace": OTHER_WORKSPACE}),
            ("deploy_item", {"workspace": OTHER_WORKSPACE, "type": "Report"}),
        ]
    )
    tenant.refresh_status, tenant.refresh_error = "Failed", "boom"
    (_preview(catalog_root) / "model.yaml").write_text((_preview(catalog_root) / "model.yaml").read_text().replace("Six products", "Six wares"))
    code, _, err = _preview_run(tenant, capsys, workspace=OTHER_WORKSPACE)
    assert code == 2 and "the preview model did not refresh (Failed): boom" in err
    tenant.refresh_status, tenant.refresh_error = "Completed", None
    (_preview(catalog_root) / "stand-ins.yaml").unlink()
    code, _, err = _preview_run(tenant, capsys, workspace=None)
    assert code == 2 and re.search(r"stand-ins\.yaml is missing: `spotultra catalog init` writes the template preview", err)


def test_preview_refuses_a_template_that_does_not_validate(catalog_root, tenant, capsys):
    folder = catalog_records.report_template_dir(catalog_root)
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    del rules["limits"]["views"]
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    code, _, err = _preview_run(tenant, capsys)
    assert code == 2 and re.search(r"rules\.yaml: `limits\.views` is missing", err)
    assert tenant.calls == []


def test_first_preview_refresh_can_resume_without_redeploying_the_owned_model(catalog_root, tenant, capsys):
    home = _preview(catalog_root)
    tenant.refresh_status = "Failed"
    code, _, err = _preview_run(tenant, capsys)
    assert code == 2 and "did not refresh" in err
    pending = preview_stored.read(home)
    model_id = tenant.items[MODEL_NAME]
    assert pending["model_id"] == model_id and pending["workspace_id"] == WORKSPACE
    assert "model_sha256" not in pending and "report_id" not in pending
    tenant.refresh_status = "Completed"
    tenant.calls.clear()
    code, result, _ = _preview_run(tenant, capsys, workspace=None)
    assert code == 0 and tenant.calls[0] == ("refresh_model", {"workspace": WORKSPACE, "item": model_id})
    assert _steps(tenant) == [("refresh_model", None), ("read_workspace", None), ("deploy_item", "Report")]
    assert result["model"]["refreshed"] is True
    ready = preview_stored.read(home)
    assert ready["model_sha256"] == pending["model_pending_sha256"] and "model_pending_sha256" not in ready


def test_preview_refuses_a_redirected_work_directory_before_build_or_deployment(catalog_root, tenant, capsys, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (_preview(catalog_root) / preview_stored.WORK_DIR).symlink_to(outside, target_is_directory=True)
    code, _, err = _preview_run(tenant, capsys)
    assert code == 2 and "preview build directory" in err
    assert list(outside.iterdir()) == [] and tenant.calls == []


@pytest.mark.parametrize("failure", ["refresh_failed", "deploy_response_lost"])
def test_reverting_a_failed_update_redeploys_the_previous_definition(catalog_root, tenant, capsys, monkeypatch, failure):
    home = _preview(catalog_root)
    code, first, _ = _preview_run(tenant, capsys)
    ready = preview_stored.read(home)
    path = home / "model.yaml"
    original = path.read_text()
    path.write_text(original.replace("Six products", "Six wares"))
    serve = tenant.serve

    def interrupted(needs):
        run_id = serve(needs)
        outcome_file = exchange_layout.outcome_file(_subject(catalog_root))
        outcome = json.loads(outcome_file.read_text())
        for entry in outcome["steps"].values():
            if entry["status"] == "failed":
                entry["status"] = "uncertain"
        outcome_file.write_text(json.dumps(outcome))
        return run_id

    with monkeypatch.context() as patch:
        if failure == "deploy_response_lost":
            tenant.failures["deploy_item"] = {"code": "outcome_uncertain", "message": "connection lost during deploy"}
            patch.setattr(tenant, "serve", interrupted)
        tenant.refresh_status = "Failed"
        code, _, err = _preview_run(tenant, capsys, workspace=None)
        assert code == 2 and re.search(r"connection lost|did not refresh", err)
    tenant.failures.clear()
    pending = preview_stored.read(home)
    assert "model_sha256" not in pending
    assert ("model_pending_sha256" in pending) == (failure == "refresh_failed")
    assert pending.get("model_pending_sha256") != ready["model_sha256"]
    assert pending["report_id"] == first["report"]["id"]
    path.write_text(original)
    tenant.refresh_status = "Completed"
    tenant.calls.clear()
    code, _, _ = _preview_run(tenant, capsys, workspace=None)
    assert code == 0 and tenant.calls == [
        ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel", "item": first["model"]["id"]}),
        ("refresh_model", {"workspace": WORKSPACE, "item": first["model"]["id"]}),
        ("read_workspace", {"workspace": WORKSPACE}),
        ("deploy_item", {"workspace": WORKSPACE, "type": "Report", "item": first["report"]["id"]}),
    ]
    assert preview_stored.read(home)["model_sha256"] == ready["model_sha256"]


def test_cli_parses_preview():
    args = cli_parser.build().parse_args(["report-template", "preview", "House", "--workspace", WORKSPACE, "--replace", f"model={BOUND_MODEL}"])
    assert (args.action, args.report_template, args.workspace, args.replace) == ("preview", "House", WORKSPACE, [f"model={BOUND_MODEL}"])
    assert cli_parser.build().parse_args(["report-template", "preview"]).workspace is None
    assert cli_parser.build().parse_args(["report-template", "asset", "House", "--replace"]).replace == [True]


def test_preview_preserves_each_native_chart_identity_across_pages():
    pool = _stand_in_pool()
    pool["visuals"] += [
        {"column": "Columns", "category": "Customer[Segment]", "values": "Revenue"},
        {"donut": "Slices", "category": "Customer[Segment]", "values": "Revenue"},
        {"line": "Trend", "category": "Customer[Segment]", "values": "Revenue"},
    ]
    held = slots.read(
        [
            {"role": "visual", "x": 0, "y": index * 100, "width": 200, "height": 100, "visual": {"kind": "chart", "visual": name}}
            for index, name in enumerate(["column", "donut", "donut"])
        ]
    )
    _, bound = prebound_catalog()
    spec = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)
    for page in spec["pages"]:
        assert [next(iter(item)) for item in page["visuals"]] == ["column", "donut", "donut"]


def test_preview_uses_the_exact_prebound_native_visual_definition():
    held = slots.read([{"role": "visual", "x": 0, "y": 0, "width": 200, "height": 100, "visual": {"kind": "chart", "visual": "donut"}}])
    _, bound = prebound_catalog()
    pool = {"name": "Preview", "pages": [{"name": "Overview"}], "visuals": [{"donut": "Wrong fields", "values": "Missing"}]}
    fixed = bound.describe("donut")["definition"]
    spec = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)
    assert spec["pages"][0]["visuals"][0] == fixed
    assert bound.describe("donut")["definition"] == fixed


def test_preview_selects_literal_table_bindings_and_maps_appearance_without_rebinding_fields():
    model, bound = prebound_catalog()
    fields = Fields(model)
    chosen = {"kind": "grid", "visual": "table", "databars": [{"index": index} for index in [1, 2, 3]]}
    held = slots.read([{"role": "visual", "x": 0, "y": 0, "width": 200, "height": 100, "visual": chosen}])
    pool = {"name": "Preview", "pages": [{"name": "Overview"}], "visuals": [{"table": "Ignored", "values": ["Missing[Field]"]}]}
    fixed = [bound.describe(identity)["definition"] for identity in bound.summary()["visual_ids"]]
    spec = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)
    definition = spec["pages"][0]["visuals"][0]
    assert definition in fixed
    assert all(fields.ref(definition["values"][index]).type in ("int64", "double", "decimal") for index in [1, 2, 3])
    chosen["databars"] = [{"index": index} for index in [0, 3, 99]]
    original = json.loads(json.dumps(chosen))
    definition = preview_assembly.composed(pool, held, bound, bound.model_rules, bound.registry)["pages"][0]["visuals"][0]
    assert definition in fixed
    normalized = library_appearance.normalized_style(bound, chosen, definition, bound.registry)
    assert [item["index"] for item in chosen["databars"]] == [0, 3, 99]
    assert len(normalized["databars"]) == len(chosen["databars"])
    assert all(fields.ref(definition["values"][item["index"]]).type in ("int64", "double", "decimal") for item in normalized["databars"])
    assert "Missing" not in json.dumps(definition)
    assert chosen == original
    assert [bound.describe(identity)["definition"] for identity in bound.summary()["visual_ids"]] == fixed


def test_preview_fills_all_cards_and_filters_with_literal_catalog_definitions():
    model, bound = prebound_catalog()
    held = slots.read([{"role": role, "x": 0, "y": index * 10, "width": 100, "height": 100} for role in ("figure", "slicer") for index in range(20)])
    spec = preview_assembly.composed({"name": "Preview", "pages": [{"name": "Overview"}]}, held, bound, bound.model_rules, bound.registry)
    page = spec["pages"][0]
    assert len(page["figures"]) == len(page["slicers"]) == 20
    figures = [bound.describe(identity)["definition"] for identity in bound.summary()["figure_ids"]]
    slicers = [bound.describe(identity) for identity in bound.summary()["slicer_ids"]]
    expected_slicers = [entry["definition"].replace(" " + entry["mode"], "", 1) for entry in slicers]
    assert all(value in figures for value in page["figures"])
    assert all(value in expected_slicers for value in page["slicers"])
    assert model.name == bound.summary()["model_name"]


def test_preview_deploys_staged_numeric_columns_using_the_same_synthetic_model(catalog_root, tenant, capsys):
    colour = "#33AADD"
    style = {
        "kind": "grid",
        "visual": "table",
        "palette": [],
        "objects": {},
        "container": {},
        "gradient": False,
        "heatmap": False,
        "databars": [
            {"index": index, "type": "number", "positive": colour, "negative": None, "axis": None, "hide_text": False, "reverse": False} for index in [1, 2, 3]
        ],
    }
    settings.set_values(
        catalog_records.report_template_dir(catalog_root),
        {"layout": {"slots": [{"role": "visual", "x": 24, "y": 100, "width": 1000, "height": 300, "visual": style}]}},
    )
    model_bytes = (_preview(catalog_root) / "model.yaml").read_bytes()
    (_preview(catalog_root) / "stand-ins.yaml").write_text("name: Preview\npages:\n  - name: Overview\n")
    code, result, _ = _preview_run(tenant, capsys)
    assert code == 0 and result["report"]["visuals"] == 1
    assert (_preview(catalog_root) / "model.yaml").read_bytes() == model_bytes
    native = _visuals(_sent(catalog_root))[0]
    values = native["visual"]["query"]["queryState"]["Values"]["projections"]
    bars = [item for item in native["visual"]["objects"]["columnFormatting"] if "dataBars" in item.get("properties", {})]
    assert {item["selector"]["metadata"] for item in bars} == {values[index]["queryRef"] for index in [1, 2, 3]}
    assert _steps(tenant).count(("deploy_item", "SemanticModel")) == 1


def test_preview_creates_enough_pages_for_every_navigation_slot_without_copying_report_bindings():
    model, bound = prebound_catalog()
    held = slots.read(
        [{"role": "navigation", "x": index * 100, "y": 0, "width": 90, "height": 40} for index in range(5)]
        + [{"role": "subtitle", "x": 0, "y": 50, "width": 500, "height": 30}]
    )
    pool = {"name": "Preview", "pages": [{"name": "Overview", "hidden": True, "filters": ["Missing[Field] = absent"]}]}
    spec = preview_assembly.composed(pool, held, bound)
    assert len(spec["pages"]) == 5
    assert len({page["name"] for page in spec["pages"]}) == 5
    assert all(page["subtitle"] == model.name for page in spec["pages"])
    assert all("filters" not in page and "hidden" not in page for page in spec["pages"])
