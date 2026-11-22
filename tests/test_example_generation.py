import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.example import transaction as example_transaction
from spotultra.core import storage
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.design import constants
from spotultra.errors import ProjectError


def _settled(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (64, 48), (245, 247, 251))
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, 25, 15), fill=(30, 60, 140))
    path = tmp_path / "generation.png"
    image.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,64,48", None)
    example.run(identity, "background", None, None, None)
    for role in constants.LAYERS:
        example.run(identity, "layers", None, "0,0,32,20" if role == "header" else "none", role)
    example.run(identity, "layers", None, None, "header", exclude="2,2,4,4")
    example.run(identity, "layers", None, None, "header", names='{"title": null, "subtitle": null}')
    mark = [4, 4, 26, 16]
    header = {"box": mark, "surface": {"background": None, "border": None, "radius": 0}, "items": [{"id": "mark", "kind": "image", "box": mark, "logo": False}]}
    example.run(identity, "layers", None, None, "header", design=json.dumps([header]))
    stage = catalog_examples.example_stage(catalog_root, identity)
    record = example_staging.manifest(stage)
    record["analysis"] = {"warnings": [], "proof": {"nested": [1, 2, 3]}}
    example_staging.write(stage, record)
    example.run(identity, "review", None, None, None)
    return identity, stage


def _fail_save(monkeypatch, stage):
    original = Image.Image.save

    def fail(image, path, *args, **kwargs):
        assert example_staging.REVIEWED not in example_staging.manifest(stage)
        assert (stage / example_transaction.GENERATION_FILE).is_file()
        raise OSError("simulated encoder failure")

    monkeypatch.setattr(Image.Image, "save", fail)
    return original


