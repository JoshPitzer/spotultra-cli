import json

from PIL import Image, ImageDraw

from spotultra.cli import app
from spotultra.core.catalog import examples as catalog_examples

TITLE = [20, 15, 180, 35]


GROUP = [260, 70, 480, 150]


FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "11pt", "fontWeight": "bold", "transform": "none", "character_spacing": ""}


def _cli(capsys, *args):
    app.main([*args, "--json"])
    output = capsys.readouterr()
    assert not output.err
    return json.loads(output.out)


def _choice():
    return [
        {
            "box": GROUP,
            "surface": {"background": [261, 140, 479, 149], "border": None, "radius": 4},
            "items": [
                {"id": "publication_mark", "kind": "image", "box": [270, 90, 290, 110], "logo": False},
                {
                    "id": "publication_label",
                    "kind": "text",
                    "box": [300, 80, 465, 100],
                    "alignment": "center",
                    "typography": FONT,
                    "content": {"text": "Published"},
                },
                {
                    "id": "publication_time",
                    "kind": "text",
                    "box": [300, 115, 465, 135],
                    "alignment": "center",
                    "typography": FONT,
                    "content": {"intent": "latest publication time", "binding": None, "preview": "Sample publication time"},
                },
            ],
        }
    ]


def _stage(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    source = tmp_path / "header-example.png"
    image = Image.new("RGB", (500, 200), "#EFF1F5")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 499, 49), fill="#4433BB")
    draw.rectangle((TITLE[0], TITLE[1], TITLE[2] - 1, TITLE[3] - 1), fill="#FCFDFE")
    draw.rectangle((GROUP[0], GROUP[1], GROUP[2] - 1, GROUP[3] - 1), fill="#4433BB")
    draw.ellipse((271, 91, 289, 109), outline="#FCFDFE", width=2)
    draw.line((280, 94, 280, 101, 285, 101), fill="#FCFDFE", width=2)
    for box in ([300, 80, 465, 100], [300, 115, 465, 135]):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#FCFDFE")
    image.save(source)
    identity = _cli(capsys, "example", "--file", str(source))["example"]
    _cli(capsys, "example", identity, "canvas", "--box", "0,0,500,200")
    _cli(capsys, "example", identity, "background")
    for layer in ("navigation", "figures", "slicers", "chart-area", "controls"):
        _cli(capsys, "example", identity, "layers", "--layer", layer, "--box", "none")
    _cli(capsys, "example", identity, "layers", "--layer", "header", "--regions", json.dumps([[10, 5, 220, 45], GROUP]))
    _cli(capsys, "example", identity, "layers", "--layer", "header", "--elements", json.dumps([TITLE, GROUP]))
    _cli(capsys, "example", identity, "layers", "--layer", "header", "--names", json.dumps({"title": TITLE, "subtitle": None}))
    _cli(capsys, "example", identity, "layers", "--layer", "header", "--typography", json.dumps({"title": {**FONT, "fontSize": "18pt"}}))
    return identity, catalog_examples.example_stage(catalog_root, identity), source.read_bytes()


def _record(capsys, identity):
    return _cli(capsys, "example", identity, "layers", "--layer", "header", "--design", json.dumps(_choice()))
