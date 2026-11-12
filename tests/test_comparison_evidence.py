from PIL import Image, ImageDraw

from spotultra.commands.design.templates import comparison_evidence


def test_scale_and_viewer_margins_do_not_hide_loss_of_rounded_corners():
    source = Image.new("RGB", (200, 100), "#536789")
    panel = [34, 9, 178, 93]
    ImageDraw.Draw(source).rounded_rectangle((34, 9, 177, 92), radius=19, fill="white")
    component = {"role": "figure", "box": panel, "source_box": panel, "design": {"radius": 19}}
    frame = (5, 6, 305, 156)
    screenshot = Image.new("RGB", (310, 176), "black")
    screenshot.paste(source.resize((300, 150), Image.Resampling.LANCZOS), frame[:2])
    measured = comparison_evidence.inspect(component, source, screenshot, frame)["corners"]
    assert measured["status"] == "measured"
    assert all(reading["rendered_inset"] > 2 for reading in measured["measurements"].values())

    box = comparison_evidence.map_box(panel, source.size, frame)
    ImageDraw.Draw(screenshot).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="white")
    difference = comparison_evidence.inspect(component, source, screenshot, frame)["corners"]
    assert difference["status"] == "different"

    flat = Image.new("RGB", source.size, "white")
    assert comparison_evidence.inspect(component, flat, screenshot, frame)["corners"]["status"] == "unavailable"


def test_new_vertical_edge_mark_is_reported_for_inspection():
    source = Image.new("RGB", (150, 80), "white")
    box = [8, 10, 110, 34]
    component = {"role": "subtitle", "box": box, "source_box": box, "design": {}}
    frame = (0, 0, *source.size)
    screenshot = source.copy()
    ImageDraw.Draw(screenshot).rectangle((106, 11, 109, 32), fill="#888888")
    result = comparison_evidence.inspect(component, source, screenshot, frame)["text_fit"]
    assert result["status"] == "inspect" and not result["source_mark"]
    assert result["rendered_mark"]["colour"] == "#888888"
    assert comparison_evidence.inspect(component, screenshot, screenshot, frame)["text_fit"]["status"] == "measured"
