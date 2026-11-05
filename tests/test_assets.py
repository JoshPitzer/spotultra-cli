import base64
import hashlib
import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml
from conftest import template_rules

from spotultra import cli
from spotultra.commands import report_template
from spotultra.core import catalog, settings
from spotultra.core.model import spec as model_spec
from spotultra.core.report import theme, writer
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
    return writer.write(spec, model, tmp_path / "out", settings.report_template(project_dir), "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def _visuals(result: dict, page: str = "p01_overview") -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((Path(result["folder"]) / "definition" / "pages" / page / "visuals").glob("*/visual.json"))]


def test_asset_adds_lists_and_removes_images_and_refuses_what_is_in_use(at_catalog, tmp_path):
    name = catalog.DEFAULT_TEMPLATE
    folder = catalog.report_template_dir(at_catalog)
    assert report_template.run("asset", name)["assets"] == []
    added = report_template.run("asset", name, file=str(_image(tmp_path)))
    assert added["asset"] == "contoso.png" and added["assets"] == ["contoso.png"] and "theme.brand.logo=contoso.png" in added["next"]
    assert (folder / catalog.ASSETS_DIR / "contoso.png").read_bytes() == PNG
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
    with pytest.raises(ProjectError, match=r"contoso\.png is named by theme\.brand\.logo; set those to none first"):
        report_template.run("asset", name, remove="contoso.png")
    report_template.run("set", name, values=["theme.brand.logo=none"])
    assert report_template.run("asset", name, remove="contoso.png")["assets"] == []
    with pytest.raises(ProjectError, match=r"holds no asset called contoso\.png; it holds none"):
        report_template.run("asset", name, remove="contoso.png")
    with pytest.raises(SpecError, match=r"theme\.yaml: `brand\.logo`: contoso\.png is not in the template's assets folder \(it holds none\)"):
        report_template.run("set", name, values=["theme.brand.logo=contoso.png"])
    with pytest.raises(SpecError, match=r"layout\.yaml: `canvas\.background\.image`: sky\.png is not in the template's assets folder"):
        report_template.run("set", name, values=["layout.canvas.background.image=sky.png"])


def test_new_copies_the_assets_and_the_brand_is_validated_by_name(at_catalog, tmp_path):
    name = catalog.DEFAULT_TEMPLATE
    report_template.run("asset", name, file=str(_image(tmp_path)))
    report_template.run("set", name, values=["theme.brand.logo=contoso.png"])
    made = report_template.run("new", None, name="House")
    assert sorted(catalog.read_assets(catalog.report_templates_index(at_catalog).parent / made["report_template"])) == ["contoso.png"]
    assert report_template.run("asset", "House")["assets"] == ["contoso.png"] and report_template.run("check", "House")[0]["ok"]
    shipped = catalog.shipped_report_template()

    def problems(**changes):
        data = yaml.safe_load(yaml.safe_dump(shipped))
        for key, value in changes.items():
            data["theme"]["brand"][key] = value
        return [p for kind, p in theme.template_problems(data) if kind == "theme"]

    assert problems(company=3) == ["`brand.company` must be text, empty for none"]
    assert problems(logo="") == ["`brand.logo` must be none or the name of an image in the template's assets folder"]
    assert problems(logo_width=0) == ["`brand.logo_width` must be a whole number above zero"]
    assert problems(tagline="x") == ["`brand.tagline` is not a brand value the writer reads (company, logo, logo_width)"]
    broken = yaml.safe_load(yaml.safe_dump(shipped))
    broken["layout"]["canvas"]["background"] = {"image": "sky.png", "scaling": "Stretch", "transparency": 120, "blur": 1}
    broken["styles"]["logo"]["scaling"] = "Tile"
    assert theme.template_problems(broken) == [
        ("layout", "`canvas.background.blur` is not a background value the writer reads (image, scaling, transparency)"),
        ("layout", "`canvas.background.scaling` must be one of Fit, Fill, Normal"),
        ("layout", "`canvas.background.transparency` must be a whole number from 0 to 100"),
        ("styles", "`logo.scaling` must be one of Fit, Fill, Normal"),
    ]


def test_logo_company_and_background_are_placed_and_registered(project_dir, report_dir, tmp_path):
    root = catalog.root_of(project_dir)
    folder = catalog.report_template_dir(root)
    catalog.add_asset(folder, _image(tmp_path))
    catalog.add_asset(folder, _image(tmp_path, "sky.png"))
    settings.set_values(
        folder,
        {
            "theme": {"brand": {"company": "Contoso", "logo": "contoso.png", "logo_width": 48}},
            "layout": {
                "canvas": {"background": {"image": "sky.png", "scaling": "Fill", "transparency": 20}},
                "regions": {"header": {"left": ["logo", "company", "title"]}},
            },
        },
    )
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    logo = next(v for v in visuals if v["visual"]["visualType"] == "image")
    company = next(v for v in visuals if v["visual"]["visualType"] == "textbox")
    boxes = sorted((v["position"] for v in visuals if v["visual"]["visualType"] == "textbox"), key=lambda p: p["x"])
    company_box, title_box = boxes
    assert logo["position"]["x"] == 24 and logo["position"]["width"] == 48 and logo["position"]["height"] == 80
    assert company_box["x"] == 24 + 48 + 16 and title_box["x"] == company_box["x"] + company_box["width"] + 16
    general = logo["visual"]["objects"]["general"][0]["properties"]
    assert general["imageUrl"]["expr"]["ResourcePackageItem"] == {"PackageName": "RegisteredResources", "PackageType": 1, "ItemName": "contoso.png"}
    assert logo["visual"]["objects"]["imageScaling"][0]["properties"]["imageScalingType"]["expr"]["Literal"]["Value"] == "'Fit'"
    run = company["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]
    assert run["value"] == "Contoso" and run["textStyle"]["fontSize"] == "14pt"
    page = json.loads((result["folder"] / "definition" / "pages" / "p01_overview" / "page.json").read_text())
    background = page["objects"]["background"][0]["properties"]
    assert background["image"]["image"]["url"]["expr"]["ResourcePackageItem"]["ItemName"] == "sky.png"
    assert background["image"]["image"]["scaling"]["expr"]["Literal"]["Value"] == "'Fill'" and background["transparency"]["expr"]["Literal"]["Value"] == "20D"
    assert "color" in background
    resources = result["folder"] / "StaticResources" / "RegisteredResources"
    assert (resources / "contoso.png").read_bytes() == PNG and (resources / "sky.png").read_bytes() == PNG
    report = json.loads((result["folder"] / "definition" / "report.json").read_text())
    assert [i["name"] for i in report["resourcePackages"][0]["items"]] == ["SpotUltra.json", "contoso.png", "sky.png"]
    assert all(i["type"] == "Image" for i in report["resourcePackages"][0]["items"][1:])
    tip = result["folder"] / "definition" / "pages"
    assert not any("image" in json.loads(p.read_text())["objects"].get("background", [{}])[0].get("properties", {}) for p in tip.glob("*_tip/page.json"))
    validator = shutil.which("powerbi-report-author")
    if validator:
        out = tmp_path / "validate.json"
        subprocess.run([validator, "validate", str(result["folder"]), "--out", str(out)], capture_output=True, text=True, check=False)
        data = json.loads(out.read_text())["data"]
        errors = {code: grp for code, grp in data.get("diagnostics", {}).items() if grp["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
        assert not errors, {code: grp["items"][0].get("message") for code, grp in errors.items()}


def test_without_a_brand_or_background_nothing_is_added(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    assert not [v for v in visuals if v["visual"]["visualType"] == "image"] and len([v for v in visuals if v["visual"]["visualType"] == "textbox"]) == 1
    report = json.loads((result["folder"] / "definition" / "report.json").read_text())
    assert [i["name"] for i in report["resourcePackages"][0]["items"]] == ["SpotUltra.json"]
    page = json.loads((result["folder"] / "definition" / "pages" / "p01_overview" / "page.json").read_text())
    assert "image" not in page["objects"]["background"][0]["properties"]


def test_cli_parses_asset():
    args = cli.parser().parse_args(["report-template", "asset", "House", "--file", "logo.png", "--replace"])
    assert (args.action, args.report_template, args.file, args.replace, args.remove) == ("asset", "House", "logo.png", True, None)
    assert cli.parser().parse_args(["report-template", "asset", "House", "--remove", "logo.png"]).remove == "logo.png"


def test_example_images_are_kept_under_processing_as_guids_once(at_catalog, tmp_path, monkeypatch):
    name = catalog.DEFAULT_TEMPLATE
    folder = catalog.report_template_dir(at_catalog)
    assert report_template.run("example", name)["examples"] == []
    monkeypatch.setattr(catalog, "_now", lambda: "2030-01-02T03:04:05Z")
    added = report_template.run("example", name, file=str(_image(tmp_path, "sales-pipeline.png")))
    entry = added["examples"][0]
    assert uuid.UUID(entry["example"]) and entry["extension"] == ".png" and entry["shared_utc"] == "2030-01-02T03:04:05Z"
    assert entry["sha256"] == hashlib.sha256(PNG).hexdigest() and added["example"] == entry["example"] and len(added["examples"]) == 1
    home = folder / catalog.EXAMPLES_DIR
    assert sorted(p.name for p in home.iterdir()) == sorted([f"{entry['example']}.png", catalog.EXAMPLES_MANIFEST])
    assert (home / f"{entry['example']}.png").read_bytes() == PNG
    assert json.loads((home / catalog.EXAMPLES_MANIFEST).read_text()) == {"images": [entry]}
    with pytest.raises(ProjectError, match=rf"already holds this image as example {entry['example']} \(shared 2030-01-02T03:04:05Z\)"):
        report_template.run("example", name, file=str(_image(tmp_path, "renamed.webp")))
    with pytest.raises(ProjectError, match=r"notes\.txt: an example is an image"):
        report_template.run("example", name, file=str(_image(tmp_path, "notes.txt")))
    other = tmp_path / "other.webp"
    other.write_bytes(PNG + b"\x00")
    monkeypatch.setattr(catalog, "_now", lambda: "2030-01-03T00:00:00Z")
    second = report_template.run("example", name, file=str(other))
    assert len(second["examples"]) == 2 and second["extension"] == ".webp" and second["example"] != entry["example"]
    assert report_template.run("example", name)["examples"] == second["examples"]
    assert catalog.read_assets(folder) == {} and report_template.run("check", name)[0]["ok"]
    assert cli.parser().parse_args(["report-template", "example", "House", "--file", "x.png"]).action == "example"
