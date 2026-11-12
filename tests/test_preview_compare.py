import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from test_header_stage_to_template import _cli, _record, _stage
from test_preview import Service

from spotultra.cli import app
from spotultra.commands.design.templates.preview import deploy as preview_deploy


def test_compare_aligns_scoped_rendered_crops_and_preserves_the_review(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    before = (stage / "stage.json").read_bytes()
    made = _cli(capsys, "report-template", "new", "--name", "Comparison", "--example", identity)
    service = Service()
    monkeypatch.setattr(preview_deploy, "fabric", service)
    monkeypatch.setattr(preview_deploy, "powerbi", service)
    template = made["report_template"]
    preview = _cli(capsys, "report-template", "preview", template)
    assert "report-template compare" in preview["next"]
    screen = Image.new("RGB", (1040, 500), "red")
    source = Image.open(stage / "canvas-content.png").convert("RGB")
    screen.paste(source.resize((1000, 400)), (22, 41))
    ImageDraw.Draw(screen).rectangle((622, 201, 700, 237), fill="#C12345")
    path = tmp_path / "render.png"
    screen.save(path)
    command = ["report-template", "compare", template, "--screenshot", str(path)]
    with pytest.raises(SystemExit) as invalid:
        app.main(command)
    assert invalid.value.code == 2 and "--canvas-box" in capsys.readouterr().err
    result = _cli(capsys, *command, "--canvas-box", "22,41,1022,441", "--page", "Mix", "--slot", "header:1")
    assert result["page"] == "Mix" and result["provenance"]["deployment"] == "verified"
    assert [item["id"] for item in result["components"]] == ["header:1"]
    assert Path(result["overview"]).is_file()
    detail = json.loads(Path(result["evidence"]).read_text())
    assert detail["screenshot"]["canvas_box"] == [22, 41, 1022, 441]
    component = detail["components"][0]
    assert "items.0.box" in component["annotations"]["reviewed"]
    assert component["mapping"] == "exact" and len(component["emitted"]) == 4
    left, top, right, bottom = component["source_crop"]
    assert component["screenshot_crop"] == [22 + 2 * left, 41 + 2 * top, 22 + 2 * right, 41 + 2 * bottom]
    with Image.open(component["image"]) as sheet:
        assert sheet.getpixel((sheet.width - (right - 315), sheet.height - (bottom - 90))) == (193, 35, 69)
        assert sheet.getpixel((315 - left, sheet.height - (bottom - 90))) == source.getpixel((315, 90))
    assert (stage / "stage.json").read_bytes() == before


@pytest.mark.parametrize("flags", [["preview", "House", "--screenshot", "page.png"], ["compare", "House", "--file", "page.png"]])
def test_compare_options_cannot_trigger_a_different_action(catalog_root, monkeypatch, capsys, flags):
    monkeypatch.chdir(catalog_root)
    with pytest.raises(SystemExit) as invalid:
        app.main(["report-template", *flags])
    assert invalid.value.code == 2 and "compare" in capsys.readouterr().err
