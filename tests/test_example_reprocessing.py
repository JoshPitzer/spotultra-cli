import json

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.core.catalog import examples as catalog_examples


@pytest.mark.parametrize("restart", ["canvas", "background"])
def test_reprocessing_an_earlier_step_requests_fresh_layer_detection(catalog_root, tmp_path, monkeypatch, restart):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (640, 400), (254, 254, 254))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 639, 39), fill=(30, 40, 90))
    draw.rectangle((20, 10, 240, 29), fill=(254, 254, 254))
    draw.rectangle((20, 100, 619, 369), fill=(245, 245, 249))
    shared = tmp_path / "report.png"
    image.save(shared)
    identity = example.run(None, None, str(shared), None, None)["example"]
    for action in ("canvas", "background", "layers"):
        example.run(identity, action, None, None, None)
    stage = catalog_examples.example_stage(catalog_root, identity)
    assert "layers_run" in json.loads((stage / example_staging.STAGE_FILE).read_text())
    result = example.run(identity, restart, None, None, None)
    if restart == "canvas":
        result = example.run(identity, "background", None, None, None)
    assert f"`spotultra example {identity} layers`" in result["next"]
    record = json.loads((stage / example_staging.STAGE_FILE).read_text())
    assert "layers_run" not in record and "warnings" not in record
    assert all(result["targets"][name] == "pending" for name, target in example_staging.targets().items() if target["step"] == "layers")
