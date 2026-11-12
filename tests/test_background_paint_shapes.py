import json

import pytest
from PIL import Image

from spotultra.core.design.margins import background as margins_background
from spotultra.core.design.margins import surfaces as margins_surfaces
from spotultra.errors import ProjectError


def _surface(value, size=None):
    return margins_surfaces.parse_surface(json.dumps(value), size)


@pytest.mark.parametrize("reverse", [False, True])
def test_rectangular_polygon_preserves_box_pixel_coordinates_and_exclusive_edges(reverse):
    canvas = Image.new("RGB", (40, 30), (90, 100, 110))
    before = canvas.tobytes()
    vertices = [[4, 3], [30, 3], [30, 24], [4, 24]]
    polygon = _surface({"points": vertices[::-1] if reverse else vertices, "colour": "#abCDef"}, canvas.size)
    rectangle = _surface({"box": [4, 3, 30, 24], "colour": "#ABCDEF"}, canvas.size)

    first, first_finding = margins_background.background(canvas, colour="#102030", surfaces=[polygon])
    second, _ = margins_background.background(canvas, colour="#102030", surfaces=[rectangle])

    assert first.tobytes() == second.tobytes()
    assert canvas.tobytes() == before
    assert first.mode == "RGB" and first.size == canvas.size
    assert first.getpixel((4, 3)) == first.getpixel((29, 23)) == (171, 205, 239)
    assert first.getpixel((30, 12)) == first.getpixel((12, 24)) == (16, 32, 48)
    assert first_finding["chosen_surfaces"] == [polygon]
    assert polygon["colour"] == "#ABCDEF"
    assert rectangle["radius"] == [0, 0, 0, 0]


def test_concave_polygon_retains_its_notch_and_accepts_collinear_boundary_vertices():
    canvas = Image.new("RGB", (20, 20), "white")
    points = [[2, 2], [8, 2], [14, 2], [14, 8], [8, 8], [8, 14], [2, 14]]
    surface = _surface({"points": points, "colour": "#305070"}, canvas.size)

    image, _ = margins_background.background(canvas, colour="#FFFFFF", surfaces=[surface])

    assert image.getpixel((3, 12)) == image.getpixel((12, 3)) == (48, 80, 112)
    assert image.getpixel((10, 10)) == image.getpixel((14, 3)) == (255, 255, 255)


def test_asymmetric_radius_order_is_top_left_top_right_bottom_right_bottom_left():
    canvas = Image.new("RGB", (40, 40), "white")
    surface = _surface({"box": [4, 4, 36, 36], "colour": "#204060", "radius": [0, 4, 8, 12]}, canvas.size)

    image, _ = margins_background.background(canvas, colour="#FFFFFF", surfaces=[surface])

    painted, outside = (32, 64, 96), (255, 255, 255)
    assert surface["radius"] == [0, 4, 8, 12]
    assert image.getpixel((4, 4)) == painted
    assert image.getpixel((34, 5)) == painted
    assert image.getpixel((34, 34)) == outside
    assert image.getpixel((32, 32)) == painted
    assert image.getpixel((7, 32)) == outside
    assert image.getpixel((8, 31)) == painted
    assert image.getpixel((4, 20)) == painted
    assert image.getpixel((36, 20)) == outside


def test_scalar_radius_is_normalized_for_storage_without_canvas_io():
    assert _surface({"box": [1, 2, 21, 12], "colour": "#aBcDeF", "radius": 5}) == {
        "box": [1, 2, 21, 12],
        "colour": "#ABCDEF",
        "radius": [5, 5, 5, 5],
    }


