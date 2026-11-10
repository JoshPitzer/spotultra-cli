import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from spotultra.core.design import constants, rendering


def _scaled(values, scale):
    return tuple(value * scale for value in values)


def _rectangle(image, box, scale, **style):
    left, top, right, bottom = _scaled(box, scale)
    ImageDraw.Draw(image).rectangle((left, top, right - 1, bottom - 1), **style)


def _label(canvas, text, box, colour, scale, magnification=2):
    font = ImageFont.load_default()
    left, top, right, bottom = font.getbbox(text)
    glyphs = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(glyphs).text((-left, -top), text, font=font, fill=255)
    glyphs = glyphs.resize((glyphs.width * magnification * scale, glyphs.height * magnification * scale), Image.Resampling.NEAREST)
    point = ((box[0] + 8) * scale, box[1] * scale + ((box[3] - box[1]) * scale - glyphs.height) // 2)
    canvas.paste(colour, point, glyphs)
    paint = Image.new("L", canvas.size)
    paint.paste(glyphs, point)
    return paint


def _paint_mask(canvas, box, scale):
    paint = Image.new("L", canvas.size)
    _rectangle(paint, box, scale, fill=255)
    return paint


def _auxiliary_report(scale, layout):
    canvas = Image.new("RGB", _scaled((840, 600), scale), (249, 249, 250))
    back = canvas.copy()
    accent = ((44, 91, 139), (104, 62, 133), (35, 108, 96))[layout]
    colours = ((58, 128, 185), (65, 145, 114), (197, 128, 64))
    _rectangle(canvas, (0, 0, 840, 64), scale, fill=accent)
    _label(canvas, "Overview", (24, 12, 400, 52), "white", scale)
    figures = {}
    for left, name, value in ((24, "Count", "0"), (220, "Amount", "84")):
        card = (left, 86, left + 176, 174)
        _rectangle(canvas, card, scale, fill=accent, outline=(140, 153, 169), width=scale)
        _label(canvas, name, (left, 92, left + 176, 118), "white", scale)
        _label(canvas, value, (left, 122, left + 176, 164), "white", scale, magnification=4)
        figures[name] = _paint_mask(canvas, card, scale)
    metadata_box = (608, 90, 816, 142)
    _rectangle(canvas, metadata_box, scale, fill=accent)
    metadata_title, metadata_value = (("Revision", "Q2 2027"), ("Coverage", "18 Mar"), ("Cycle", "04:15"))[layout]
    _label(canvas, metadata_title, (608, 92, 816, 114), "white", scale)
    _label(canvas, metadata_value, (608, 116, 816, 140), "white", scale)
    metadata = _paint_mask(canvas, metadata_box, scale)
    action_left = 24 if layout == 1 else 464
    field_lefts = (244, 464) if layout == 1 else (24, 244)
    fields = {}
    for left, name in zip(field_lefts, (("Region", "Channel"), ("Category", "Period"), ("Area", "Segment"))[layout], strict=True):
        caption = _label(canvas, name, (left, 190, left + 190, 216), (35, 35, 40), scale)
        body = (left, 222, left + 190, 258)
        _rectangle(canvas, body, scale, fill="white", outline=(139, 149, 162), width=scale)
        _label(canvas, "All", body, (35, 35, 40), scale)
        ImageDraw.Draw(canvas).line(
            [_scaled(point, scale) for point in ((left + 170, 236), (left + 176, 242), (left + 182, 236))],
            fill=(35, 35, 40),
            width=scale,
        )
        fields[name] = ImageChops.lighter(caption, _paint_mask(canvas, body, scale))
    action_caption, action_value = (("View", "Explore"), ("Mode", "Review"), ("Detail", "Inspect"))[layout]
    caption = _label(canvas, action_caption, (action_left, 190, action_left + 190, 216), (35, 35, 40), scale)
    action_box = (action_left, 222, action_left + 190, 258)
    _rectangle(canvas, action_box, scale, fill=accent)
    _label(canvas, action_value, action_box, "white", scale)
    action = ImageChops.lighter(caption, _paint_mask(canvas, action_box, scale))
    plot = (24, 324, 816, 532) if layout == 2 else (24, 344, 816, 574)
    _rectangle(canvas, plot, scale, fill="white", outline=(211, 218, 227), width=scale)
    if layout == 1:
        for row, values in enumerate((("Group", "Count", "Share"), ("North", "12", "24"), ("South", "18", "36"), ("West", "20", "40"))):
            for column, value in enumerate(values):
                cell = (24 + column * 264, 344 + row * 54, 288 + column * 264, 398 + row * 54)
                _rectangle(canvas, cell, scale, fill=(241, 244, 247) if row % 2 else "white", outline=(181, 190, 202), width=scale)
                _label(canvas, value, cell, (35, 35, 40), scale)
    else:
        _label(canvas, "Category", (44, plot[1] + 10, 350, plot[1] + 44), (35, 35, 40), scale)
        for index, left in enumerate((74, 214, 354, 494, 634)):
            top = plot[1] + 80 + (index % 3) * 20
            _rectangle(canvas, (left, top, left + 68, plot[3] - 24), scale, fill=colours[index % 3])
    legend_y = 548 if layout == 2 else 304
    legend_left = 376 if layout == 1 else 32
    legend = {}
    labels = (("North", "South", "West"), ("Alpha", "Beta", "Gamma"), ("Plan", "Actual", "Target"))[layout]
    for index, (name, colour) in enumerate(zip(labels, colours, strict=True)):
        left = legend_left + index * 144
        swatch = (left, legend_y + 5, left + 14, legend_y + 17)
        _rectangle(canvas, swatch, scale, fill=colour)
        text = _label(canvas, name, (left + 16, legend_y, left + 136, legend_y + 24), (35, 35, 40), scale)
        legend[f"swatch-{index}"] = _paint_mask(canvas, swatch, scale)
        legend[f"label-{index}"] = text
    return canvas, back, metadata, action, legend, fields, figures


def _assert_exclusive(canvas, layers, role, parts):
    captured = rendering.render(canvas, layers[role], []).getchannel("A")
    for name, paint in parts.items():
        missing = ImageChops.multiply(paint, ImageChops.invert(captured)).getbbox()
        assert missing is None, (name, role, missing, layers)
        for other in constants.LAYERS:
            if other != role:
                foreign = rendering.render(canvas, layers[other], []).getchannel("A")
                overlap = ImageChops.multiply(paint, foreign).getbbox()
                assert overlap is None, (name, role, other, overlap, layers)


@pytest.mark.parametrize("scale", [1, 2])
@pytest.mark.parametrize("layout", [0, 1, 2])
def test_client_selected_metadata_filter_actions_and_legends_keep_exclusive_complete_paint(scale, layout, client_capture):
    canvas, _, metadata, action, legend, fields, figures = _auxiliary_report(scale, layout)
    original = canvas.tobytes()
    layers = {role: [] for role in constants.LAYERS}
    layers["header"] = [metadata.getbbox()]
    layers["slicers"] = [paint.getbbox() for paint in fields.values()] + [action.getbbox()]
    layers["figures"] = [paint.getbbox() for paint in figures.values()]
    legend_region = Image.new("L", canvas.size)
    for paint in legend.values():
        legend_region = ImageChops.lighter(legend_region, paint)
    layers["chart-area"] = [legend_region.getbbox()]
    for regions in layers.values():
        if regions:
            client_capture(canvas, regions)
    assert canvas.tobytes() == original
    _assert_exclusive(canvas, layers, "header", {"metadata": metadata})
    _assert_exclusive(canvas, layers, "slicers", {"captioned-action": action})
    _assert_exclusive(canvas, layers, "chart-area", legend)
    _assert_exclusive(canvas, layers, "slicers", fields)
    _assert_exclusive(canvas, layers, "figures", figures)
