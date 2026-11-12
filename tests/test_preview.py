import base64
import json
from pathlib import Path

import pytest
import yaml
from conftest import prebound_catalog, preview_model

from spotultra.cli import parser as cli_parser
from spotultra.commands.design.templates import report_template
from spotultra.commands.design.templates.library import appearance as library_appearance
from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.library import references as library_references
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import slots, writer
from spotultra.core.report.fields import Fields
from spotultra.errors import ProjectError, ServiceError

PREVIEW_DIR = "preview"
UNSHOWN_KINDS = {"azure_map"}


class Service:
    def __init__(self):
        self.items, self.calls, self.refresh_status, self.names = {}, [], "Completed", {}

    def workspace_id(self, workspace):
        return "ws" if workspace in ("My Workspace", "ws") else f"ws-{workspace}"

    def workspace_name(self, workspace):
        return "Test"

    def find(self, workspace, item_type, name):
        return self.items.get((workspace, item_type))

    def deploy(self, workspace, item_type, name, parts, existing):
        self.calls.append(("deploy", item_type, workspace, existing))
        self.items[(workspace, item_type)] = existing or f"{item_type}-{len(self.calls)}"
        self.names[(workspace, item_type)] = name
        self.parts = parts
        return {"type": item_type, "name": name, "id": self.items[(workspace, item_type)], "created": existing is None}

    def refresh(self, workspace, model):
        self.calls.append(("refresh", model))
        return {"status": self.refresh_status, "seconds": 1, "id": 1, "requestId": "r", **({"error": "boom"} if self.refresh_status != "Completed" else {})}

    def report_url(self, workspace, report_id):
        return f"url/{workspace}/{report_id}"


@pytest.fixture
def service(catalog_root, monkeypatch):
    fake = Service()
    monkeypatch.setattr(preview_deploy, "fabric", fake)
    monkeypatch.setattr(preview_deploy, "powerbi", fake)
    monkeypatch.chdir(catalog_root)
    with preview_deploy.config.scope({"tenant": {"id": catalog_roots.read(catalog_root)["tenant_id"]}}):
        yield fake


def _theme_name(parts: list[dict]) -> str:
    return next(p["path"].rsplit("/", 1)[-1].removesuffix(".json") for p in parts if "RegisteredResources" in p["path"])


def _preview(root: Path) -> Path:
    return root / catalog_layout.SETTINGS_DIR / PREVIEW_DIR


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


