import copy
import json
import shutil
import subprocess

import pytest
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.cli import app
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import SpecError

FONT = {
    "fontFamily": "Arial, sans-serif",
    "fontSize": "10pt",
    "fontWeight": "normal",
    "color": "#C4EBFB",
    "transform": "none",
    "character_spacing": "",
}


def _entries(properties):
    return [{"properties": properties, "selector": {"id": "default"}}]


def _button(identity, box, label=None, icon="information", selected=False, binding=None, colour="#335B80"):
    return {
        "id": identity,
        "kind": "button",
        "box": box,
        "label": label,
        "label_style": dict(FONT) if label is not None else {},
        "state": "selected" if selected else "normal",
        "intent": "information" if label is None else "action",
        "binding": binding,
        "objects": {
            "text": [
                {"properties": {"show": label is not None}},
                *_entries({"fontSize": 10, "fontFamily": "Arial, sans-serif", "fontColor": {"solid": "#C4EBFB"}}),
            ],
            "icon": [{"properties": {"show": icon is not None}}, *_entries({"shapeType": icon or "blank", "lineColor": {"solid": "#B5E3F8"}, "iconSize": 20})],
            "fill": [{"properties": {"show": True}}, *_entries({"fillColor": {"solid": colour}, "transparency": 0})],
            "outline": [{"properties": {"show": False}}],
            "shape": [{"properties": {"tileShape": "rectangle", "rectangleRoundedCurve": 0}}, *_entries({"tileShape": "rectangle"})],
        },
        "container": {
            "background": [{"properties": {"show": False}}],
            "border": [{"properties": {"show": False, "radius": 0}}],
            "dropShadow": [{"properties": {"show": False}}],
        },
    }


def _text(identity="mode_heading", box=None, label="Display mode"):
    return {
        "id": identity,
        "kind": "text",
        "box": box or [270, 30, 360, 70],
        "label": label,
        "label_style": {**FONT, "color": "#1C2D3E", "fontWeight": "bold"},
        "state": "normal",
        "intent": None,
        "binding": None,
        "objects": {},
        "container": {"padding": [{"properties": {side: 0 for side in ("left", "top", "right", "bottom")}}]},
    }


def _slot(items, **extra):
    return {"role": "control", "x": 24, "y": 24, "width": 800, "height": 150, "control": {"items": items}, **extra}


def _build(project_dir, report_dir, tmp_path, items, outline=True, bindings=None, pages=None):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"layout": {"slots": [_slot(items)]}})
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    page_specs = pages or [{"name": "Overview", **({"controls": bindings} if bindings is not None else {})}]
    built = writer.write(
        {"name": "Shop Report", "pages": page_specs},
        model,
        tmp_path / "out",
        template,
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        outline=outline,
    )
    assert template == before
    found = []
    for page in sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*")):
        if page.is_dir():
            visuals = [json.loads(path.read_text()) for path in page.glob("visuals/*/visual.json")]
            found.append(sorted(visuals, key=lambda item: (item["position"]["y"], item["position"]["x"])))
    return built, found


def _props(visual, name, container=False):
    entries = visual["visualContainerObjects" if container else "objects"][name]
    return next((entry["properties"] for entry in entries if entry.get("selector") == {"id": "default"}), entries[0]["properties"])


def _literal(properties, name):
    return properties[name]["expr"]["Literal"]["Value"]


def test_report_guide_lists_button_bindings_from_each_group(catalog_root, monkeypatch, capsys):
    catalog_templates.new_report_template(catalog_root, "Dashboard actions")
    folder = catalog_templates.locate_report_template(catalog_root, "Dashboard actions")
    first = _button("open_product", [30, 30, 170, 70])
    first["intent"] = "Inspect a product"
    second = _button("open_returns", [30, 210, 170, 250], "Returns", binding={"type": "page", "target": "Returns detail"})
    second["intent"] = "Review returns"
    settings.set_values(folder, {"layout": {"slots": [_slot([first, _text()]), _slot([second], y=200)]}})

    monkeypatch.chdir(catalog_root)
    app.main(["guide", "report", "--report-template", "Dashboard actions"])
    guide = capsys.readouterr().out
    assert any("controls.open_product" in line and "Inspect a product" in line and "required" in line.lower() for line in guide.splitlines())
    assert any(
        "controls.open_returns" in line and "Review returns" in line and "default" in line.lower() and "page" in line and "Returns detail" in line
        for line in guide.splitlines()
    )
    assert "mode_heading" not in guide