@pytest.mark.parametrize(
    "start,end,positions",
    [
        ([2.5, 0], [6.5, 0], [(0, 4), (2, 4), (3, 4), (4, 4), (5, 4), (6, 4), (9, 4)]),
        ([0, 2.5], [0, 6.5], [(4, 0), (4, 2), (4, 3), (4, 4), (4, 5), (4, 6), (4, 9)]),
        ([2.5, 2.5], [6.5, 6.5], [(0, 0), (2, 2), (3, 3), (4, 4), (5, 5), (6, 6), (9, 9)]),
    ],
)
def test_linear_gradient_uses_pixel_centres_intermediate_stops_and_endpoint_clamping(start, end, positions):
    canvas = Image.new("RGB", (10, 10), "white")
    gradient = {"from": start, "to": end, "stops": [[0, "#000000"], [0.5, "#800000"], [1, "#ffffff"]]}
    surface = _surface({"box": [0, 0, 10, 10], "gradient": gradient}, canvas.size)

    image, finding = margins_background.background(canvas, colour="#FFFFFF", surfaces=[surface])

    expected = [(0, 0, 0), (0, 0, 0), (64, 0, 0), (128, 0, 0), (192, 128, 128), (255, 255, 255), (255, 255, 255)]
    for point, colour in zip(positions, expected, strict=True):
        assert all(abs(actual - wanted) <= 1 for actual, wanted in zip(image.getpixel(point), colour, strict=True))
    assert image.mode == "RGB" and finding["kind"] == "image"
    assert surface["gradient"]["stops"][-1][1] == "#FFFFFF"
    if start[0] == start[1] and end[0] == end[1]:
        assert image.getpixel((1, 7)) == image.getpixel((4, 4))


def test_gradient_polygon_and_later_colour_surface_remain_opaque_ordered_overlays():
    canvas = Image.new("RGB", (20, 20), (250, 240, 230))
    before = canvas.tobytes()
    gradient = {"from": [0, 0], "to": [20, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]]}
    surfaces = [
        _surface({"points": [[0, 0], [20, 0], [20, 20], [0, 20]], "gradient": gradient}, canvas.size),
        _surface({"points": [[2, 2], [16, 2], [2, 16]], "colour": "#008040"}, canvas.size),
        _surface({"box": [4, 4, 9, 9], "colour": "#C02030"}, canvas.size),
    ]

    image, finding = margins_background.background(canvas, colour="#FFFFFF", surfaces=surfaces)

    assert image.getpixel((5, 5)) == (192, 32, 48)
    assert image.getpixel((3, 3)) == (0, 128, 64)
    assert image.getpixel((17, 17))[0] == image.getpixel((17, 17))[1] == image.getpixel((17, 17))[2]
    assert image.getpixel((17, 17)) != (250, 240, 230)
    assert finding["chosen_surfaces"] == surfaces
    assert canvas.tobytes() == before


def test_polygon_and_gradient_masks_resolve_only_fully_painted_uncertain_rows():
    canvas = Image.new("RGB", (20, 12), "white")
    cleanup = {"sample_excludes": [[0, 2, 20, 10]]}
    gradient = {"from": [10, 4], "to": [20, 8], "stops": [[0, "#000000"], [1, "#FFFFFF"]]}
    surfaces = [
        _surface({"points": [[0, 2], [10, 2], [10, 10], [0, 10]], "colour": "#F0F0F0"}, canvas.size),
        _surface({"box": [10, 4, 20, 8], "gradient": gradient}, canvas.size),
    ]

    _, finding = margins_background.background(canvas, frame_cleanup=cleanup, surfaces=surfaces)

    assert finding["sampling_uncertainty"] == [
        {"rows": [2, 4], "reason": "insufficient_unmasked_margin_samples"},
        {"rows": [8, 10], "reason": "insufficient_unmasked_margin_samples"},
    ]


def test_rounded_mask_does_not_resolve_unpainted_corners_as_chosen_background():
    canvas = Image.new("RGB", (20, 12), "white")
    surface = _surface({"box": [0, 0, 20, 12], "colour": "#D0E0F0", "radius": 4}, canvas.size)

    _, finding = margins_background.background(canvas, frame_cleanup={"sample_excludes": [[0, 0, 20, 12]]}, surfaces=[surface])

    uncertain = {row for item in finding["sampling_uncertainty"] for row in range(*item["rows"])}
    assert 0 in uncertain and 11 in uncertain
    assert 5 not in uncertain


