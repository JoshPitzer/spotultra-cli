import hashlib
import json
import math

from .... import config
from ....core.report import slots, text_metrics
from ....core.report.template import text_runs as template_text_runs

OVERLAY_FILE = "canvas-text-layout.png"
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["layout"]


def _font_size(target: dict, role: str) -> str | None:
    runs = target.get("typography")
    run = runs.get(role) if isinstance(runs, dict) else None
    size = run.get("fontSize") if isinstance(run, dict) else None
    match = template_text_runs.TEXT_SIZE.fullmatch(size) if isinstance(size, str) else None
    if match and math.isfinite(float(match[1])) and float(match[1]) > 0:
        return size
    return None


def _size(record: dict) -> list[int] | None:
    size = record.get("canvas_size")
    if isinstance(size, (list, tuple)) and len(size) == 2 and all(type(value) is int and value > 0 for value in size):
        return list(size)
    box = record.get("targets", {}).get("canvas-content", {}).get("box")
    return [box[2] - box[0], box[3] - box[1]] if _box(box) else None


def _inputs(record: dict, specs: dict) -> dict:
    targets = {}
    for name, spec in sorted(specs.items()):
        if not spec.get("slot"):
            continue
        target = record.get("targets", {}).get(name, {})
        held = {"status": target.get("status")}
        if target.get("status") == "captured":
            held.update(
                elements=[{"region": region["region"], "boxes": [item["box"] for item in region["items"]]} for region in target.get("elements", [])],
                regions=target.get("regions", []),
                names=target.get("names", {}),
                exclusions={key: target[key] for key in sorted(target) if key == "excludes" or key.endswith("_excludes")},
            )
            font_sizes = {role: size for role in spec.get("names", []) if (size := _font_size(target, role))}
            if font_sizes:
                held["font_sizes"] = font_sizes
        targets[name] = {"slot": spec["slot"], "names": spec.get("names", []), **held}
    return {"canvas_size": _size(record), "targets": targets}


