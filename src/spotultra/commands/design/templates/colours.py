from .... import config

DESIGN_DIR = "design"
CONSTANTS_FILE = "constants.yaml"


def _shades() -> dict:
    return config.data(DESIGN_DIR, CONSTANTS_FILE)["shades"]


def mixed(colour: str, old: str, new: str) -> str:
    seen, before, after = (tuple(bytes.fromhex(value[1:])) for value in (colour, old, new))
    if seen == before:
        return new.upper()
    shades = _shades()
    for end in (255, 0):
        shares = [(c - b) / (end - b) for c, b in zip(seen, before, strict=True) if b != end]
        if shares and min(shares) > 0 and max(shares) < 1 and max(shares) - min(shares) <= shades["tint_spread"]:
            share = sum(shares) / len(shares)
            form = shades["colour"]
            return form["prefix"] + "".join(form["channel"].format(round(a + share * (end - a))) for a in after)
    return colour


def readable(colour: str, shipped: str, texts: list[str]) -> str:
    text = max(texts, key=lambda held: contrast(shipped, held))
    wanted = contrast(shipped, text)
    seen, end = tuple(bytes.fromhex(colour[1:])), 255 if _luminance(text) < _luminance(shipped) else 0
    shades = _shades()
    form, steps = shades["colour"], shades["shade_steps"]
    for step in range(steps + 1):
        shifted = form["prefix"] + "".join(form["channel"].format(round(c + (end - c) * step / steps)) for c in seen)
        if contrast(shifted, text) >= wanted:
            return shifted
    return shifted


def contrast(first: str, second: str) -> float:
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _luminance(colour: str) -> float:
    linear = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in bytes.fromhex(colour[1:])]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
