import hashlib
import json
import re
import shlex
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from spotultra.cli import app
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import transaction as example_transaction
from spotultra.core.design import constants
from spotultra.errors import ProjectError


def _prepared(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source = tmp_path / "surface-reference.png"
    image = Image.new("RGB", (96, 64), (245, 247, 251))
    ImageDraw.Draw(image).rectangle((28, 22, 65, 43), fill=(30, 60, 140))
    image.save(source)
    added = example.run(None, None, str(source), None, None)
    identity, stage = added["example"], Path(added["stage"])
    raw = stage.parent.parent / "_raw" / f"{identity}{added['extension']}"
    example.run(identity, "canvas", None, "0,0,96,64", None)
    example.run(identity, "background", None, None, None)
    for role in constants.LAYERS:
        example.run(identity, "layers", None, "20,15,70,50" if role == "header" else "none", role)
    example.run(identity, "layers", None, None, "header", names='{"title": null, "subtitle": null}')
    mark = [28, 22, 66, 44]
    header = {"box": mark, "surface": {"background": None, "border": None, "radius": 0}, "items": [{"id": "mark", "kind": "image", "box": mark, "logo": False}]}
    example.run(identity, "layers", None, None, "header", design=json.dumps([header]))
    example.run(identity, "review", None, None, None)
    return identity, stage, source, raw


def _snapshot(stage):
    return {path.name: path.read_bytes() for path in stage.iterdir() if path.is_file()}


def _retry(state):
    command = re.search(r"Run `([^`]+)`", state["next"])
    assert command is not None
    argv = shlex.split(command.group(1))
    assert argv[:2] == ["spotultra", "example"]
    return argv[1:]


@pytest.mark.parametrize("base", [None, "#101820"])
def test_cli_surface_choices_overlay_in_order_and_reset_downstream(catalog_root, tmp_path, monkeypatch, capsys, base):
    identity, stage, source, raw = _prepared(catalog_root, tmp_path, monkeypatch)
    originals = {path: path.read_bytes() for path in (source, raw, stage / constants.CANVAS_FILE)}
    argv = [
        "example",
        identity,
        "background",
        "--surface",
        json.dumps({"box": [8, 8, 70, 50], "colour": "#d02030"}),
        "--surface",
        json.dumps({"box": [40, 20, 90, 60], "colour": "#2468ac", "radius": [8, 0, 8, 0]}),
        "--json",
    ]
    if base is not None:
        argv += ["--colour", base]
    app.main(argv)
    result = json.loads(capsys.readouterr().out)
    expected = [
        {"box": [8, 8, 70, 50], "colour": "#D02030", "radius": [0, 0, 0, 0]},
        {"box": [40, 20, 90, 60], "colour": "#2468AC", "radius": [8, 0, 8, 0]},
    ]
    assert result["chosen"] and result["chosen_surfaces"] == expected
    assert (
        result["reviewed"] is None
        and result["pending"] == []
        and result["layers_kept"] == sorted(set(result["captured"]) & {f"canvas-{role}" for role in constants.LAYERS})
    )
    record = json.loads((stage / example_staging.STAGE_FILE).read_text())
    assert record["targets"]["canvas-background"]["chosen_surfaces"] == expected
    assert (stage / "canvas-header.png").exists() and "canvas-header.png" in result["layers_wrote"]
    assert {path: path.read_bytes() for path in originals} == originals
    with Image.open(stage / constants.BACKGROUND_FILE) as output:
        assert output.mode == "RGB" and output.size == (96, 64)
        background = (16, 24, 32) if base else (245, 247, 251)
        assert output.getpixel((0, 0)) == background
        assert output.getpixel((20, 20)) == (208, 32, 48)
        assert output.getpixel((40, 20)) == (208, 32, 48)
        assert output.getpixel((60, 40)) == (36, 104, 172)
        assert output.getpixel((89, 20)) == output.getpixel((40, 59)) == (36, 104, 172)
        assert output.getpixel((89, 59)) == background
        assert output.getpixel((90, 30)) == background
    automatic = example.run(identity, "background", None, None, None)
    assert not automatic["chosen"] and not automatic.get("chosen_surfaces")


@pytest.mark.parametrize(
    "invalid",
    [
        {"box": [90, 5, 100, 20], "colour": "#112233"},
        {"box": [20, 5, 10, 20], "colour": "#112233"},
        {"box": [5, 5, 20, 20], "colour": "#11223Z"},
        {"box": [5, 5, 20, 20], "colour": "#112233;bad"},
        {"box": [5, 5, 20, 20], "colour": "#112233", "radius": -1},
        {"box": [5, 5, 20, 20], "colour": "#112233", "radius": 1.5},
        {"box": [5, 5, 15, 15], "colour": "#112233", "radius": [0, 6, 0, 0]},
        {"points": [[0, 0], [100, 0], [0, 20]], "colour": "#112233"},
        {"box": [0, 0, 96, 64], "gradient": {"from": [0, 0], "to": [0, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]]}},
    ],
)
def test_invalid_later_surface_leaves_reviewed_stage_unchanged(catalog_root, tmp_path, monkeypatch, invalid):
    identity, stage, _, _ = _prepared(catalog_root, tmp_path, monkeypatch)
    before = _snapshot(stage)
    with pytest.raises(ProjectError):
        example.run(
            identity,
            "background",
            None,
            None,
            None,
            colour="#ABCDEF",
            surfaces=[json.dumps({"box": [5, 5, 20, 20], "colour": "#102030"}), json.dumps(invalid)],
        )
    assert _snapshot(stage) == before
    assert example.run(identity, None, None, None, None)["reviewed"]


