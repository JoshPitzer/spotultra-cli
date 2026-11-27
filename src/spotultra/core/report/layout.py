from dataclasses import dataclass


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


def left_aligned(frame: Frame, x: int, y: int, height: int, widths: list[int]) -> list[Box]:
    boxes = []
    for w in widths:
        boxes.append(Box(x, y, w, height))
        x += w + frame.gap
    return boxes


def right_aligned(frame: Frame, y: int, height: int, widths: list[int], right: int | None = None) -> list[Box]:
    boxes, x = [], frame.right if right is None else right
    for w in reversed(widths):
        x -= w
        boxes.append(Box(x, y, w, height))
        x -= frame.gap
    return list(reversed(boxes))


def centred(box: Box, height: int) -> int:
    return box.y + (box.height - height) // 2


def lines_for(count: int, per_line: int) -> int:
    return max(1, -(-count // per_line))


def bounds(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None
