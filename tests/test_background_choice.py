import json

import pytest
from PIL import Image, ImageDraw

from spotultra.cli import app
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.example import transaction as example_transaction
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.design import constants
from spotultra.errors import ProjectError


def _prepared(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (96, 64), (245, 247, 251))
    ImageDraw.Draw(image).rectangle((10, 10, 50, 20), fill=(30, 60, 140))
    shared = tmp_path / "reference.png"
    image.save(shared)
    identity = example.run(None, None, str(shared), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,96,64", None)
    example.run(identity, "background", None, None, None)
    for role in constants.LAYERS:
        example.run(identity, "layers", None, "0,0,60,30" if role == "header" else "none", role)
    example.run(identity, "layers", None, None, "header", names='{"title": null, "subtitle": null}')
    mark = [10, 10, 51, 21]
    header = {"box": mark, "surface": {"background": None, "border": None, "radius": 0}, "items": [{"id": "mark", "kind": "image", "box": mark, "logo": False}]}
    example.run(identity, "layers", None, None, "header", design=json.dumps([header]))
    example.run(identity, "review", None, None, None)
    return identity, catalog_examples.example_stage(catalog_root, identity)


def test_cli_chosen_background_records_colour_and_keeps_the_captured_layers(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage = _prepared(catalog_root, tmp_path, monkeypatch)
    canvas = (stage / constants.CANVAS_FILE).read_bytes()
    app.main(["example", identity, "background", "--colour", "#e1e3e7", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["chosen"] and result["colour"] == "#E1E3E7" and result["kind"] == "colour"
    assert (
        result["reviewed"] is None
        and result["pending"] == []
        and result["layers_kept"] == sorted(set(result["captured"]) & {f"canvas-{role}" for role in constants.LAYERS})
    )
    with Image.open(stage / constants.BACKGROUND_FILE) as image:
        assert image.mode == "RGB" and image.size == (96, 64)
        assert image.getextrema() == ((225, 225), (227, 227), (231, 231))
    record = example_staging.manifest(stage)
    assert record["targets"]["canvas-background"]["chosen"]
    assert (stage / "canvas-header.png").exists() and "canvas-header.png" in result["layers_wrote"]
    assert (stage / constants.CANVAS_FILE).read_bytes() == canvas
    automatic = example.run(identity, "background", None, None, None)
    assert not automatic["chosen"] and automatic["colour"] == "#F5F7FB"


def test_failed_chosen_background_retains_atomic_output_and_explicit_retry(catalog_root, tmp_path, monkeypatch):
    identity, stage = _prepared(catalog_root, tmp_path, monkeypatch)
    background = (stage / constants.BACKGROUND_FILE).read_bytes()
    original = Image.Image.save

    def fail(*args, **kwargs):
        raise OSError("encoder unavailable")

    monkeypatch.setattr(Image.Image, "save", fail)
    with pytest.raises(ProjectError, match="could not write background image"):
        example.run(identity, "background", None, None, None, colour="#abcdef")
    state = example_state.state(catalog_root, identity)
    assert state["reviewed"] is None
    assert state["generation_incomplete"]["colour"] == "#ABCDEF"
    assert "background --colour '#ABCDEF'" in state["next"]
    assert (stage / constants.BACKGROUND_FILE).read_bytes() == background
    with pytest.raises(ProjectError, match="image generation is incomplete"):
        example.run(identity, "review", None, None, None)
    monkeypatch.setattr(Image.Image, "save", original)
    example.run(identity, "background", None, None, None, colour="#ABCDEF")
    assert not (stage / example_transaction.GENERATION_FILE).exists()


@pytest.mark.parametrize("colour", ["red", "#123", "#12345Z", "#FFFFFF;bad", ""])
def test_invalid_background_colour_preserves_reviewed_state(catalog_root, tmp_path, monkeypatch, colour):
    identity, stage = _prepared(catalog_root, tmp_path, monkeypatch)
    before = {name: (stage / name).read_bytes() for name in (example_staging.STAGE_FILE, constants.BACKGROUND_FILE)}
    with pytest.raises(ProjectError, match="colour"):
        example.run(identity, "background", None, None, None, colour=colour)
    assert {name: (stage / name).read_bytes() for name in before} == before
    assert not (stage / example_transaction.GENERATION_FILE).exists()


def test_colour_option_requires_an_identified_background_action(monkeypatch):
    monkeypatch.setattr(catalog_roots, "data_folder", lambda *args: pytest.fail("invalid option must be refused before catalog resolution"))
    with pytest.raises(ProjectError, match="--colour requires"):
        example.run(None, None, None, None, None, colour="#FFFFFF")
    with pytest.raises(ProjectError, match="--colour requires"):
        example.run("known", "layers", None, None, "header", colour="#FFFFFF")