@pytest.mark.parametrize("radius", [-1, 27])
def test_invalid_canvas_radius_keeps_review_and_complete_outputs(catalog_root, tmp_path, monkeypatch, radius):
    identity, stage, _, _ = _prepared(catalog_root, tmp_path, monkeypatch)
    before = _snapshot(stage)
    with pytest.raises(ProjectError, match="radius"):
        example.run(identity, "canvas", None, "4,6,92,58", None, radius=radius)
    assert _snapshot(stage) == before
    assert example.run(identity, None, None, None, None)["reviewed"]


def test_radius_requires_an_identified_canvas_and_explicit_box(catalog_root, tmp_path, monkeypatch):
    identity, stage, _, _ = _prepared(catalog_root, tmp_path, monkeypatch)
    before = _snapshot(stage)
    for identified, action, box in ((None, "canvas", "0,0,96,64"), (identity, "canvas", None), (identity, "background", "0,0,96,64")):
        with pytest.raises(ProjectError, match="radius"):
            example.run(identified, action, None, box, None, radius=0)
    assert _snapshot(stage) == before


def test_explicit_radius_mattes_only_corner_exterior_and_zero_restores_exact_crop(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, source, raw = _prepared(catalog_root, tmp_path, monkeypatch)
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    raw_digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    box = (4, 6, 92, 58)
    with Image.open(source) as original:
        exact = original.crop(box).convert("RGB")
    example.run(identity, "canvas", None, "4,6,92,58", None)
    with Image.open(stage / constants.CANVAS_FILE) as output:
        assert output.size == exact.size and output.tobytes() == exact.tobytes()
    app.main(["example", identity, "canvas", "--box", "4,6,92,58", "--radius", "12", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["box"] == list(box) and result["chosen"]
    cleanup = result["frame_cleanup"]
    assert set(cleanup["corners"].values()) == {12} and not cleanup.get("uncertain")
    assert result["reviewed"] is None and "canvas-background" in result["pending"]
    with Image.open(stage / constants.CANVAS_FILE) as output:
        assert output.mode == "RGB" and output.size == exact.size
        assert all(output.getpixel(point) == (255, 255, 255) for point in ((0, 0), (87, 0), (0, 51), (87, 51)))
        assert output.crop((12, 0, 76, 52)).tobytes() == exact.crop((12, 0, 76, 52)).tobytes()
        assert output.crop((0, 12, 88, 40)).tobytes() == exact.crop((0, 12, 88, 40)).tobytes()
    record = json.loads((stage / example_staging.STAGE_FILE).read_text())
    assert record["targets"]["canvas-content"]["frame_cleanup"] == cleanup
    zero = example.run(identity, "canvas", None, "4,6,92,58", None, radius=0)
    assert set(zero["frame_cleanup"]["corners"].values()) == {0}
    with Image.open(stage / constants.CANVAS_FILE) as output:
        assert output.mode == "RGB" and output.tobytes() == exact.tobytes()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_digest
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == raw_digest


@pytest.mark.parametrize("action", ["background", "canvas"])
def test_failed_choice_generation_keeps_old_png_and_replays_all_retry_arguments(catalog_root, tmp_path, monkeypatch, capsys, action):
    identity, stage, _, _ = _prepared(catalog_root, tmp_path, monkeypatch)
    filename = constants.BACKGROUND_FILE if action == "background" else constants.CANVAS_FILE
    old_image = (stage / filename).read_bytes()
    original_save = Image.Image.save

    def fail(*args, **kwargs):
        raise OSError("simulated image encoding failure")

    choices = (
        {
            "colour": "#abcdef",
            "surfaces": [
                json.dumps({"box": [8, 8, 70, 50], "colour": "#d02030"}),
                json.dumps({"box": [40, 20, 90, 60], "colour": "#2468ac", "radius": 8}),
            ],
        }
        if action == "background"
        else {"radius": 12}
    )
    box = "4,6,92,58" if action == "canvas" else None
    monkeypatch.setattr(Image.Image, "save", fail)
    with pytest.raises(ProjectError, match="could not write"):
        example.run(identity, action, None, box, None, **choices)
    state = example.run(identity, None, None, None, None)
    assert state["reviewed"] is None and state["generation_incomplete"]["action"] == action
    assert (stage / filename).read_bytes() == old_image
    with pytest.raises(ProjectError, match="generation is incomplete"):
        example.run(identity, "review", None, None, None)
    retry = _retry(state)
    if action == "background":
        assert retry.count("--surface") == 2 and retry[retry.index("--colour") + 1] == "#ABCDEF"
    else:
        assert retry[retry.index("--radius") + 1] == "12" and retry[retry.index("--box") + 1] == box
    monkeypatch.setattr(Image.Image, "save", original_save)
    app.main([*retry, "--json"])
    recovered = json.loads(capsys.readouterr().out)
    assert "generation_incomplete" not in recovered and not (stage / example_transaction.GENERATION_FILE).exists()
    if action == "background":
        assert recovered["chosen_surfaces"] == [
            {"box": [8, 8, 70, 50], "colour": "#D02030", "radius": [0, 0, 0, 0]},
            {"box": [40, 20, 90, 60], "colour": "#2468AC", "radius": [8, 8, 8, 8]},
        ]
        with Image.open(stage / filename) as output:
            assert output.getpixel((0, 0)) == (171, 205, 239) and output.getpixel((60, 40)) == (36, 104, 172)
    else:
        assert recovered["box"] == [4, 6, 92, 58] and set(recovered["frame_cleanup"]["corners"].values()) == {12}
        with Image.open(stage / filename) as output:
            assert output.mode == "RGB" and output.size == (88, 52) and output.getpixel((0, 0)) == (255, 255, 255)


def test_polygon_and_gradient_retry_preserves_shapes_order_and_effective_metadata(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, source, raw = _prepared(catalog_root, tmp_path, monkeypatch)
    originals = {path: path.read_bytes() for path in (source, raw, stage / constants.CANVAS_FILE)}
    old_background = (stage / constants.BACKGROUND_FILE).read_bytes()
    surfaces = [
        {"box": [0, 0, 96, 64], "gradient": {"from": [0.5, 0.5], "to": [95.5, 0.5], "stops": [[0, "#000000"], [1, "#ffffff"]]}},
        {"points": [[20, 10], [80, 10], [20, 50]], "colour": "#123456"},
    ]
    original_save = Image.Image.save

    def fail(*args, **kwargs):
        raise OSError("simulated mixed-surface encoding failure")

    monkeypatch.setattr(Image.Image, "save", fail)
    with pytest.raises(ProjectError, match="could not write background image"):
        example.run(identity, "background", None, None, None, colour="#abcdef", surfaces=[json.dumps(surface) for surface in surfaces])
    state = example.run(identity, None, None, None, None)
    assert state["reviewed"] is None and (stage / constants.BACKGROUND_FILE).read_bytes() == old_background
    retry = _retry(state)
    normalized = [
        {
            "box": [0, 0, 96, 64],
            "radius": [0, 0, 0, 0],
            "gradient": {"from": [0.5, 0.5], "to": [95.5, 0.5], "stops": [[0, "#000000"], [1, "#FFFFFF"]]},
        },
        {"points": [[20, 10], [80, 10], [20, 50]], "colour": "#123456"},
    ]
    assert [json.loads(retry[index + 1]) for index, value in enumerate(retry) if value == "--surface"] == normalized
    assert retry[retry.index("--colour") + 1] == "#ABCDEF"
    monkeypatch.setattr(Image.Image, "save", original_save)
    app.main([*retry, "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["chosen"] and result["chosen_colour"] == "#ABCDEF" and result["chosen_surfaces"] == normalized
    assert result["kind"] == "image" and result["varies_across"] and result["varies_down"]
    assert result["colour"] != result["chosen_colour"] and result["reviewed"] is None
    assert "generation_incomplete" not in result and not (stage / example_transaction.GENERATION_FILE).exists()
    assert result["pending"] == [] and result["layers_kept"] == sorted(set(result["captured"]) & {f"canvas-{role}" for role in constants.LAYERS})
    stored = json.loads((stage / example_staging.STAGE_FILE).read_text())["targets"]["canvas-background"]
    assert all(stored[key] == result[key] for key in ("chosen_colour", "chosen_surfaces", "kind", "varies_across", "varies_down", "colour"))
    with Image.open(stage / constants.BACKGROUND_FILE) as output:
        assert output.mode == "RGB" and output.size == (96, 64)
        assert output.getpixel((0, 0)) == (0, 0, 0) and output.getpixel((95, 0)) == (255, 255, 255)
        assert output.getpixel((30, 20)) == (18, 52, 86)
        midpoint = output.getpixel((47, 60))
        assert midpoint[0] == midpoint[1] == midpoint[2] and 120 <= midpoint[0] <= 130
    assert {path: path.read_bytes() for path in originals} == originals
