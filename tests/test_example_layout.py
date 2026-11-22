from copy import deepcopy

import pytest

from spotultra import config
from spotultra.commands.design.example import layout as example_layout
from spotultra.core.report import slots

SPECS = {"canvas-header": {"slot": "header", "names": ["title", "subtitle"]}, "canvas-navigation": {"slot": "navigation"}}
TITLE = [20, 10, 180, 32]
SUBTITLE = [20, 39, 220, 53]
OVERLAY_FILE = config.data("example", "records.yaml")["stage_files"]["text_layout"]


def _record():
    return {
        "canvas_size": [400, 240],
        "targets": {
            "canvas-content": {"box": [5, 8, 405, 248]},
            "canvas-header": {
                "status": "captured",
                "regions": [[10, 4, 380, 80]],
                "elements": [{"region": [10, 4, 380, 80], "items": [{"box": list(TITLE)}, {"box": list(SUBTITLE)}]}],
                "names": {"title": list(TITLE), "subtitle": list(SUBTITLE)},
            },
            "canvas-navigation": {"status": "absent"},
        },
    }


def _saved():
    record = _record()
    record["text_layout"] = example_layout.resolve(record, SPECS)
    return record


def test_staging_resolves_disjoint_shared_text_rooms_without_mutating_inputs():
    record = _record()
    original = deepcopy(record)
    layout = example_layout.resolve(record, SPECS)
    title, subtitle = (layout["rooms"]["canvas-header"][role] for role in ("title", "subtitle"))

    assert title["element"] == TITLE and subtitle["element"] == SUBTITLE
    assert title["box"][3] == subtitle["box"][1]
    assert layout["file"] == OVERLAY_FILE
    assert record == original
    record["text_layout"] = layout
    assert example_layout.problems(record, SPECS) == []
    title["element"][0] = 99
    assert record["targets"]["canvas-header"]["names"]["title"] == TITLE


def test_validation_uses_saved_geometry_without_resolving_rooms(monkeypatch):
    record = _saved()
    monkeypatch.setattr(slots, "room", lambda *args: pytest.fail("read validation must consume saved rooms"))
    assert example_layout.problems(record, SPECS) == []


def test_a_neighbor_change_stales_saved_text_geometry_and_changes_the_next_stage_resolution():
    record = _saved()
    before = record["text_layout"]["rooms"]["canvas-header"]["title"]["box"]
    record["targets"]["canvas-navigation"] = {
        "status": "captured",
        "regions": [[260, 4, 380, 80]],
        "elements": [{"region": [260, 4, 380, 80], "items": [{"box": [260, 8, 360, 60]}]}],
    }
    assert "stale" in " ".join(example_layout.problems(record, SPECS))
    after = example_layout.resolve(record, SPECS)["rooms"]["canvas-header"]["title"]["box"]
    assert after[2] < before[2] and after[2] == 260


@pytest.mark.parametrize("key", ["excludes", "control_excludes", "navigation_excludes"])
def test_exclusion_changes_stale_the_recorded_geometry(key):
    record = _saved()
    record["targets"]["canvas-header"][key] = [[10, 4, 12, 8]]
    assert "stale" in " ".join(example_layout.problems(record, SPECS))


def test_font_size_changes_stale_geometry_but_recolouring_and_timestamp_do_not():
    record = _saved()
    header = record["targets"]["canvas-header"]
    header["elements"][0]["items"][0]["fill"] = "#AABBCC"
    header["rendered_utc"] = "later"
    assert example_layout.problems(record, SPECS) == []
    header["typography"] = {"title": {"fontSize": "24pt"}}
    assert "stale" in " ".join(example_layout.problems(record, SPECS))


