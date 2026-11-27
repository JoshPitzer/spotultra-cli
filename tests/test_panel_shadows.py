import json
from copy import deepcopy

import pytest
from PIL import Image, ImageDraw
from visual_test_support import staged_visual

from spotultra.cli import app
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example.visuals import checks as visual_checks
from spotultra.commands.design.example.visuals import design as visual_design
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.model import spec as model_spec
from spotultra.core.report.fields import Fields
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory
from spotultra.errors import ProjectError

PANEL = [20, 20, 120, 100]
SIZE = [160, 130]


def _shadow(**changes):
    return {
        "evidence": [25, 101, 115, 104],
        "position": "Outer",
        "color": "#334455",
        "angle": 90,
        "blur": 2,
        "distance": 1,
        "spread": 0,
        "transparency": 90,
        **changes,
    }


def _stage(shadow=False, *, size=True):
    choice = staged_visual(PANEL)
    choice.update(visual="bar", palette=[])
    choice["surface"]["shadow"] = shadow
    return {
        "status": "captured",
        "elements": [{"region": [0, 0, *SIZE], "items": [{"box": list(PANEL)}]}],
        "design": [choice],
        **({"size": list(SIZE)} if size else {}),
    }


def _layer():
    image = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((PANEL[0], PANEL[1], PANEL[2] - 1, PANEL[3] - 1), fill="#FFFFFF")
    return image


def _properties(style):
    return style["container"]["dropShadow"][0]["properties"]


@pytest.mark.parametrize(
    "shadow",
    [
        True,
        None,
        1,
        {},
        _shadow(extra=1),
        _shadow(evidence=[20, 101, 20, 104]),
        _shadow(evidence=[-1, 101, 115, 104]),
        _shadow(evidence=[True, 101, 115, 104]),
        _shadow(evidence=[25.5, 101, 115, 104]),
        _shadow(evidence=[25, 101, 161, 104]),
        _shadow(position="outside"),
        _shadow(color="not-a-colour"),
        _shadow(angle=-1),
        _shadow(angle=361),
        _shadow(angle=float("nan")),
        _shadow(blur=-1),
        _shadow(blur=float("inf")),
        _shadow(distance=True),
        _shadow(distance=-1),
        _shadow(spread=-1),
        _shadow(transparency=-1),
        _shadow(transparency=100),
        _shadow(transparency=float("nan")),
    ],
)
def test_enabled_shadow_requires_complete_bounded_reviewed_parameters(shadow):
    entry = _stage(shadow)
    before = deepcopy(entry)
    with pytest.raises(ProjectError, match="shadow"):
        visual_design.validate(entry, entry["design"])
    assert entry == before


@pytest.mark.parametrize("position", ["Outer", "Inner"])
def test_explicit_shadow_preserves_every_native_parameter_without_sampling_transparent_evidence(position):
    shadow = _shadow(position=position, blur=2.5, distance=0.5, spread=0.25)
    entry = _stage(shadow)
    before = deepcopy(entry)
    image = _layer()
    original_pixels = image.tobytes()

    style = visual_styles.materialize(entry, image)[0]["style"]

    assert _properties(style) == {
        "show": True,
        "preset": "Custom",
        "position": position,
        "color": {"solid": "#334455"},
        "angle": 90,
        "shadowBlur": 2.5,
        "shadowDistance": 0.5,
        "shadowSpread": 0.25,
        "transparency": 90,
    }
    assert entry == before and image.tobytes() == original_pixels


def test_shadow_evidence_must_fit_actual_canvas_even_without_stored_size():
    entry = _stage(_shadow(evidence=[25, 101, 161, 104]), size=False)
    with pytest.raises(ProjectError, match="shadow"):
        visual_styles.materialize(entry, _layer())


def test_saved_shadow_style_must_retain_all_reviewed_native_parameters():
    entry = _stage(_shadow())
    entry["visual_styles"] = visual_styles.materialize(entry, _layer())
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    assert visual_checks.problems(entry) == []

    _properties(entry["visual_styles"][0]["style"]).pop("shadowBlur")

    assert any("shadow" in problem for problem in visual_checks.problems(entry))


def test_false_shadow_suppresses_enabled_inherited_native_style(project_dir):
    template = catalog_packaged.shipped_report_template()
    template["styles"]["chart"]["container"] = {"dropShadow": [{"properties": {"show": True, "preset": "BottomRight", "shadowBlur": 20, "shadowDistance": 10}}]}
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template["rules"])
    theme = Theme.from_data(template["theme"], template["layout"], power_bi=template["power-bi-theme"], styles=template["styles"])
    factory = VisualFactory(theme, Fields(model), template["visuals"], template["rules"])
    style = visual_styles.materialize(_stage(False), _layer())[0]["style"]
    assert _properties(style) == {"show": False}

    visual, _, _ = factory.data_visual({"bar": "Current caption", "category": "Customer[Segment]", "values": "Revenue"}, "shadow_test", override=style)

    shadow = visual["visualContainerObjects"]["dropShadow"][0]["properties"]
    assert shadow["show"]["expr"]["Literal"]["Value"] == "false"


def test_cli_rejects_bare_enabled_shadow_without_changing_stage(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    source = tmp_path / "flat-panel.png"
    image = Image.new("RGB", SIZE, "#EEF2FA")
    ImageDraw.Draw(image).rectangle((PANEL[0], PANEL[1], PANEL[2] - 1, PANEL[3] - 1), fill="#FFFFFF")
    image.save(source)
    identity = example.run(None, None, str(source), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,160,130", None)
    example.run(identity, "background", None, None, None, colour="#EEF2FA")
    example.run(identity, "layers", None, None, "chart-area", regions=json.dumps([PANEL]))
    example.run(identity, "layers", None, None, "chart-area", chosen_elements=json.dumps([PANEL]))
    path = catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE
    before = path.read_bytes()

    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "layers", "--layer", "chart-area", "--design", json.dumps(_stage(True)["design"]), "--json"])

    assert failed.value.code == 2
    assert "shadow" in capsys.readouterr().err.lower()
    assert path.read_bytes() == before