@pytest.mark.parametrize(
    "text",
    [
        "0,0,10,10:#112233",
        "[]",
        "null",
        '{"box":[0,0,10,10],"colour":"#112233","colour":"#445566"}',
        '{"box":[0,0,10,10],"gradient":{"from":[0,0],"from":[1,1],"to":[10,0],"stops":[[0,"#000000"],[1,"#FFFFFF"]]}}',
        '{"box":[0,0,10,10],"gradient":{"from":[NaN,0],"to":[10,0],"stops":[[0,"#000000"],[1,"#FFFFFF"]]}}',
        '{"box":[0,0,10,10],"gradient":{"from":[0,0],"to":[Infinity,0],"stops":[[0,"#000000"],[1,"#FFFFFF"]]}}',
    ],
)
def test_surface_parser_rejects_non_json_contract_and_nonfinite_or_duplicate_values(text):
    with pytest.raises(ProjectError):
        margins_surfaces.parse_surface(text, (10, 10))


@pytest.mark.parametrize(
    "surface",
    [
        {"box": [0, 0, 10, 10], "points": [[0, 0], [10, 0], [0, 10]], "colour": "#FFFFFF"},
        {"colour": "#FFFFFF"},
        {"box": [0, 0, 10, 10]},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "alpha": 0.5},
        {"box": [False, 0, 10, 10], "colour": "#FFFFFF"},
        {"box": [0, 0, 11, 10], "colour": "#FFFFFF"},
        {"box": [0, 0, 10, 10], "colour": "#fff"},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": True},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": [1, 2]},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": [0, 0, 6, 0]},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": [0, False, 0, 0]},
        {"points": [[0, 0], [10, 0], [0, 10]], "colour": "#FFFFFF", "radius": 0},
    ],
)
def test_surface_parser_refuses_ambiguous_shape_paint_and_invalid_radii(surface):
    with pytest.raises(ProjectError):
        _surface(surface, (10, 10))


@pytest.mark.parametrize(
    "points",
    [
        [[0, 0], [10, 0]],
        [[0, 0], [5, 5], [10, 10]],
        [[0, 0], [10, 8], [0, 10], [8, 0]],
        [[0, 0], [10, 0], [10, 10], [5, 0], [0, 10]],
        [[0, 0], [10, 0], [10, 0], [0, 10]],
        [[0, 0], [11, 0], [0, 10]],
        [[-1, 0], [10, 0], [0, 10]],
        [[False, 0], [10, 0], [0, 10]],
        [[0.0, 0], [10, 0], [0, 10]],
    ],
)
def test_surface_parser_refuses_degenerate_intersecting_touching_or_outside_polygons(points):
    with pytest.raises(ProjectError):
        _surface({"points": points, "colour": "#FFFFFF"}, (10, 10))


@pytest.mark.parametrize(
    "gradient",
    [
        {"from": [0, 0], "to": [0, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]]},
        {"from": [False, 0], "to": [10, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0.2, "#000000"], [1, "#FFFFFF"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [0.8, "#FFFFFF"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [0.5, "#222222"], [0.5, "#EEEEEE"], [1, "#FFFFFF"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [True, "#FFFFFF"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [1, "white"]]},
        {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]], "angle": 90},
    ],
)
def test_surface_parser_validates_gradient_geometry_and_ordered_complete_stops(gradient):
    with pytest.raises(ProjectError):
        _surface({"box": [0, 0, 10, 10], "gradient": gradient}, (10, 10))


def test_surface_parser_refuses_both_colour_and_gradient_paint():
    gradient = {"from": [0, 0], "to": [10, 0], "stops": [[0, "#000000"], [1, "#FFFFFF"]]}
    with pytest.raises(ProjectError):
        _surface({"box": [0, 0, 10, 10], "colour": "#112233", "gradient": gradient}, (10, 10))