def test_preview_preserves_information_icon_reset_caption_and_observed_colours(project_dir, report_dir, tmp_path):
    items = [_button("report_information", [30, 30, 70, 70]), _button("reset_view", [80, 30, 250, 70], "Reset all filters", "back")]
    built, pages = _build(project_dir, report_dir, tmp_path, items)
    info, reset = (item["visual"] for item in pages[0])

    assert info["visualType"] == reset["visualType"] == "actionButton"
    assert _literal(_props(info, "icon"), "shapeType") == "'information'"
    assert _literal(_props(reset, "icon"), "shapeType") == "'back'"
    assert _literal(_props(reset, "text"), "text") == "'Reset all filters'"
    assert _props(info, "fill")["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#335B80'"
    assert _props(info, "icon")["lineColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#B5E3F8'"
    assert _literal(_props(info, "visualLink", True), "show") == "false"
    assert _literal(_props(reset, "visualLink", True), "show") == "false"
    assert any("report_information" in note for note in built["warnings"])
    assert [(item["position"]["x"], item["position"]["y"]) for item in pages[0]] == [(30, 30), (80, 30)]


def test_group_heading_and_children_render_separately_with_observed_selected_style(project_dir, report_dir, tmp_path):
    items = [
        _text(),
        _button("mode_total", [370, 30, 470, 70], "Total", None, selected=True, colour="#39556F"),
        _button("mode_share", [480, 30, 580, 70], "Share", None, colour="#FEFFFF"),
        _button("mode_delta", [590, 30, 690, 70], "Change", None, colour="#FEFFFF"),
    ]
    _, pages = _build(project_dir, report_dir, tmp_path, items, pages=[{"name": "One"}, {"name": "Two"}])
    for page in pages:
        assert len(page) == 4
        heading, *buttons = (item["visual"] for item in page)
        assert heading["visualType"] == "textbox"
        assert heading["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]["value"] == "Display mode"
        assert [_literal(_props(button, "text"), "text") for button in buttons] == ["'Total'", "'Share'", "'Change'"]
        colours = [_props(button, "fill")["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] for button in buttons]
        assert colours == ["'#39556F'", "'#FEFFFF'", "'#FEFFFF'"]
        assert all(_literal(button["objects"]["shape"][0]["properties"], "rectangleRoundedCurve") == "0L" for button in buttons)
        assert all(_literal(_props(button, "border", True), "show") == "false" for button in buttons)


@pytest.mark.parametrize("radius", [0, 3, 6])
@pytest.mark.parametrize("field", ["rectangleRoundedCurve", "roundEdge"])
def test_native_control_shape_geometry_uses_integer_literals_without_inventing_state_geometry(project_dir, report_dir, tmp_path, radius, field):
    item = _button("pixel_radius", [30, 30, 170, 70], "Shape", None)
    shape = "rectangle" if radius == 0 else "rectangleRoundedByPixel"
    item["objects"]["shape"] = [{"properties": {"tileShape": shape, field: radius}}, *_entries({"tileShape": shape})]
    _, pages = _build(project_dir, report_dir, tmp_path, [item])
    visual = pages[0][0]["visual"]
    unselected, default = visual["objects"]["shape"]
    assert "selector" not in unselected
    assert _literal(unselected["properties"], field) == f"{radius}L"
    assert default["selector"] == {"id": "default"} and set(default["properties"]) == {"tileShape"}
    assert _literal(_props(visual, "text"), "fontSize") == "10D"
    assert item["objects"]["shape"][0]["properties"][field] == radius


@pytest.mark.parametrize("radius", [True, -1, 3.5, 6.0])
def test_invalid_control_shape_pixel_radius_is_refused_without_writes(catalog_root, radius):
    item = _button("pixel_radius", [30, 30, 170, 70], "Shape", None)
    item["objects"]["shape"][0]["properties"]["rectangleRoundedCurve"] = radius
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    with pytest.raises(SpecError, match="whole number"):
        settings.set_values(folder, {"layout": {"slots": [_slot([item])]}})
    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


@pytest.mark.parametrize("radius", [0, 3, 6])
@pytest.mark.parametrize("field", ["rectangleRoundedCurve", "roundEdge"])
def test_native_control_shape_geometry_uses_integer_literals_in_every_recorded_state(project_dir, report_dir, tmp_path, radius, field):
    item = _button("state_radius", [30, 30, 170, 70], "Shape", None)
    shape = "rectangle" if radius == 0 else "rectangleRoundedByPixel"
    item["objects"]["shape"] = [
        {"properties": {"tileShape": shape, field: radius}},
        *({"properties": {"tileShape": shape, field: radius}, "selector": {"id": state}} for state in ("default", "hover", "press", "disabled")),
    ]
    _, pages = _build(project_dir, report_dir, tmp_path, [item])
    written = pages[0][0]["visual"]["objects"]["shape"]
    assert len(written) == 5
    assert all(_literal(entry["properties"], field) == f"{radius}L" for entry in written)
    assert [entry.get("selector") for entry in written] == [None, *({"id": state} for state in ("default", "hover", "press", "disabled"))]


@pytest.mark.parametrize("alignment", ["center", "right"])
def test_control_heading_alignment_is_applied_to_the_paragraph_not_the_text_style(project_dir, report_dir, tmp_path, alignment):
    heading = _text()
    heading["label_style"]["alignment"] = alignment
    _, pages = _build(project_dir, report_dir, tmp_path, [heading])
    paragraph = pages[0][0]["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]
    assert paragraph["horizontalTextAlignment"] == alignment
    assert "alignment" not in paragraph["textRuns"][0]["textStyle"]


def test_invalid_control_heading_alignment_is_refused_before_writes(catalog_root):
    heading = _text()
    heading["label_style"]["alignment"] = "diagonal"
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    with pytest.raises(SpecError, match="alignment"):
        settings.set_values(folder, {"layout": {"slots": [_slot([heading])]}})
    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


@pytest.mark.parametrize(("logical", "native"), [("clear_slicers", "ClearAllSlicers"), ("apply_slicers", "ApplyAllSlicers"), ("back", "Back")])
def test_explicit_native_bindings_are_rendered_without_inference(project_dir, report_dir, tmp_path, logical, native):
    item = _button("generic_action", [30, 30, 170, 70], "Execute", "reset", binding={"type": logical})
    _, pages = _build(project_dir, report_dir, tmp_path, [item], outline=False)
    link = _props(pages[0][0]["visual"], "visualLink", True)
    assert _literal(link, "show") == "true" and _literal(link, "type") == f"'{native}'"


def test_page_specific_bindings_resolve_page_names_and_do_not_leak(project_dir, report_dir, tmp_path):
    item = _button("report_details", [30, 30, 170, 70], "Details", "information")
    pages = [
        {"name": "Overview", "controls": {"report_details": {"type": "page", "target": "Details"}}},
        {"name": "Details", "controls": {"report_details": {"type": "back"}}},
    ]
    _, found = _build(project_dir, report_dir, tmp_path, [item], outline=False, pages=pages)
    first = _props(found[0][0]["visual"], "visualLink", True)
    second = _props(found[1][0]["visual"], "visualLink", True)
    assert _literal(first, "type") == "'PageNavigation'" and _literal(first, "navigationSection") == "'p02_details'"
    assert _literal(second, "type") == "'Back'"


def test_url_binding_keeps_its_explicit_destination(project_dir, report_dir, tmp_path):
    item = _button("documentation", [30, 30, 170, 70], "Guide", "help", binding={"type": "url", "target": "https://example.com/guide"})
    _, pages = _build(project_dir, report_dir, tmp_path, [item], outline=False)
    link = _props(pages[0][0]["visual"], "visualLink", True)
    assert _literal(link, "type") == "'WebUrl'" and _literal(link, "webUrl") == "'https://example.com/guide'"


def test_real_report_refuses_unbound_button_and_does_not_infer_reset_semantics(project_dir, report_dir, tmp_path):
    item = _button("reset_view", [30, 30, 170, 70], "Reset all filters", "reset")
    item["intent"] = "reset_filters"
    with pytest.raises(SpecError, match="binding"):
        _build(project_dir, report_dir, tmp_path, [item], outline=False)


@pytest.mark.parametrize("bindings", [{"unknown": {"type": "back"}}, {"known": {"type": "reset_filters"}}, {"known": {"type": "page", "target": "Missing"}}])
def test_unknown_or_invalid_report_control_bindings_are_refused(project_dir, report_dir, tmp_path, bindings):
    item = _button("known", [30, 30, 170, 70], "Target", "information")
    with pytest.raises(SpecError):
        _build(project_dir, report_dir, tmp_path, [item], bindings=bindings, outline=False)


def test_literal_control_captions_are_not_interpreted_as_template_slots(project_dir, report_dir, tmp_path):
    items = [_button("literal_button", [30, 30, 250, 70], "{{not.a.theme.slot}}", None), _text("literal_heading", [270, 30, 600, 70], "{{not.a.theme.slot}}")]
    _, pages = _build(project_dir, report_dir, tmp_path, items)
    button, heading = (item["visual"] for item in pages[0])
    assert _literal(_props(button, "text"), "text") == "'{{not.a.theme.slot}}'"
    assert heading["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]["value"] == "{{not.a.theme.slot}}"


@pytest.mark.parametrize("defect", ["duplicate", "outside", "kind", "state", "binding", "style"])
def test_invalid_control_definition_is_refused_before_writes(catalog_root, defect):
    item = _button("valid", [30, 30, 170, 70], "Action", "help")
    items = [item]
    if defect == "duplicate":
        items.append(copy.deepcopy(item))
    elif defect == "outside":
        item["box"] = [0, 0, 10, 10]
    elif defect == "kind":
        item["kind"] = "arbitrary"
    elif defect == "state":
        item["state"] = "unknown"
    elif defect == "binding":
        item["binding"] = {"type": "reset_filters"}
    else:
        item["objects"] = {"fill": [{}]}
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    with pytest.raises(SpecError):
        settings.set_values(folder, {"layout": {"slots": [_slot(items)]}})
    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


def test_control_settings_belong_only_to_control_slots(catalog_root):
    item = _button("valid", [30, 30, 170, 70], "Action", "help")
    folder = catalog_records.report_template_dir(catalog_root)
    with pytest.raises(SpecError, match="control"):
        settings.set_values(folder, {"layout": {"slots": [_slot([item], role="figure")]}})


def test_slot_reader_preserves_compiled_control_definition():
    item = _button("valid", [30, 30, 170, 70], "Action", "help")
    assert slots.read([_slot([item])])[0].control == {"items": [item]}


def test_a_control_slot_without_interpretation_is_refused_before_writes(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    missing = {key: value for key, value in _slot([]).items() if key != "control"}
    with pytest.raises(SpecError, match="interpreted staged control"):
        settings.set_values(folder, {"layout": {"slots": [missing]}})
    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


def test_writer_never_substitutes_generic_controls_when_interpretation_is_missing(project_dir, tmp_path):
    template = catalog_packaged.shipped_report_template()
    template["layout"]["slots"] = [{key: value for key, value in _slot([]).items() if key != "control"}]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    with pytest.raises(SpecError, match="interpreted staged definition"):
        writer.write(
            {"name": "Shop Report", "pages": [{"name": "Overview"}]},
            model,
            tmp_path / "out",
            template,
            "powerbi://example/Test",
            "11111111-1111-1111-1111-111111111111",
            outline=True,
        )


def test_control_ids_must_be_unique_across_outer_slots(catalog_root):
    first = _button("shared_id", [30, 30, 170, 70], "First", "help")
    second = _button("shared_id", [30, 210, 170, 250], "Second", "back")
    folder = catalog_records.report_template_dir(catalog_root)
    with pytest.raises(SpecError, match="unique across control slots"):
        settings.set_values(folder, {"layout": {"slots": [_slot([first]), _slot([second], y=200)]}})


def test_report_controls_must_be_a_binding_map(project_dir, report_dir, tmp_path):
    item = _button("known", [30, 30, 170, 70], "Action", "help")
    with pytest.raises(SpecError, match="controls must map"):
        _build(project_dir, report_dir, tmp_path, [item], pages=[{"name": "Overview", "controls": []}])


def test_unknown_bookmark_is_refused_in_real_reports_and_remains_explicitly_unbound_in_preview(project_dir, report_dir, tmp_path):
    item = _button("choose_mode", [30, 30, 170, 70], "Mode", "bookmarks", binding={"type": "bookmark", "target": "missing_bookmark"})
    with pytest.raises(SpecError, match="unknown bookmark"):
        _build(project_dir, report_dir, tmp_path, [item], outline=False)
    built, pages = _build(project_dir, report_dir, tmp_path, [item], outline=True)
    assert _literal(_props(pages[0][0]["visual"], "visualLink", True), "show") == "false"
    assert any("missing_bookmark" in note for note in built["warnings"])


def test_native_controls_pass_the_report_validator(project_dir, report_dir, tmp_path):
    cli = shutil.which("powerbi-report-author")
    if not cli:
        pytest.skip("powerbi-report-author not installed")
    items = [_button("information", [30, 30, 70, 70]), _button("reset_view", [80, 30, 250, 70], "Reset all filters", "back"), _text()]
    built, _ = _build(project_dir, report_dir, tmp_path, items)
    out = tmp_path / "validate.json"
    subprocess.run([cli, "validate", str(published_tree(built["folder"], tmp_path)), "--out", str(out)], capture_output=True, text=True, check=False)
    data = json.loads(out.read_text())["data"]
    errors = {code: group for code, group in data.get("diagnostics", {}).items() if group["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
    assert not errors, {code: group["items"][0].get("message") for code, group in errors.items()}
