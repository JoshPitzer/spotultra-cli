from dataclasses import dataclass

from .theme import Theme


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    margin: int
    gap: int
    top: int
    grid: int
    columns: int = 0
    chrome: bool = True

    @property
    def content_width(self) -> int:
        return self.width - 2 * self.margin

    @property
    def right(self) -> int:
        return self.width - self.margin


def page_frame(theme: Theme) -> Frame:
    return Frame(
        theme.size("width"), theme.size("height"), theme.size("margin"), theme.size("gap"), theme.size("top"), theme.size("grid"), theme.size("columns")
    )


def tooltip_frame(theme: Theme) -> Frame:
    width, height = (int(v) for v in theme.layout["tooltip_size"])
    return Frame(width, height, theme.size("tooltip_margin"), theme.size("tooltip_gap"), theme.size("tooltip_top"), theme.size("grid"), chrome=False)


def snap(frame: Frame, value: int) -> int:
    return value // frame.grid * frame.grid


def split_row(frame: Frame, y: int, height: int, weights: list[float], x0: int | None = None, width: int | None = None, grid: bool = False) -> list[Box]:
    x = frame.margin if x0 is None else x0
    span = frame.content_width if width is None else width
    right = x + span
    available = span - frame.gap * (len(weights) - 1)
    boxes = []
    if grid and frame.columns > 0:
        unit = (span - frame.gap * (frame.columns - 1)) / frame.columns
        spans = [int(w) for w in weights]
        full = sum(spans) == frame.columns
        for i, count in enumerate(spans):
            w = right - x if full and i == len(spans) - 1 else snap(frame, round(unit * count + frame.gap * (count - 1)))
            boxes.append(Box(x, y, w, height))
            x += w + frame.gap
        return boxes
    for i, weight in enumerate(weights):
        w = snap(frame, round(available * weight / sum(weights))) if i < len(weights) - 1 else right - x
        boxes.append(Box(x, y, w, height))
        x += w + frame.gap
    return boxes


def header(theme: Theme, frame: Frame, slicers: int) -> tuple[Box, list[Box]]:
    band, slicer_h, slicer_w = theme.size("header_height"), theme.size("slicer_height"), theme.size("slicer_width")
    first_x = frame.right - slicers * slicer_w - max(slicers - 1, 0) * frame.gap
    title_right = first_x - frame.gap if slicers else frame.right
    inset = theme.size("title_inset")
    title = Box(frame.margin, frame.top + inset, title_right - frame.margin, band - 2 * inset)
    y = frame.top + (band - slicer_h) // 2
    return title, [Box(first_x + i * (slicer_w + frame.gap), y, slicer_w, slicer_h) for i in range(slicers)]


def first_row_y(theme: Theme, frame: Frame) -> int:
    return frame.top + theme.size("header_height") + frame.gap if frame.chrome else frame.top


def footer_y(theme: Theme, frame: Frame) -> int:
    return frame.height - frame.margin - theme.size("footer_height")


def content_bottom(theme: Theme, frame: Frame, with_footer: bool) -> int:
    return footer_y(theme, frame) - frame.gap if with_footer else frame.height - frame.margin


def right_aligned(frame: Frame, y: int, height: int, widths: list[int]) -> list[Box]:
    boxes, x = [], frame.right
    for w in reversed(widths):
        x -= w
        boxes.append(Box(x, y, w, height))
        x -= frame.gap
    return list(reversed(boxes))


def card_lines(theme: Theme, frame: Frame, count: int) -> int:
    per_line = max(1, (frame.content_width + frame.gap) // (theme.size("card_min_width") + frame.gap))
    return max(1, -(-count // per_line))