def test_failed_layer_generation_keeps_committed_choices_and_cannot_be_reviewed(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    before = example_staging.manifest(stage)
    original_image = (stage / "canvas-header.png").read_bytes()
    original_save = _fail_save(monkeypatch, stage)

    with pytest.raises(ProjectError, match="could not write layer image: simulated encoder failure"):
        example.run(identity, "layers", None, None, "header", add="40,4,55,15")

    failed = example_staging.manifest(stage)
    assert failed["targets"]["canvas-header"]["regions"] == [[0, 0, 32, 20], [40, 4, 55, 15]]
    assert failed["targets"]["canvas-header"]["excludes"] == [[2, 2, 4, 4]]
    assert failed["analysis"] == before["analysis"]
    assert (stage / "canvas-header.png").read_bytes() == original_image
    state = example_state.state(catalog_root, identity)
    assert state["reviewed"] is None and state["generation_incomplete"]["action"] == "layers"
    assert f"example {identity} render" in state["next"]
    for action in ["review", "measure"]:
        with pytest.raises(ProjectError, match="image generation is incomplete"):
            example.run(identity, action, None, None, None)
    assert example.run(identity, "measure", None, None, None, raw_image=True)["image"] == "raw"

    monkeypatch.setattr(Image.Image, "save", original_save)
    rendered = example.run(identity, "render", None, None, None)
    after = example_staging.manifest(stage)
    assert not (stage / example_transaction.GENERATION_FILE).exists()
    assert "generation_incomplete" not in rendered
    assert after["analysis"] == before["analysis"]
    assert after["targets"]["canvas-header"]["regions"] == failed["targets"]["canvas-header"]["regions"]
    assert after["targets"]["canvas-header"]["excludes"] == [[2, 2, 4, 4]]
    example.run(identity, "review", None, None, None)


def test_canvas_generation_failure_preserves_complete_old_file_and_retries_recorded_box(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    before = (stage / constants.CANVAS_FILE).read_bytes()
    original_save = _fail_save(monkeypatch, stage)

    with pytest.raises(ProjectError, match="could not write canvas image: simulated encoder failure"):
        example.run(identity, "canvas", None, "1,1,63,47", None)

    assert (stage / constants.CANVAS_FILE).read_bytes() == before
    assert example_staging.manifest(stage).get(example_staging.REVIEWED) is None
    state = example_state.state(catalog_root, identity)
    assert "canvas --box 1,1,63,47" in state["next"]
    with pytest.raises(ProjectError, match="image generation is incomplete"):
        example.run(identity, "background", None, None, None)
    with pytest.raises(ProjectError, match="image generation is incomplete"):
        example.run(identity, "review", None, None, None)

    monkeypatch.setattr(Image.Image, "save", original_save)
    result = example.run(identity, "canvas", None, "1,1,63,47", None)
    assert result["box"] == [1, 1, 63, 47] and "canvas-background" in result["pending"]
    assert not (stage / example_transaction.GENERATION_FILE).exists()
    with Image.open(stage / constants.CANVAS_FILE) as canvas:
        assert canvas.size == (62, 46)


def test_failed_header_asset_write_preserves_interpretation_and_can_retry(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    header = example_staging.manifest(stage)["targets"]["canvas-header"]
    asset = stage / next(iter(header["header_assets"]))
    previous = asset.read_bytes()
    atomic_write = storage.atomic_write

    def fail(path, data):
        if path == asset:
            raise OSError("simulated header write failure")
        atomic_write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "atomic_write", fail)
        with pytest.raises(ProjectError, match="could not write header image asset: simulated header write failure"):
            example.run(identity, "render", None, None, None)

    assert asset.read_bytes() == previous
    assert example_staging.manifest(stage)["targets"]["canvas-header"] == header
    assert example_state.state(catalog_root, identity)["generation_incomplete"]["action"] == "render"
    with pytest.raises(ProjectError, match="image generation is incomplete"):
        example.run(identity, "review", None, None, None)
    assert not example.run(identity, "render", None, None, None)["undecided"]
    assert example.run(identity, "review", None, None, None)["reviewed"]
    assert example_staging.manifest(stage)["targets"]["canvas-header"]["design"] == header["design"]
    assert not (stage / example_transaction.GENERATION_FILE).exists()


def test_background_generation_failure_is_not_recoverable_as_semantic_render(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    canvas_bytes = (stage / constants.CANVAS_FILE).read_bytes()
    background_bytes = (stage / constants.BACKGROUND_FILE).read_bytes()
    original_save = _fail_save(monkeypatch, stage)

    with pytest.raises(ProjectError, match="could not write background image: simulated encoder failure"):
        example.run(identity, "background", None, None, None)

    assert (stage / constants.BACKGROUND_FILE).read_bytes() == background_bytes
    state = example_state.state(catalog_root, identity)
    assert state["generation_incomplete"]["action"] == "background" and " background`" in state["next"]
    with pytest.raises(ProjectError, match="image generation is incomplete"):
        example.run(identity, "render", None, None, None)

    monkeypatch.setattr(Image.Image, "save", original_save)
    result = example.run(identity, "background", None, None, None)
    assert not (stage / example_transaction.GENERATION_FILE).exists()
    assert (stage / constants.CANVAS_FILE).read_bytes() == canvas_bytes
    layers = {name for name, target in example_staging.targets().items() if target["step"] == "layers"}
    assert not layers & set(result["pending"]) and set(result["layers_kept"]) <= layers and result["layers_kept"]


def test_review_rejects_a_missing_captured_file(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    (stage / "canvas-header.png").unlink()
    with pytest.raises(ProjectError, match="review requires every captured image file; these are missing:\ncanvas-header"):
        example.run(identity, "review", None, None, None)
    assert example_state.state(catalog_root, identity)["reviewed"] is None


def test_stage_publication_uses_atomic_text_and_preserves_old_json_on_failure(catalog_root, tmp_path, monkeypatch):
    _, stage = _settled(catalog_root, tmp_path, monkeypatch)
    path = stage / example_staging.STAGE_FILE
    original = path.read_bytes()

    def fail(destination, text):
        assert destination == path and json.loads(text)["proof"] == "new"
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(storage, "atomic_text", fail)
    with pytest.raises(ProjectError, match="could not write image stage: simulated replacement failure"):
        example_staging.write(stage, {"proof": "new"})
    assert path.read_bytes() == original


def test_removing_the_last_captured_layer_can_resume_interrupted_deletion(catalog_root, tmp_path, monkeypatch):
    identity, stage = _settled(catalog_root, tmp_path, monkeypatch)
    header = stage / "canvas-header.png"
    original_unlink = Path.unlink

    def fail(path, *args, **kwargs):
        if path == header:
            assert example_staging.REVIEWED not in example_staging.manifest(stage)
            raise OSError("simulated delete failure")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail)
    with pytest.raises(ProjectError, match="could not discard image: simulated delete failure"):
        example.run(identity, "layers", None, "none", "header")
    record = example_staging.manifest(stage)
    assert all(record["targets"][name]["status"] == "absent" for name, spec in example_staging.targets().items() if spec["step"] == "layers")
    assert header.is_file() and " render`" in example_state.state(catalog_root, identity)["next"]

    monkeypatch.setattr(Path, "unlink", original_unlink)
    result = example.run(identity, "render", None, None, None)
    assert result["wrote"] == [] and not result["pending"]
    assert not header.exists() and not (stage / example_transaction.GENERATION_FILE).exists()
    example.run(identity, "review", None, None, None)
