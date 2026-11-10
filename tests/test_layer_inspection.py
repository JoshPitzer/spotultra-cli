import pytest
from PIL import Image

from spotultra.core.design import rendering


def _source(size=(12, 9)):
    image = Image.new("RGB", size)
    image.putdata([(17 + x * 3, 29 + y * 5, 43 + x + y) for y in range(size[1]) for x in range(size[0])])
    return image


def _selected(canvas, regions, excludes=()):
    image = Image.new("RGBA", canvas.size, (77, 88, 99, 0))
    for y in range(canvas.height):
        for x in range(canvas.width):
            selected = any(left <= x < right and top <= y < bottom for left, top, right, bottom in regions)
            excluded = any(left <= x < right and top <= y < bottom for left, top, right, bottom in excludes)
            if selected and not excluded:
                image.putpixel((x, y), (*canvas.getpixel((x, y)), 255))
    return image


def test_independent_inspection_matches_union_and_exclusions_without_rendering(monkeypatch):
    canvas = _source()
    regions = [(1, 1, 6, 5), (4, 3, 10, 8), (1, 1, 6, 5)]
    excludes = [(3, 2, 5, 7), (8, 6, 12, 9)]
    image = _selected(canvas, regions, excludes)
    before = canvas.tobytes(), image.tobytes(), list(regions), list(excludes)
    monkeypatch.setattr(rendering, "render", lambda *args: pytest.fail("inspection must be independent of the renderer"))

    result = rendering.inspect_layer(canvas, image, regions, excludes)

    assert result["matches"] and result["matches_geometry"] and result["matches_source_pixels"]
    assert result["size_matches"] and result["mode_matches"] and result["issues"] == []
    assert result["expected_opaque_pixels"] == result["actual_opaque_pixels"] == 34
    assert result["missing_pixels"] == result["unexpected_pixels"] == result["changed_source_pixels"] == 0
    assert result["mismatch_box"] is None
    assert (canvas.tobytes(), image.tobytes(), regions, excludes) == before


def test_inspection_finds_a_missing_old_region_after_an_addition():
    canvas = _source()
    regions = [(1, 1, 4, 4), (7, 5, 11, 8)]
    image = _selected(canvas, regions[1:])

    result = rendering.inspect_layer(canvas, image, regions, [])

    assert not result["matches"] and not result["matches_geometry"]
    assert result["expected_opaque_pixels"] == 21 and result["actual_opaque_pixels"] == 12
    assert result["missing_pixels"] == 9 and result["unexpected_pixels"] == 0
    assert result["mismatch_box"] == [1, 1, 4, 4]


@pytest.mark.parametrize("alpha", [0, 1, 128, 254])
def test_inspection_reports_nonopaque_selected_pixels_independently_of_rgb(alpha):
    canvas = _source()
    regions = [(2, 2, 8, 7)]
    image = _selected(canvas, regions)
    image.putpixel((3, 4), (*canvas.getpixel((3, 4)), alpha))

    result = rendering.inspect_layer(canvas, image, regions, [])

    assert result["missing_pixels"] == 1 and result["unexpected_pixels"] == 0
    assert result["changed_source_pixels"] == 0 and result["matches_source_pixels"]
    assert not result["matches_geometry"] and not result["matches"]
    assert result["actual_opaque_pixels"] == 29 and result["mismatch_box"] == [3, 4, 4, 5]


@pytest.mark.parametrize("point,alpha", [((0, 0), 255), ((8, 4), 128), ((4, 7), 1), ((4, 4), 255)])
def test_inspection_finds_unexpected_alpha_outside_regions_and_inside_exclusions(point, alpha):
    canvas = _source()
    regions, excludes = [(2, 2, 8, 7)], [(4, 4, 6, 6)]
    image = _selected(canvas, regions, excludes)
    image.putpixel(point, (1, 2, 3, alpha))

    result = rendering.inspect_layer(canvas, image, regions, excludes)

    assert result["unexpected_pixels"] == 1 and result["missing_pixels"] == result["changed_source_pixels"] == 0
    assert not result["matches"] and result["matches_source_pixels"]
    assert result["mismatch_box"] == [point[0], point[1], point[0] + 1, point[1] + 1]


def test_inspection_reports_rgb_change_and_geometry_change_separately():
    canvas = _source()
    regions = [(2, 2, 8, 7)]
    image = _selected(canvas, regions)
    image.putpixel((3, 3), (1, 2, 3, 255))
    image.putpixel((6, 5), (*canvas.getpixel((6, 5)), 0))

    result = rendering.inspect_layer(canvas, image, regions, [])

    assert result["changed_source_pixels"] == 1 and result["missing_pixels"] == 1
    assert result["unexpected_pixels"] == 0
    assert not result["matches_source_pixels"] and not result["matches_geometry"] and not result["matches"]
    assert result["mismatch_box"] == [3, 3, 7, 6]


@pytest.mark.parametrize("mode", ["RGB", "L", "LA", "P"])
def test_inspection_does_not_normalize_wrong_modes_into_success(mode):
    canvas = _source()
    image = canvas.convert(mode)

    result = rendering.inspect_layer(canvas, image, [(0, 0, *canvas.size)], [])

    assert result["issues"] == ["unexpected-mode"]
    assert result["mode"] == mode and result["size_matches"] and not result["mode_matches"]
    assert not result["matches"] and result["matches_geometry"] is result["matches_source_pixels"] is None
    assert result["expected_opaque_pixels"] == 108 and result["actual_opaque_pixels"] is None
    assert all(result[name] is None for name in ("missing_pixels", "unexpected_pixels", "changed_source_pixels", "mismatch_box"))


def test_inspection_reports_cropped_output_without_misaligning_pixels():
    canvas = _source()
    image = canvas.crop((1, 1, 9, 7)).convert("RGBA")

    result = rendering.inspect_layer(canvas, image, [(1, 1, 9, 7)], [])

    assert result["issues"] == ["unexpected-size"] and result["mode_matches"]
    assert result["size"] == [8, 6] and result["canvas_size"] == [12, 9]
    assert result["expected_opaque_pixels"] == result["actual_opaque_pixels"] == 48
    assert not result["matches"] and result["matches_geometry"] is result["matches_source_pixels"] is None
    assert all(result[name] is None for name in ("missing_pixels", "unexpected_pixels", "changed_source_pixels", "mismatch_box"))


def test_inspection_accepts_empty_transparent_layer_and_ignores_hidden_rgb():
    canvas = _source()
    image = Image.new("RGBA", canvas.size, (80, 120, 160, 0))

    result = rendering.inspect_layer(canvas, image, [], [])

    assert result["matches"] and result["expected_opaque_pixels"] == result["actual_opaque_pixels"] == 0
    assert result["mismatch_box"] is None
