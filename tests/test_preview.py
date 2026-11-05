import json
from pathlib import Path

import pytest
import yaml

from spotultra import cli
from spotultra.commands import report_template
from spotultra.core import catalog, settings
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import writer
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
    monkeypatch.setattr(report_template, "fabric", fake)
    monkeypatch.setattr(report_template, "powerbi", fake)
    monkeypatch.chdir(catalog_root)
    return fake


def _theme_name(parts: list[dict]) -> str:
    return next(p["path"].rsplit("/", 1)[-1].removesuffix(".json") for p in parts if "RegisteredResources" in p["path"])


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
            "theme": {"name": "House", "data_colors": ["#102030", "#405060"], "colors": {"accent": "#102030"}},
            "layout": {"canvas": {"columns": 4}},
            "rules": {"labels": {"default": False}},
        },
    )
    changed = catalog.report_template(catalog_root)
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
    assert first["report_template"] == catalog.report_template_dir(catalog_root).name and first["name"] == catalog.DEFAULT_TEMPLATE
    assert "report-template set" in first["next"] and "preview" in first["next"]
    assert _theme_name(service.parts) == "SpotUltra"
    recorded = json.loads((_preview(catalog_root) / report_template.WORK_DIR / report_template.STATE_FILE).read_text())
    assert recorded["model_id"] == "SemanticModel-1" and recorded["report_id"] == "Report-3" and recorded["workspace_id"] == "ws"
    assert recorded["report_template"] == first["report_template"] and len(recorded["model_sha256"]) == 64
    assert not (catalog_root / catalog.INVENTORY_FILE).read_text().count("Preview")
    house = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["theme.name=House", 'theme.data_colors=["#102030", "#405060"]', "rules.card_zero.suffix= (zero)"])
    service.calls.clear()
    second = report_template.run("preview", "house")
    assert [c[:2] for c in service.calls] == [("deploy", "Report")] and service.calls[0][3] == "Report-3"
    assert second["model"] == {"name": "SpotUltra Template Preview Semantic Model", "id": "SemanticModel-1", "unchanged": True}
    assert second["report_template"] == house["report_template"] and second["name"] == "House" and second["url"] == "url/ws/Report-3"
    assert _theme_name(service.parts) == "House"
    visuals = "".join(p["payload"] for p in service.parts)
    assert "Orders (card)" in json.dumps(service.parts) or "T3JkZXJz" in visuals
    recorded = json.loads((_preview(catalog_root) / report_template.WORK_DIR / report_template.STATE_FILE).read_text())
    assert recorded["report_template"] == house["report_template"] and recorded["model_id"] == "SemanticModel-1"


def test_preview_refuses_foreign_items_and_a_failed_refresh_and_moves_with_the_workspace(service, catalog_root):
    service.items[("ws", "SemanticModel")] = "someone-elses"
    with pytest.raises(
        ProjectError,
        match=r"Semantic Model' already exists in the workspace \(id someone-elses\) and was not deployed by the template preview",
    ):
        report_template.run("preview", None)
    assert service.calls == [] and not (_preview(catalog_root) / report_template.WORK_DIR / report_template.STATE_FILE).exists()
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
    folder = catalog.report_template_dir(catalog_root)
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    del rules["limits"]["views"]
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(Exception, match=r"rules\.yaml: `limits\.views` is missing"):
        report_template.run("preview", None)
    assert service.calls == []


def test_cli_parses_preview():
    args = cli.parser().parse_args(["report-template", "preview", "House", "--workspace", "Sales", "--replace"])
    assert (args.action, args.report_template, args.workspace, args.replace) == ("preview", "House", "Sales", True)
    assert cli.parser().parse_args(["report-template", "preview"]).workspace is None
