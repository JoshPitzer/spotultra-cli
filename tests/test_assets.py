import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.cli import parser as cli_parser
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.core.report.template import validation as template_validation
from spotultra.errors import ProjectError, SpecError

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


@pytest.fixture
def at_catalog(catalog_root, monkeypatch) -> Path:
    monkeypatch.chdir(catalog_root)
    return catalog_root


def _image(tmp_path: Path, name: str = "contoso.png") -> Path:
    path = tmp_path / name
    path.write_bytes(PNG)
    return path


def _build(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    return writer.write(
        spec, model, tmp_path / "out", settings.report_template(catalog_roots.catalog_root()), "powerbi://example/Test", "11111111-1111-1111-1111-111111111111"
    )


def _visuals(result: dict, page: str = "p01_overview") -> list[dict]:
    return [
        json.loads(p.read_text())
        for p in sorted((published_tree(result["folder"], Path(result["folder"]).parent) / "definition" / "pages" / page / "visuals").glob("*/visual.json"))
    ]


def test_asset_adds_lists_and_removes_images_and_refuses_what_is_in_use(at_catalog, tmp_path):
    name = catalog_layout.DEFAULT_TEMPLATE
    folder = catalog_records.report_template_dir(at_catalog)
    assert report_template.run("asset", name)["assets"] == []
    added = report_template.run("asset", name, file=str(_image(tmp_path)))
    assert added["asset"] == "contoso.png" and added["assets"] == ["contoso.png"] and "theme.brand.logo=contoso.png" in added["next"]
    assert (folder / catalog_layout.ASSETS_DIR / "contoso.png").read_bytes() == PNG
    with pytest.raises(ProjectError, match=r"already holds an asset called contoso\.png; pass --replace"):
        report_template.run("asset", name, file=str(_image(tmp_path)))
    assert report_template.run("asset", name, file=str(_image(tmp_path)), replace=True)["assets"] == ["contoso.png"]
    with pytest.raises(ProjectError, match=r"notes\.txt: an asset is an image"):
        report_template.run("asset", name, file=str(_image(tmp_path, "notes.txt")))
    with pytest.raises(ProjectError, match="not found"):
        report_template.run("asset", name, file=str(tmp_path / "missing.png"))
    with pytest.raises(ProjectError, match="adds `--file <image>` or removes `--remove <name>`, not both"):
        report_template.run("asset", name, file=str(_image(tmp_path)), remove="contoso.png")
    report_template.run("set", name, values=["theme.brand.logo=contoso.png", "theme.brand.company=Contoso"])
    with pytest.raises(ProjectError, match=r"contoso\.png is named by these; set those to none first:\ntheme\.brand\.logo"):
        report_template.run("asset", name, remove="contoso.png")
    report_template.run("set", name, values=["theme.brand.logo=none"])
    assert report_template.run("asset", name, remove="contoso.png")["assets"] == []
    with pytest.raises(ProjectError, match=r"holds no asset called contoso\.png; it holds:\nnone"):
        report_template.run("asset", name, remove="contoso.png")
    with pytest.raises(
        SpecError,
        match=r"theme\.yaml: `brand\.logo`: contoso\.png is not in the template's assets folder; "
        r"`spotultra report-template asset <template> --file <image>` adds one; it holds:\nnone",
    ):
        report_template.run("set", name, values=["theme.brand.logo=contoso.png"])
    with pytest.raises(SpecError, match=r"layout\.yaml: `canvas\.background\.image`: sky\.png is not in the template's assets folder"):
        report_template.run("set", name, values=["layout.canvas.background.image=sky.png"])


def test_new_copies_the_assets_and_the_brand_is_validated_by_name(at_catalog, tmp_path):
    name = catalog_layout.DEFAULT_TEMPLATE
    report_template.run("asset", name, file=str(_image(tmp_path)))
    report_template.run("set", name, values=["theme.brand.logo=contoso.png"])
    made = report_template.run("new", None, name="House")
    assert sorted(catalog_content.read_assets(catalog_records.report_templates_index(at_catalog).parent / made["report_template"])) == ["contoso.png"]
    assert report_template.run("asset", "House")["assets"] == ["contoso.png"] and report_template.run("check", "House")[0]["ok"]
    shipped = catalog_packaged.shipped_report_template()

    def problems(**changes):
        data = yaml.safe_load(yaml.safe_dump(shipped))
        for key, value in changes.items():
            data["theme"]["brand"][key] = value
        return [p for kind, p in template_validation.template_problems(data) if kind == "theme"]

    assert problems(company=3) == ["`brand.company` must be text, empty for none"]
    assert problems(logo="") == ["`brand.logo` must be none or the name of an image in the template's assets folder"]
    assert problems(logo_width=0) == ["`brand.logo_width` must be a whole number above zero"]
    assert problems(tagline="x") == ["`brand.tagline` is not a brand value the writer reads:\ncompany\nlogo\nlogo_width"]
    broken = yaml.safe_load(yaml.safe_dump(shipped))
    broken["layout"]["canvas"]["background"] = {"image": "sky.png", "scaling": "Stretch", "transparency": 120, "blur": 1}
    broken["styles"]["logo"]["scaling"] = "Tile"
    assert template_validation.template_problems(broken) == [
        ("layout", "`canvas.background.blur` is not a background value the writer reads:\nimage\nscaling\ntransparency"),
        ("layout", "`canvas.background.scaling` must be one of:\nFit\nFill\nNormal"),
        ("layout", "`canvas.background.transparency` must be a whole number from 0 to 100"),
        ("styles", "`logo.scaling` must be one of:\nFit\nFill\nNormal"),
    ]


def test_a_page_background_is_placed_and_registered(project_dir, report_dir, tmp_path):
    root = catalog_roots.catalog_root()
    folder = catalog_records.report_template_dir(root)
    catalog_content.add_asset(folder, _image(tmp_path, "sky.png"))
    settings.set_values(folder, {"layout": {"canvas": {"background": {"image": "sky.png", "scaling": "Fill", "transparency": 20}}}})
    result = _build(project_dir, report_dir, tmp_path)
    tree = published_tree(result["folder"], tmp_path)
    page = json.loads((tree / "definition" / "pages" / "p01_overview" / "page.json").read_text())
    background = page["objects"]["background"][0]["properties"]
    assert background["image"]["image"]["url"]["expr"]["ResourcePackageItem"]["ItemName"] == "sky.png"
    assert background["image"]["image"]["scaling"]["expr"]["Literal"]["Value"] == "'Fill'" and background["transparency"]["expr"]["Literal"]["Value"] == "20D"
    assert "color" in background
    resources = tree / "StaticResources" / "RegisteredResources"
    assert (resources / "sky.png").read_bytes() == PNG
    report = json.loads((tree / "definition" / "report.json").read_text())
    assert [i["name"] for i in report["resourcePackages"][0]["items"]] == ["SpotUltra.json", "sky.png"]
    assert all(i["type"] == "Image" for i in report["resourcePackages"][0]["items"][1:])
    validator = shutil.which("powerbi-report-author")
    if validator:
        out = tmp_path / "validate.json"
        subprocess.run([validator, "validate", str(tree), "--out", str(out)], capture_output=True, text=True, check=False)
        data = json.loads(out.read_text())["data"]
        errors = {code: grp for code, grp in data.get("diagnostics", {}).items() if grp["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
        assert not errors, {code: grp["items"][0].get("message") for code, grp in errors.items()}


def test_without_a_brand_or_background_nothing_is_added(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    assert not [v for v in visuals if v["visual"]["visualType"] == "image"] and len([v for v in visuals if v["visual"]["visualType"] == "textbox"]) == 1
    tree = published_tree(result["folder"], tmp_path)
    report = json.loads((tree / "definition" / "report.json").read_text())
    assert [i["name"] for i in report["resourcePackages"][0]["items"]] == ["SpotUltra.json"]
    page = json.loads((tree / "definition" / "pages" / "p01_overview" / "page.json").read_text())
    assert "image" not in page["objects"]["background"][0]["properties"]


def test_cli_parses_asset():
    args = cli_parser.build().parse_args(["report-template", "asset", "House", "--file", "logo.png", "--replace"])
    assert (args.action, args.report_template, args.file, args.replace, args.remove) == ("asset", "House", "logo.png", [True], None)
    assert cli_parser.build().parse_args(["report-template", "asset", "House", "--remove", "logo.png"]).remove == "logo.png"


def test_template_asset_removal_rejects_paths_outside_assets(catalog_root, monkeypatch):
    monkeypatch.chdir(catalog_root)
    folder = catalog_records.report_template_dir(catalog_root)
    rules = folder / "rules.yaml"
    original = rules.read_bytes()
    for unsafe in ("../rules.yaml", str(rules)):
        with pytest.raises(ProjectError, match="single file name"):
            report_template.run("asset", folder.name, remove=unsafe)
        assert rules.read_bytes() == original
