from PIL import Image, ImageDraw

FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "12pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}


BOX = [0, 0, 300, 120]


MODES = {"menu": "Dropdown", "range": "Between", "list": "Basic", "calendar": "RelativeDatePicker", "buttons": {"visual": "advancedSlicerVisual"}}


def _role(box, **style):
    return {"box": list(box), "alignment": "left", "typography": {**FONT, **style}}


def _choice():
    return {
        "box": list(BOX),
        "mode": "menu",
        "field_type": "text",
        "surface": {"background": None, "border": None, "radius": 0, "shadow": False, "padding": 0},
        "header": _role([15, 13, 80, 28], fontWeight="bold"),
        "items": {"box": [10, 40, 290, 80], "text": _role([15, 47, 50, 66]), "radius": 0},
        "slider": None,
    }


def _stage(*choices):
    return {
        "status": "captured",
        "elements": [{"region": list(BOX), "items": [{"box": list(BOX), "fill": "#FFFFFF", "ink": "#F0F4FD", "parts": []}]}],
        "design": list(choices) or [_choice()],
    }


def _canvas():
    image = Image.new("RGB", (300, 120), "#EFF2FA")
    draw = ImageDraw.Draw(image)
    draw.rectangle((17, 15, 30, 24), fill="#112233")
    draw.rectangle((10, 40, 289, 79), fill="#FFFFFF", outline="#778899")
    draw.rectangle((18, 50, 28, 62), fill="#445566")
    draw.rectangle((14, 99, 286, 102), fill="#554433")
    return image


def _properties(style, group, part="objects"):
    return style[part][group][0]["properties"]