def _fingerprint(record: dict, specs: dict) -> str:
    return hashlib.sha256(json.dumps(_inputs(record, specs), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _named(record: dict, specs: dict) -> dict:
    named = {}
    for name, spec in specs.items():
        target = record.get("targets", {}).get(name, {})
        if not spec.get("slot") or target.get("status") != "captured":
            continue
        for role in spec.get("names", []):
            box = target.get("names", {}).get(role)
            if box is None:
                continue
            region = next((item["region"] for item in target.get("elements", []) if any(element["box"] == box for element in item["items"])), None)
            named.setdefault(name, {})[role] = {"element": box, "region": region}
    return named


def resolve(record: dict, specs: dict) -> dict:
    named = _named(record, specs)
    every = [
        tuple(item["box"])
        for name, spec in specs.items()
        if spec.get("slot") and record.get("targets", {}).get(name, {}).get("status") == "captured"
        for region in record["targets"][name].get("elements", [])
        for item in region["items"]
    ]
    shared = {tuple(item["element"]) for roles in named.values() for item in roles.values() if _box(item["element"])}
    rooms = {}
    for name, roles in named.items():
        for role, item in roles.items():
            if not _box(item["element"]) or not _box(item["region"]):
                continue
            box = tuple(item["element"])
            room = slots.room(box, tuple(item["region"]), [other for other in every if other != box], shared)
            rooms.setdefault(name, {})[role] = {"element": list(box), "box": list(room)}
    size = _size(record)
    if size:
        _fit_named(rooms, record, every, size[1])
    return {"inputs_sha256": _fingerprint(record, specs), "rooms": rooms, "file": OVERLAY_FILE if rooms else None}


def placed(room: dict, alignment: str | None = None) -> tuple[int, int, int, int]:
    left, top, right, bottom = room["element"]
    held = room["box"]
    line = room.get("fit", {}).get("line_height", bottom - top)
    start = max(held[1], min(top, (top + bottom - line) // 2))
    if alignment == "right":
        return held[0], start, min(held[2], right), held[3]
    if alignment == "center":
        reach = min(left + right - 2 * held[0], 2 * held[2] - left - right) // 2
        return (left + right) // 2 - reach, start, (left + right) // 2 + reach, held[3]
    return max(held[0], left), start, held[2], held[3]


def alignment(target: dict, role: str) -> str | None:
    run = (target.get("typography") or {}).get(role)
    return run.get("alignment") if isinstance(run, dict) else None


def _fit_named(rooms: dict, record: dict, elements: list[tuple], canvas_height: int) -> None:
    named = [room for roles in rooms.values() for room in roles.values()]
    for name, roles in rooms.items():
        target = record["targets"][name]
        exclusions = [box for key, values in target.items() if key == "excludes" or key.endswith("_excludes") for box in values]
        for role, room in roles.items():
            font_size = _font_size(target, role)
            if not font_size:
                continue
            line_height = text_metrics.line_height(font_size)
            left, top, right, bottom = room["box"]
            glyph = tuple(room["element"])
            obstacles = [box for box in elements if box != glyph] + exclusions + [other["box"] for other in named if other is not room]
            across = [box for box in obstacles if box[0] < right and left < box[2]]
            above = max([0, *(min(top, box[3]) for box in across if box[1] < top)])
            below = min([canvas_height, *(max(bottom, box[1]) for box in across if box[3] > bottom)])
            required = max(0, line_height - (bottom - top))
            down = min(required, below - bottom)
            up = min(required - down, top - above)
            room["fit"] = {"font_size": font_size, "line_height": line_height, "source_room": room["box"]}
            room["box"] = [left, top - up, right, bottom + down]


def _sized(node, path=()):
    if isinstance(node, dict):
        run = node.get("typography")
        size = run.get("fontSize") if isinstance(run, dict) else None
        if _box(node.get("box")) and isinstance(size, str) and template_text_runs.TEXT_SIZE.fullmatch(size):
            yield path, node["box"], size
        for key, child in node.items():
            yield from _sized(child, (*path, key))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _sized(child, (*path, index))


def _named_sizes(target: dict):
    for role, box in (target.get("names") or {}).items():
        size = _font_size(target, role)
        if _box(box) and size:
            yield ("names", role), box, size


def size_warnings(record: dict, guide: dict) -> list[dict]:
    warnings = []
    for name, target in sorted(record.get("targets", {}).items()):
        if not isinstance(target, dict) or target.get("status") != "captured":
            continue
        for path, box, size in (*_named_sizes(target), *_sized(target.get("design"), ("design",))):
            height, em = box[3] - box[1], text_metrics.font_pixels(size)
            if guide["glyph_min"] * em <= height <= guide["glyph_max"] * em:
                continue
            where = f"{name}.{'.'.join(map(str, path))}"
            warnings.append(
                {
                    "id": f"text-size-{where}",
                    "code": "text-size-mismatch",
                    "status": "active",
                    "regions": [list(box)],
                    "message": guide["message"].format(
                        where=where,
                        height=height,
                        size=size,
                        em=round(em),
                        low_share=guide["glyph_min"],
                        high_share=guide["glyph_max"],
                        low=math.ceil(height / guide["glyph_max"] * 72 / 96),
                        high=math.floor(height / guide["glyph_min"] * 72 / 96),
                    ),
                }
            )
    return warnings


def fit_warnings(record: dict) -> list[dict]:
    warnings = []
    layout = record.get("text_layout")
    if not isinstance(layout, dict) or not isinstance(layout.get("rooms"), dict):
        return []
    for name, roles in layout["rooms"].items():
        if not isinstance(roles, dict):
            continue
        for role, room in roles.items():
            if not isinstance(room, dict) or not _box(room.get("box")):
                continue
            fit = room.get("fit")
            fit_keys = _records()["text_fit"]
            if not isinstance(fit, dict) or type(fit.get("line_height")) is not int or not isinstance(fit.get("font_size"), str):
                continue
            box = room["box"]
            height = box[3] - box[1]
            if fit["line_height"] > height:
                warnings.append(
                    {
                        "id": f"text-fit-{name}-{role}",
                        "code": "text-line-overflow",
                        "status": "active",
                        "regions": [box],
                        "message": _messages()["fit"].format(
                            name=name, role=role, height=height, font_size=fit[fit_keys["font_size"]], line_height=fit[fit_keys["line_height"]]
                        ),
                    }
                )
    return warnings


def _box(value: object) -> bool:
    return isinstance(value, (list, tuple)) and len(value) == 4 and all(type(number) is int for number in value) and value[0] < value[2] and value[1] < value[3]


def _contains(outer: list | tuple, inner: list | tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def problems(record: dict, specs: dict) -> list[str]:
    named, layout = _named(record, specs), record.get("text_layout")
    if layout is None and not named:
        return []
    if not isinstance(layout, dict) or set(layout) != {"inputs_sha256", "rooms", "file"}:
        return [_messages()["layout_keys"]]
    out = []
    if layout["inputs_sha256"] != _fingerprint(record, specs):
        out.append("text layout is stale for the current staged geometry")
    expected_file = OVERLAY_FILE if named else None
    if layout["file"] != expected_file:
        out.append("text layout overlay file does not match its named text")
    rooms = layout["rooms"]
    if not isinstance(rooms, dict):
        return [*out, "text layout rooms must be a mapping of targets and named roles"]
    if set(rooms) != set(named):
        out.append("text layout must cover exactly the targets with named text")
    size = _size(record)
    for name, roles in named.items():
        saved = rooms.get(name)
        if not isinstance(saved, dict) or set(saved) != set(roles):
            out.append(f"text layout {name} must cover exactly its present named roles")
            continue
        for role, source in roles.items():
            item = saved[role]
            where = f"text layout {name}.{role}"
            if not isinstance(item, dict) or set(item) - {"element", "box", "fit"} or item.get("element") != source["element"]:
                out.append(f"{where} must reference its current measured element and resolved box")
                continue
            box, glyph, region = item.get("box"), source["element"], source["region"]
            if not _box(box):
                out.append(f"{where} needs a positive box with four whole pixel coordinates")
                continue
            font_size = _font_size(record["targets"][name], role)
            fit = item.get("fit", {})
            if (
                not isinstance(fit, dict)
                or (fit and not font_size)
                or (
                    font_size
                    and (fit.get("font_size") != font_size or fit.get("line_height") != text_metrics.line_height(font_size) or "source_room" not in fit)
                )
            ):
                out.append(f"{where} needs a current line-height estimate for its reviewed typography")
                continue
            original = fit.get("source_room", box)
            if (
                not _box(glyph)
                or not _box(region)
                or not _box(original)
                or not _contains(region, original)
                or not _contains(original, glyph)
                or box[::2] != original[::2]
                or not _contains(box, original)
                or box[3] - box[1] > max(original[3] - original[1], fit.get("line_height", 0))
            ):
                out.append(f"{where} must contain its measured element inside its source region")
            if size is None or not _contains([0, 0, *size], box):
                out.append(f"{where} must lie inside the canvas")
    return out
