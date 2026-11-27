from pathlib import Path

from PIL import ExifTags, Image, ImageOps

from .... import config, datafiles
from ....errors import ProjectError
from ..constants import framing_data
from ..shades import parse_colour


def load(path: Path) -> Image.Image:
    texts = config.data(*datafiles.MESSAGES_CORE_DESIGN)["loading"]
    if not path.is_file():
        raise ProjectError(texts["missing"].format(path=path))
    matte = framing_data()["matte"]
    records = config.data(*datafiles.EXAMPLE_RECORDS)
    keys = records["input_normalization"]
    try:
        with Image.open(path) as source:
            encoded_size, encoded_mode = list(source.size), source.mode
            exif = source.getexif()
            orientation = exif.get(ExifTags.Base.Orientation)
            if orientation is not None and type(orientation) is not int:
                del exif[ExifTags.Base.Orientation]
                source.info["exif"] = exif.tobytes()
                orientation = None
            upright = ImageOps.exif_transpose(source)
            has_alpha = "A" in upright.getbands() or "transparency" in upright.info
            composited = False
            alpha_corners = None
            if has_alpha:
                rgba = upright.convert("RGBA")
                composited = rgba.getchannel("A").getextrema()[0] < 255
                alpha_corners = _alpha_corners(rgba.getchannel("A")) if composited else None
                image = Image.alpha_composite(Image.new("RGBA", upright.size, parse_colour(matte)), rgba).convert("RGB") if composited else rgba.convert("RGB")
                image.info.update(upright.info)
                image.info.pop("transparency", None)
            else:
                image = upright.convert("RGB")
            image.info[records["target"]["input_normalization"]] = {
                keys["encoded_size"]: encoded_size,
                keys["encoded_mode"]: encoded_mode,
                keys["exif_orientation"]: orientation,
                keys["orientation_applied"]: orientation in range(2, 9) if orientation is not None else False,
                keys["alpha_composited"]: composited,
                keys["alpha_matte"]: matte if composited else None,
                keys["alpha_corners"]: alpha_corners,
            }
            return image
    except (OSError, ValueError) as e:
        raise ProjectError(texts["unreadable"].format(path=path, error=e)) from None


def _alpha_corners(alpha: Image.Image) -> dict[str, int]:
    w, h = alpha.size
    px = alpha.load()
    names = config.data(*datafiles.EXAMPLE_RECORDS)["corner_names"]
    starts = {
        names["top_left"]: (0, 0, 1, 1),
        names["top_right"]: (w - 1, 0, -1, 1),
        names["bottom_left"]: (0, h - 1, 1, -1),
        names["bottom_right"]: (w - 1, h - 1, -1, -1),
    }
    out = {}
    limit = max(1, min(w, h) // 2 + 1)
    for name, (x0, y0, sx, sy) in starts.items():
        across = next((d for d in range(limit) if px[x0 + d * sx, y0]), limit)
        down = next((d for d in range(limit) if px[x0, y0 + d * sy]), limit)
        out[name] = max(across, down) if across and down else 0
    return out
