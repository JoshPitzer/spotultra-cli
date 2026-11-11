from copy import deepcopy

import pytest
from PIL import Image

from spotultra.core.design import rendering


def test_overlay_distinguishes_resolved_rooms_and_measured_elements_without_modifying_input():
    canvas = Image.new("RGB", (220, 160), "white")
    rooms = {
        "title": {"element": [30, 30, 100, 45], "box": [20, 20, 180, 70]},
        "subtitle": {"element": [30, 90, 120, 105], "box": [20, 70, 180, 120]},
    }
    before = canvas.tobytes(), deepcopy(rooms)

    result = rendering.text_layout(canvas, rooms)

    assert result.size == canvas.size and result.mode == "RGBA"
    assert result.getpixel((20, 60)) != result.getpixel((30, 40))
    assert result.getpixel((20, 60)) != (255, 255, 255, 255)
    assert result.getpixel((30, 40)) != (255, 255, 255, 255)
    assert result.getpixel((210, 150)) == (255, 255, 255, 255)
    assert (canvas.tobytes(), rooms) == before


@pytest.mark.parametrize("size", [(1, 1), (2, 3), (10, 4), (200, 120), (1600, 960)])
def test_overlay_handles_boundaries_small_rooms_and_scaled_canvases(size):
    canvas = Image.new("RGBA", size, (20, 40, 60, 230))
    room = {"element": [0, 0, max(1, size[0] // 2), max(1, size[1] // 2)], "box": [0, 0, *size]}
    before = canvas.tobytes()

    result = rendering.text_layout(canvas, {"title": room})

    assert result.size == size and result.mode == "RGBA"
    assert result.tobytes() != before
    assert canvas.tobytes() == before


def test_empty_overlay_preserves_the_canvas_in_a_distinct_image():
    canvas = Image.new("RGBA", (40, 30), (20, 40, 60, 230))

    result = rendering.text_layout(canvas, {})

    assert result is not canvas and result.mode == canvas.mode and result.tobytes() == canvas.tobytes()
