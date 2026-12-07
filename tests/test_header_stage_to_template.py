import hashlib
import json
from contextlib import contextmanager
from copy import deepcopy

import pytest
from header_test_support import GROUP, _choice, _cli, _record, _stage
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.cli import app
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example.headers import styles as header_styles
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.errors import SpecError


def _native(built, tmp_path):
    return [json.loads(path.read_text())["visual"] for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]


def _text(visual):
    return "".join(
        run["value"]
        for entry in visual.get("objects", {}).get("general", [])
        for paragraph in entry["properties"].get("paragraphs", [])
        for run in paragraph.get("textRuns", [])
    )


def test_cli_refuses_unrepresented_header_content_and_exposes_ready_assets(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, raw = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    state = _cli(capsys, "example", identity)
    assert state["unnamed"] == [] and state["untyped"] == [] and state["undecided"] == ["header"]
    assert state["design_choices"]["header"]["value"] == [{"box": GROUP, "surface": {"background": None, "border": None, "radius": 0}, "items": []}]
    before = (stage / example_staging.STAGE_FILE).read_bytes()
    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "review", "--json"])
    assert failed.value.code == 2 and "these are not yet stated; use `layers --layer <layer> --design '<JSON>'`:\nheader" in capsys.readouterr().err
    assert (stage / example_staging.STAGE_FILE).read_bytes() == before
    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "layers", "--layer", "header", "--design", "[]", "--json"])
    assert failed.value.code == 2 and "every current header element" in capsys.readouterr().err
    assert (stage / example_staging.STAGE_FILE).read_bytes() == before
    assert _record(capsys, identity)["undecided"] == []
    measured = _cli(capsys, "example", identity, "measure", "--layer", "header")
    asset = stage / "header-publication_mark.png"
    assert asset.is_file() and measured["header_assets"] == {asset.name: hashlib.sha256(asset.read_bytes()).hexdigest()}
    assert len(measured["header_visuals"]) == 1
    assert measured["header_visuals"][0]["items"][1]["style"]["color"] == "#FCFDFE"
    assert measured["header_visuals"][0]["items"][2]["content"]["binding"] is None
    _cli(capsys, "example", identity, "review")
    entry = next(item for item in catalog_examples.examples(catalog_root) if item["example"] == identity)
    assert catalog_examples.example_raw(catalog_root, entry).read_bytes() == raw


def test_cli_promotion_copies_reviewed_header_artwork_without_reinterpreting_source(catalog_root, project_dir, tmp_path, monkeypatch, capsys):
    identity, stage, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    saved = example_staging.manifest(stage)["targets"]["canvas-header"]

    def no_interpretation(*args, **kwargs):
        pytest.fail("template creation consumes saved header interpretations and assets")

    monkeypatch.setattr(header_styles, "materialize", no_interpretation)
    monkeypatch.setattr(header_styles, "assets", no_interpretation)
    monkeypatch.setattr(header_styles.elements, "look", no_interpretation)
    original_lock = example_staging.lock
    background = example_staging.constants.BACKGROUND_FILE
    asset_names = ["header-publication_mark.png", background]
    reviewed = {name: (stage / name).read_bytes() for name in asset_names}

    @contextmanager
    def rerender_after_unlock(root, example_id):
        with original_lock(root, example_id):
            yield
        for name in asset_names:
            (stage / name).write_bytes(b"later stage revision")

    monkeypatch.setattr(example_staging, "lock", rerender_after_unlock)
    made = _cli(capsys, "report-template", "new", "--name", "Publication style", "--example", identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    template = settings.report_template_in(folder)
    assert [item["header"] for item in template["layout"]["slots"] if item["role"] == "header"] == [
        {key: group[key] for key in ("surface", "items")} for group in saved["header_visuals"]
    ]
    assert all((folder / catalog_layout.ASSETS_DIR / name).read_bytes() == content for name, content in reviewed.items())
    assert all((stage / name).read_bytes() != content for name, content in reviewed.items())
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    before = deepcopy(template)
    spec = {"name": "Publication preview", "pages": [{"name": "Overview"}]}
    built = writer.write(spec, model, tmp_path / "native", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111", outline=True)
    visuals = _native(built, tmp_path)
    assert sorted(item["visualType"] for item in visuals) == ["image", "shape", "textbox", "textbox", "textbox"]
    assert sorted(_text(item) for item in visuals if item["visualType"] == "textbox") == ["Overview", "Published", "Sample publication time"]
    shape = next(item for item in visuals if item["visualType"] == "shape")
    assert shape["objects"]["fill"][1]["properties"]["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#4433BB'"
    assert shape["objects"]["shape"][0]["properties"]["rectangleRoundedCurve"]["expr"]["Literal"]["Value"] == "4L"
    image = next(item for item in visuals if item["visualType"] == "image")
    assert image["objects"]["general"][0]["properties"]["imageUrl"]["expr"]["ResourcePackageItem"]["ItemName"] == "header-publication_mark.png"
    assert any("explicit sample content" in warning for warning in built["warnings"])
    assert template == before
    with pytest.raises(SpecError, match="requires a report measure binding"):
        writer.write(spec, model, tmp_path / "real", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


@pytest.mark.parametrize("defect", ["missing", "corrupt"])
def test_cli_rejects_stale_header_assets_before_review_or_promotion(catalog_root, tmp_path, monkeypatch, capsys, defect):
    identity, stage, raw = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    asset = stage / "header-publication_mark.png"
    original = asset.read_bytes()
    if defect == "missing":
        asset.unlink()
    else:
        asset.write_bytes(b"corrupt")
    state = _cli(capsys, "example", identity)
    assert state["reviewed"] is None and state["undecided"] == ["header"]
    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "review", "--json"])
    assert failed.value.code == 2 and "these are not yet stated; use `layers --layer <layer> --design '<JSON>'`:\nheader" in capsys.readouterr().err
    with pytest.raises(SystemExit) as failed:
        app.main(["report-template", "new", "--name", "Stale header", "--example", identity, "--json"])
    assert failed.value.code == 2 and "reviewed design choices" in capsys.readouterr().err
    assert not any(item["name"] == "Stale header" for item in catalog_records.report_templates(catalog_root))
    _cli(capsys, "example", identity, "render")
    assert asset.read_bytes() == original
    entry = next(item for item in catalog_examples.examples(catalog_root) if item["example"] == identity)
    assert catalog_examples.example_raw(catalog_root, entry).read_bytes() == raw


def test_header_child_edits_discard_unused_extracted_assets(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    assert (stage / "header-publication_mark.png").is_file()
    choices = _choice()
    choices[0]["items"].pop(0)
    result = _cli(capsys, "example", identity, "layers", "--layer", "header", "--design", json.dumps(choices))
    assert result["undecided"] == []
    assert not (stage / "header-publication_mark.png").exists()
    assert example_staging.manifest(stage)["targets"]["canvas-header"]["header_assets"] == {}