def test_the_preview_report_shows_every_visual_kind_and_follows_the_template(catalog_root, tmp_path):
    template = catalog_content.report_template(catalog_root)
    model, bound = library_loading.load(catalog_root)
    library = preview_assembly.template_library(template, bound)
    spec = library_references.report(writer.load(_preview(catalog_root) / "report.yaml"), bound)
    expected = {entry["visual"] for kind, entry in template["visuals"].items() if kind not in UNSHOWN_KINDS}
    assert expected <= _kinds_used(spec, library["visuals"])
    assert spec["banner"] and any(page.get("headline") for page in spec["pages"]) and any(page.get("tooltip") for page in spec["pages"])
    assert (
        any(page.get("views") for page in spec["pages"])
        and any(page.get("open") for page in spec["pages"])
        and any(page.get("drillthrough") for page in spec["pages"])
    )
    pages = spec["pages"]
    assert any("strip" in page for page in pages) and any("slicers" in page for page in pages) and any("figures" in page for page in pages)
    visuals = [v for page in pages for v in page.get("visuals") or []]
    assert any(v.get("databars") for v in visuals) and any(v.get("heatmap") for v in visuals) and any("text" in v for v in visuals)
    assert any(v.get("subtitle") for v in visuals)
    modes = {word for page in pages for s in page.get("slicers") or [] for word in s.split() if word in library["rules"]["slicers"]["modes"]}
    assert {"between", "dropdown", "tiles", "list"} <= modes
    built = writer.write(spec, model, tmp_path / "default", library, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert built["warnings"] == [] and built["pages"] == len(spec["pages"]) + 1 and built["visuals"] > 60
    theme_file = built["folder"] / "StaticResources" / "RegisteredResources" / f"{template['theme']['name']}.json"
    assert json.loads(theme_file.read_text())["dataColors"] == template["theme"]["data_colors"]
    settings.set_values(
        catalog_records.report_template_dir(catalog_root),
        {
            "theme": {"name": "House", "data_colors": ["#102030", "#405060"], "colors": {"accent": "#102030"}},
            "layout": {"canvas": {"columns": 4}},
            "rules": {"labels": {"default": False}},
        },
    )
    changed = catalog_content.report_template(catalog_root)
    changed = preview_assembly.template_library(changed, bound)
    rebuilt = writer.write(spec, model, tmp_path / "house", changed, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert rebuilt["warnings"] == [] and rebuilt["visuals"] == built["visuals"]
    house = json.loads((rebuilt["folder"] / "StaticResources" / "RegisteredResources" / "House.json").read_text())
    assert house["dataColors"] == ["#102030", "#405060"] and not theme_file.with_name("House.json").exists()


def test_preview_deploys_the_model_once_and_the_report_with_the_named_template(service, catalog_root):
    first = report_template.run("preview", None)
    assert [c[:2] for c in service.calls] == [("deploy", "SemanticModel"), ("refresh", "SemanticModel-1"), ("deploy", "Report")]
    assert first["model"] == {"name": "SpotUltra Template Preview Semantic Model", "id": "SemanticModel-1", "refreshed": True}
    assert first["report"]["name"] == "SpotUltra Template Preview Report" and first["report"]["pages"] == 7 and first["report"]["visuals"] > 60
    assert first["url"] == "url/ws/Report-3" and first["workspace_id"] == "ws" and first["warnings"] == []
    assert first["report_template"] == catalog_records.report_template_dir(catalog_root).name and first["name"] == catalog_layout.DEFAULT_TEMPLATE
    assert "report-template set" in first["next"] and "preview" in first["next"]
    assert _theme_name(service.parts) == "SpotUltra"
    emitted = [json.loads(base64.b64decode(part["payload"]))["visual"] for part in service.parts if part["path"].endswith("/visual.json")]
    influencers = next(visual for visual in emitted if visual["visualType"] == "keyDriversVisual")
    state = influencers["query"]["queryState"]
    assert state["Target"]["projections"][0]["field"]["Measure"]["Property"] == "Average Satisfaction Score"
    assert state["Details"]["projections"][0]["field"]["Column"]["Property"] == "Response ID"
    recorded = json.loads((_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).read_text())["tenants"][
        preview_deploy.config.get("tenant", "id")
    ]
    assert recorded["model_id"] == "SemanticModel-1" and recorded["report_id"] == "Report-3" and recorded["workspace_id"] == "ws"
    assert recorded["report_template"] == first["report_template"] and len(recorded["model_sha256"]) == 64
    assert not (catalog_root / catalog_layout.INVENTORY_FILE).read_text().count("Preview")
    house = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["theme.name=House", 'theme.data_colors=["#102030", "#405060"]', "rules.card_zero.suffix= (zero)"])
    service.calls.clear()
    second = report_template.run("preview", "house")
    assert [c[:2] for c in service.calls] == [("deploy", "Report")] and service.calls[0][3] == "Report-3"
    assert second["model"] == {"name": "SpotUltra Template Preview Semantic Model", "id": "SemanticModel-1", "unchanged": True}
    assert second["report_template"] == house["report_template"] and second["name"] == "House" and second["url"] == "url/ws/Report-3"
    assert _theme_name(service.parts) == "House"
    emitted = [json.loads(base64.b64decode(part["payload"]))["visual"] for part in service.parts if part["path"].endswith("/visual.json")]
    assert any(
        visual["visualType"] == "cardVisual"
        and any(
            projection["field"].get("Measure", {}).get("Property") == "Orders (card)"
            for role in visual.get("query", {}).get("queryState", {}).values()
            for projection in role["projections"]
        )
        for visual in emitted
    )
    recorded = json.loads((_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).read_text())["tenants"][
        preview_deploy.config.get("tenant", "id")
    ]
    assert recorded["report_template"] == house["report_template"] and recorded["model_id"] == "SemanticModel-1"


@pytest.mark.parametrize(
    "section,item,problem",
    [
        ("visuals", {"catalog": "visuals:missing"}, "does not exist"),
        ("visuals", {"catalog": "figures:card_revenue"}, "visuals"),
        ("figures", {"catalog": "visuals:bar"}, "figures"),
        ("slicers", {"catalog": "figures:card_revenue"}, "slicers"),
        ("strip", {"catalog": "figures:card_revenue_references"}, "strip"),
        ("visuals", {"catalog": "visuals:bar", "values": ["Orders"]}, "values"),
        ("slicers", {"catalog": "slicers:slicer_dropdown_text", "mode": "between"}, "mode"),
        ("visuals", {"bar": "Hand-bound chart", "values": ["Revenue"]}, "catalog"),
    ],
)
def test_default_preview_refuses_invalid_catalog_selections_before_deployment(service, catalog_root, section, item, problem):
    path = _preview(catalog_root) / "report.yaml"
    path.write_text(yaml.safe_dump({"name": "Preview", "pages": [{"name": "Overview", section: [item]}]}))
    with pytest.raises(ProjectError, match=problem):
        report_template.run("preview", None)
    assert service.calls == []


def test_preview_refuses_foreign_items_and_a_failed_refresh_and_moves_with_the_workspace(service, catalog_root):
    service.items[("ws", "SemanticModel")] = "someone-elses"
    with pytest.raises(
        ProjectError,
        match=r"Semantic Model' already exists in the workspace \(id someone-elses\) and was not deployed by the template preview",
    ):
        report_template.run("preview", None)
    assert service.calls == [] and not (_preview(catalog_root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE).exists()
    replaced = report_template.run("preview", None, replace=True)
    assert replaced["model"]["id"] == "someone-elses" and replaced["model"]["refreshed"] is True
    service.items[("ws", "Report")] = "other-report"
    with pytest.raises(ProjectError, match="Report 'SpotUltra Template Preview Report' already exists"):
        report_template.run("preview", None)
    service.items[("ws", "Report")] = replaced["report"]["id"]
    service.calls.clear()
    elsewhere = report_template.run("preview", None, workspace="Other")
    assert elsewhere["workspace_id"] == "ws-Other" and [c[:3] for c in service.calls] == [
        ("deploy", "SemanticModel", "ws-Other"),
        ("refresh", elsewhere["model"]["id"]),
        ("deploy", "Report", "ws-Other"),
    ]
    service.refresh_status = "Failed"
    (_preview(catalog_root) / "model.yaml").write_text((_preview(catalog_root) / "model.yaml").read_text().replace("Six products", "Six wares"))
    with pytest.raises(ServiceError, match=r"the preview model did not refresh \(Failed\): boom"):
        report_template.run("preview", None, workspace="Other")
    (_preview(catalog_root) / "report.yaml").unlink()
    with pytest.raises(ProjectError, match=r"report\.yaml is missing: `spotultra catalog init` writes the template preview"):
        report_template.run("preview", None)


def test_preview_refuses_a_template_that_does_not_validate(service, catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    del rules["limits"]["views"]
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(Exception, match=r"rules\.yaml: `limits\.views` is missing"):
        report_template.run("preview", None)
    assert service.calls == []


def test_first_preview_refresh_can_resume_without_redeploying_the_owned_model(service, catalog_root):
    home = _preview(catalog_root)
    service.refresh_status = "Failed"
    with pytest.raises(ServiceError, match="did not refresh"):
        report_template.run("preview", None)
    pending = preview_stored.read(home)
    model_id = service.items[("ws", "SemanticModel")]
    assert pending["model_id"] == model_id and pending["workspace_id"] == "ws"
    assert "model_sha256" not in pending and "report_id" not in pending
    service.refresh_status = "Completed"
    service.calls.clear()
    result = report_template.run("preview", None)
    assert [call[:2] for call in service.calls] == [("refresh", model_id), ("deploy", "Report")]
    assert result["model"]["refreshed"] is True
    ready = preview_stored.read(home)
    assert ready["model_sha256"] == pending["model_pending_sha256"] and "model_pending_sha256" not in ready


def test_preview_refuses_a_redirected_work_directory_before_build_or_deployment(service, catalog_root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (_preview(catalog_root) / preview_stored.WORK_DIR).symlink_to(outside, target_is_directory=True)
    with pytest.raises(ProjectError, match="preview build directory"):
        report_template.run("preview", None)
    assert list(outside.iterdir()) == [] and service.calls == []


@pytest.mark.parametrize("failure", ["refresh_failed", "deploy_response_lost"])
def test_reverting_a_failed_update_redeploys_the_previous_definition(service, catalog_root, monkeypatch, failure):
    home = _preview(catalog_root)
    first = report_template.run("preview", None)
    ready = preview_stored.read(home)
    path = home / "model.yaml"
    original = path.read_text()
    path.write_text(original.replace("Six products", "Six wares"))
    deploy = service.deploy

    def interrupted(*args):
        deploy(*args)
        raise ServiceError("connection lost during deploy")

    with monkeypatch.context() as patch:
        if failure == "deploy_response_lost":
            patch.setattr(service, "deploy", interrupted)
        service.refresh_status = "Failed"
        with pytest.raises(ServiceError, match=r"connection lost|did not refresh"):
            report_template.run("preview", None)
    pending = preview_stored.read(home)
    assert "model_sha256" not in pending
    assert ("model_pending_sha256" in pending) == (failure == "refresh_failed")
    assert pending.get("model_pending_sha256") != ready["model_sha256"]
    assert pending["report_id"] == first["report"]["id"]
    path.write_text(original)
    service.refresh_status = "Completed"
    service.calls.clear()
    report_template.run("preview", None)
    assert service.calls == [
        ("deploy", "SemanticModel", "ws", first["model"]["id"]),
        ("refresh", first["model"]["id"]),
        ("deploy", "Report", "ws", first["report"]["id"]),
    ]
    assert preview_stored.read(home)["model_sha256"] == ready["model_sha256"]


def test_cli_parses_preview():
    args = cli_parser.build().parse_args(["report-template", "preview", "House", "--workspace", "Sales", "--replace"])
    assert (args.action, args.report_template, args.workspace, args.replace) == ("preview", "House", "Sales", True)
    assert cli_parser.build().parse_args(["report-template", "preview"]).workspace is None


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


def test_preview_deploys_staged_numeric_columns_using_the_same_synthetic_model(service, catalog_root):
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
    result = report_template.run("preview", None)
    assert result["report"]["visuals"] == 1
    assert (_preview(catalog_root) / "model.yaml").read_bytes() == model_bytes
    native = next(json.loads(base64.b64decode(item["payload"])) for item in service.parts if item["path"].endswith("visual.json"))
    values = native["visual"]["query"]["queryState"]["Values"]["projections"]
    bars = [item for item in native["visual"]["objects"]["columnFormatting"] if "dataBars" in item.get("properties", {})]
    assert {item["selector"]["metadata"] for item in bars} == {values[index]["queryRef"] for index in [1, 2, 3]}
    assert len([call for call in service.calls if call[:2] == ("deploy", "SemanticModel")]) == 1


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
