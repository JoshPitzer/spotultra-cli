import json

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import prebound_catalog, staged_slicer, staged_visual, template_rules

from spotultra.commands.design.example import arrangement as example_arrangement
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.templates import from_example, report_template
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import ProjectError

NAVIGATION = [[20, 20, 180, 60], [200, 20, 360, 60]]
SLICERS = [[20, 100, 220, 180], [250, 100, 450, 180], [20, 210, 450, 390]]
FILLS = ["#FFFFFF", "#C8DDEB", "#E9E5F2"]
MODES = ["dropdown", "list", "tiles"]


def _stage(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (800, 600), "#F0F1F2")
    draw = ImageDraw.Draw(image)
    for box, fill in zip(NAVIGATION, ("#324456", "#91BBE2"), strict=True):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
    for box, fill in zip(SLICERS, FILLS, strict=True):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
    for row in range(2):
        for column in range(3):
            x, y = 35 + column * 130, 235 + row * 65
            draw.rectangle((x, y, x + 109, y + 44), fill="#FFFFFF", outline="#8492A0")
    source = tmp_path / "reference.png"
    image.save(source)
    identity = example.run(None, None, str(source), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,800,600", None)
    example.run(identity, "background", None, None, None, colour="#F0F1F2")
    for layer in ("header", "figures", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", layer)
    for layer, boxes in (("navigation", NAVIGATION), ("slicers", SLICERS)):
        example.run(identity, "layers", None, None, layer, regions=json.dumps(boxes))
        example.run(identity, "layers", None, None, layer, chosen_elements=json.dumps(boxes))
    return identity


def _choose(identity):
    example.run(identity, "layers", None, None, "navigation", design=json.dumps({"normal": NAVIGATION[0], "selected": NAVIGATION[1]}))
    slicers = [
        staged_slicer(box, mode, layout={"rows": 2, "columns": 3, "gap": 12} if mode == "tiles" else None) for box, mode in zip(SLICERS, MODES, strict=True)
    ]
    example.run(identity, "layers", None, None, "slicers", design=json.dumps(slicers))


def _visuals(built, tmp_path):
    return [json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]


def test_review_requires_client_design_choices_and_invalid_choices_write_nothing(catalog_root, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    state = example_state.state(catalog_root, identity)
    assert state["undecided"] == ["navigation", "slicers"]
    assert "--design" in state["next"]
    assert state["design_choices"]["navigation"]["state_samples"] == {"normal": None, "selected": None}
    assert [item["element"] for item in state["design_choices"]["navigation"]["value"]["items"]] == NAVIGATION
    assert len(state["design_choices"]["slicers"]["value"]) == 3
    with pytest.raises(ProjectError, match="review comes after design choices"):
        example.run(identity, "review", None, None, None)
    path = catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE
    before = path.read_bytes()
    for layer, wrong in (("navigation", {"normal": NAVIGATION[0], "selected": NAVIGATION[0]}), ("slicers", [])):
        with pytest.raises(ProjectError, match="--design"):
            example.run(identity, "layers", None, None, layer, design=json.dumps(wrong))
        assert path.read_bytes() == before


def test_reviewed_mixed_slicer_design_flows_through_template_and_real_report(catalog_root, project_dir, report_dir, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    raw = catalog_examples.example_raw(catalog_root, catalog_examples.examples(catalog_root)[0])
    original = raw.read_bytes()
    _choose(identity)
    example.run(identity, "review", None, None, None)
    made = report_template.run("new", None, name="Mixed reference", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    template = settings.report_template_in(folder)
    slicers = [slot for slot in template["layout"]["slots"] if slot["role"] == "slicer"]
    assert [slot["slicer"]["mode"] for slot in slicers] == MODES
    assert [slot["slicer"]["container"]["background"][0]["properties"]["color"]["solid"] for slot in slicers] == FILLS
    assert "background" not in template["styles"]["slicer"]["container"]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text(
        "name: New Report\npages:\n  - name: First\n"
        "    slicers: ['Customer[Segment] \"A\"', 'Customer[Segment] \"B\"', 'Customer[Segment] \"C\"']\n  - name: Second\n"
    )
    built = writer.write(
        writer.load(report_dir / "report.yaml"),
        model,
        tmp_path / "out",
        template,
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
    )
    visuals = _visuals(built, tmp_path)
    filters = sorted((item for item in visuals if "licer" in item["visual"]["visualType"]), key=lambda item: (item["position"]["y"], item["position"]["x"]))
    assert [item["visual"]["visualType"] for item in filters] == ["slicer", "slicer", "advancedSlicerVisual"]
    fills = [item["visual"]["visualContainerObjects"]["background"][0]["properties"]["color"]["solid"]["color"]["expr"]["Literal"]["Value"] for item in filters]
    assert fills == [f"'{fill}'" for fill in FILLS]
    grid = filters[2]["visual"]["objects"]["layout"][0]["properties"]
    assert {key: grid[key]["expr"]["Literal"]["Value"] for key in ("rowCount", "columnCount", "cellPadding")} == {
        "rowCount": "2D",
        "columnCount": "3D",
        "cellPadding": "12D",
    }
    before = {path.name: path.read_bytes() for path in folder.glob("*.yaml")}
    report_template.run("set", made["report_template"], staged=identity)
    assert {path.name: path.read_bytes() for path in folder.glob("*.yaml")} == before
    assert raw.read_bytes() == original


def test_render_preserves_valid_choices_and_changed_references_require_new_review(catalog_root, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    _choose(identity)
    example.run(identity, "review", None, None, None)
    before = example_state.state(catalog_root, identity)["design_choices"]
    example.run(identity, "render", None, None, None)
    state = example_state.state(catalog_root, identity)
    assert state["undecided"] == [] and state["reviewed"] is None
    assert {key: value["recorded"] for key, value in state["design_choices"].items()} == {key: value["recorded"] for key, value in before.items()}
    example.run(identity, "review", None, None, None)
    example.run(identity, "layers", None, None, "navigation", chosen_elements=json.dumps([NAVIGATION[0]]))
    state = example_state.state(catalog_root, identity)
    assert state["undecided"] == ["navigation"] and state["reviewed"] is None
    with pytest.raises(ProjectError, match="not staged and reviewed"):
        report_template.run("new", None, name="Unreviewed", staged=identity)
    assert all(item["name"] != "Unreviewed" for item in catalog_records.report_templates(catalog_root))


@pytest.mark.parametrize("mode", ["tiles", "menu"])
def test_preview_uses_each_slots_reviewed_mode_instead_of_fixed_stand_in_modes(mode):
    pool = {
        "name": "Preview",
        "pages": [{"name": "Overview"}],
        "slicers": ['Customer[Segment] dropdown "Label"'],
        "figures": ["Revenue"],
        "visuals": [{"text": "Body"}],
    }
    held = slots.read([{"role": "slicer", "x": 0, "y": 0, "width": 100, "height": 100, "slicer": {"mode": mode}}])
    template = catalog_packaged.shipped_report_template()
    if mode == "menu":
        template["rules"]["slicers"]["modes"]["menu"] = template["rules"]["slicers"]["modes"]["tiles"]
    _, bound = prebound_catalog(registry=template["visuals"], modes=template["rules"]["slicers"]["modes"])
    composed = preview_assembly.composed(pool, held, bound, template["rules"], bound.registry)
    assert len(composed["pages"][0]["slicers"]) == 1
    expected = bound.describe("slicer_tiles_text")["definition"].replace(" tiles", "", 1)
    assert composed["pages"][0]["slicers"][0] == expected


def test_unobserved_navigation_states_preserve_the_source_style():
    held = catalog_packaged.shipped_report_template()["styles"]["navigation"]["objects"]
    assert from_example._navigation_look(held, {"normal": None, "selected": None}) == held
    normal = {"fill": "#AABBCC", "plain": False, "ink": "#112233", "outline": None}
    changed = from_example._navigation_look(held, {"normal": normal, "selected": None})
    for key, entries in held.items():
        selected = [entry for entry in entries if entry.get("selector") == {"id": "selected"}]
        assert [entry for entry in changed[key] if entry.get("selector") == {"id": "selected"}] == selected
    assert next(entry for entry in changed["outline"] if entry.get("selector") == {"id": "default"})["properties"]["show"] is False


def test_observed_slicer_without_outline_disables_the_inherited_border(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    settings.set_values(folder, {"styles": {"slicer": {"container": {"border": [{"properties": {"show": True, "color": {"solid": "#FF0000"}}}]}}}})
    from_example.arrange(
        folder,
        {
            "example": "reference",
            "size": (1280, 720),
            "colour": None,
            "background": None,
            "text_runs": {},
            "palette": [],
            "navigation": None,
            "regions": {"slicer": [(24, 100, 224, 180)]},
            "slicers": [{"box": [24, 100, 224, 180], "style": {"mode": "dropdown", "objects": {}, "container": {"border": [{"properties": {"show": False}}]}}}],
        },
    )
    template = settings.report_template_in(folder)
    assert template["styles"]["slicer"]["container"]["border"][0]["properties"]["show"] is True
    assert template["layout"]["slots"][0]["slicer"]["container"]["border"] == [{"properties": {"show": False}}]


def test_native_navigation_accepts_measured_edge_samples_without_changing_outer_geometry(catalog_root, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    outer = [20, 20, 360, 60]
    example.run(identity, "layers", None, None, "navigation", regions=json.dumps([outer]))
    example.run(identity, "layers", None, None, "navigation", chosen_elements=json.dumps([outer]))
    choices = {"normal": NAVIGATION[0], "selected": NAVIGATION[1]}
    result = example.run(identity, "layers", None, None, "navigation", design=json.dumps(choices))
    samples = [item for item in result["design_choices"]["navigation"]["candidates"] if "parent" in item]
    assert {tuple(item["box"]) for item in samples} == {tuple(box) for box in NAVIGATION}
    assert all(item["parent"] == outer for item in samples)
    assert result["design_choices"]["navigation"]["recorded"] == choices
    example.run(identity, "layers", None, None, "slicers", design=json.dumps([staged_slicer(box) for box in SLICERS]))
    example.run(identity, "review", None, None, None)
    assert example_arrangement.arrangement(catalog_root, identity)["regions"]["navigation"] == [tuple(outer)]
    example.run(identity, "render", None, None, None)
    assert example_state.state(catalog_root, identity)["design_choices"]["navigation"]["recorded"] == choices
    stage = catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE
    before = stage.read_bytes()
    with pytest.raises(ProjectError, match="within a current navigation element"):
        example.run(identity, "layers", None, None, "navigation", design=json.dumps({"normal": None, "selected": [0, 0, 10, 10]}))
    assert stage.read_bytes() == before
    example.run(identity, "layers", None, None, "navigation", chosen_elements="[[20,20,340,60]]")
    assert example_state.state(catalog_root, identity)["undecided"] == ["navigation"]


def test_client_can_correct_palette_with_cli_and_regenerate_without_editing_template(catalog_root, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    _choose(identity)
    example.run(identity, "layers", None, "480,100,780,550", "chart-area")
    example.run(identity, "layers", None, None, "chart-area", chosen_elements="[[480,100,780,550]]")
    example.run(identity, "layers", None, None, "chart-area", design=json.dumps([staged_visual([480, 100, 780, 550])]))
    chosen = ["#CC6600", "#2255AA"]
    state = example.run(identity, "layers", None, None, "chart-area", palette=json.dumps(["#cc6600", "#2255AA", "#CC6600"]))
    assert state["palette"] == {"value": chosen, "source": "chosen"}
    example.run(identity, "review", None, None, None)
    made = report_template.run("new", None, name="Reviewed palette", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    assert settings.report_template_in(folder)["theme"]["data_colors"] == chosen
    example.run(identity, "render", None, None, None)
    assert example_state.state(catalog_root, identity)["palette"] == {"value": chosen, "source": "chosen"}
    before = (catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE).read_bytes()
    for wrong in ('"#FFFFFF"', "[12]", '["bad"]'):
        with pytest.raises(ProjectError):
            example.run(identity, "layers", None, None, "chart-area", palette=wrong)
        assert (catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE).read_bytes() == before
    example.run(identity, "layers", None, "480,100,770,550", "chart-area")
    assert example_state.state(catalog_root, identity)["palette"]["source"] == "measured"


def test_captured_layers_without_elements_are_directed_to_render_before_interpretation(catalog_root, tmp_path, monkeypatch):
    identity = _stage(catalog_root, tmp_path, monkeypatch)
    stage = catalog_examples.example_stage(catalog_root, identity)
    record = example_staging.manifest(stage)
    record["targets"]["canvas-slicers"]["elements"] = []
    record[example_staging.REVIEWED] = "unverified"
    example_staging.write(stage, record)

    state = example.run(identity, None, None, None, None)
    assert state["unmeasured"] == ["canvas-slicers"]
    assert state["reviewed"] is None and "render" in state["next"]
    assert "render" in example.run(None, None, None, None, None)["next"]
    with pytest.raises(ProjectError, match="review requires measured elements"):
        example.run(identity, "review", None, None, None)

    result = example.run(identity, "render", None, None, None)
    assert result["unmeasured"] == []
    assert result["reviewed"] is None