@pytest.mark.parametrize(("font_size", "expected_height"), [("12pt", 22), ("24pt", 44)])
def test_tight_capture_expands_down_from_its_anchor_into_clear_canvas(font_size, expected_height):
    record = _record()
    target = record["targets"]["canvas-header"]
    glyph = [20, 10, 180, 27]
    region = [15, 8, 185, 28]
    target.update(
        regions=[region], elements=[{"region": region, "items": [{"box": glyph}]}], names={"title": glyph}, typography={"title": {"fontSize": font_size}}
    )
    record["text_layout"] = example_layout.resolve(record, SPECS)
    room = record["text_layout"]["rooms"]["canvas-header"]["title"]
    assert room["box"] == [15, 8, 185, 8 + expected_height]
    assert room["fit"] == {"font_size": font_size, "line_height": expected_height, "source_room": region}
    assert example_layout.problems(record, SPECS) == []
    assert example_layout.fit_warnings(record) == []


def test_neighbor_bounds_and_page_edges_limit_the_estimated_line_height():
    record = _record()
    target = record["targets"]["canvas-header"]
    upper, lower = [20, 0, 180, 20], [20, 24, 180, 42]
    target.update(
        regions=[upper, lower],
        elements=[{"region": box, "items": [{"box": box}]} for box in (upper, lower)],
        names={"title": upper, "subtitle": lower},
        typography={"title": {"fontSize": "24pt"}, "subtitle": {"fontSize": "12pt"}},
    )
    record["text_layout"] = example_layout.resolve(record, SPECS)
    rooms = record["text_layout"]["rooms"]["canvas-header"]
    assert rooms["title"]["box"] == [20, 0, 180, 24]
    assert rooms["subtitle"]["box"] == [20, 24, 180, 46]
    assert example_layout.problems(record, SPECS) == []
    (warning,) = example_layout.fit_warnings(record)
    assert warning["code"] == "text-line-overflow" and warning["regions"] == [rooms["title"]["box"]]
    assert "24 px" in warning["message"] and "44 px" in warning["message"]


@pytest.mark.parametrize(
    "replace",
    [
        None,
        {},
        {"inputs_sha256": "wrong", "rooms": {}, "file": None},
        {"inputs_sha256": "wrong", "rooms": [], "file": OVERLAY_FILE},
    ],
)
def test_missing_or_malformed_saved_geometry_is_refused(replace):
    record = _record()
    record["text_layout"] = replace
    assert example_layout.problems(record, SPECS)


@pytest.mark.parametrize(
    "room",
    [
        {"element": TITLE, "box": [10, 4, 400, 36]},
        {"element": TITLE, "box": [25, 10, 180, 32]},
        {"element": TITLE, "box": [10, 4, 180, True]},
        {"element": TITLE, "box": [10, 4, 10, 36]},
        {"element": [21, 10, 180, 32], "box": [10, 4, 380, 36]},
        {"element": TITLE},
    ],
)
def test_saved_rooms_must_contain_the_glyph_within_the_source_region(room):
    record = _saved()
    record["text_layout"]["rooms"]["canvas-header"]["title"] = room
    assert example_layout.problems(record, SPECS)


def test_saved_rooms_cover_exactly_present_roles_and_the_overlay_matches():
    record = _saved()
    record["text_layout"]["rooms"]["canvas-header"].pop("subtitle")
    record["text_layout"]["file"] = "other.png"
    problems = example_layout.problems(record, SPECS)
    assert any("roles" in problem for problem in problems)
    assert any("overlay" in problem for problem in problems)


def test_absent_or_explicitly_unnamed_text_does_not_require_a_saved_layout():
    record = _record()
    record["targets"]["canvas-header"]["names"] = {"title": None, "subtitle": None}
    assert example_layout.problems(record, SPECS) == []
    assert example_layout.resolve(record, SPECS)["rooms"] == {}
    assert example_layout.resolve(record, SPECS)["file"] is None
    record["targets"]["canvas-header"] = {"status": "absent"}
    assert example_layout.problems(record, SPECS) == []


def test_duplicate_measured_elements_use_the_first_source_region():
    record = _record()
    header = record["targets"]["canvas-header"]
    header["elements"].append({"region": [0, 0, 400, 240], "items": [{"box": list(TITLE)}]})
    layout = example_layout.resolve(record, SPECS)
    assert layout["rooms"]["canvas-header"]["title"]["box"][0] == 10


def test_canvas_dimensions_can_come_from_the_cropped_canvas_box():
    record = _saved()
    record.pop("canvas_size")
    assert example_layout.problems(record, SPECS) == []
