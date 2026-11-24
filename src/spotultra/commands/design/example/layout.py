import hashlib
import json
import math

from .... import config, datafiles
from ....core.design import constants
from ....core.report import slots, text_metrics
from ....core.report.template import text_runs as template_text_runs

OVERLAY_FILE = config.data(*datafiles.EXAMPLE_RECORDS)["stage_files"]["text_layout"]


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["layout"]


def _font_size(target: dict, role: str) -> str | None:
    runs = target.get(_records()["target"]["typography"])
    run = runs.get(role) if isinstance(runs, dict) else None
    size = run.get("fontSize") if isinstance(run, dict) else None
    match = template_text_runs.TEXT_SIZE.fullmatch(size) if isinstance(size, str) else None
    if match and math.isfinite(float(match[1])) and float(match[1]) > 0:
        return size
    return None


def _size(record: dict) -> list[int] | None:
    records = _records()
    size = record.get(records["stage"]["canvas_size"])
    if isinstance(size, (list, tuple)) and len(size) == 2 and all(type(value) is int and value > 0 for value in size):
        return list(size)
    box = record.get(records["stage"]["targets"], {}).get(constants.CANVAS_TARGET, {}).get(records["target"]["box"])
    return [box[2] - box[0], box[3] - box[1]] if _box(box) else None


def _inputs(record: dict, specs: dict) -> dict:
    records = _records()
    keys, group, element_box = records["target"], records["element_group"], records["element"]["box"]
    suffix = records["target_suffixes"]["excludes"]
    targets = {}
    for name, spec in sorted(specs.items()):
        if not spec.get("slot"):
            continue
        target = record.get(records["stage"]["targets"], {}).get(name, {})
        held = {"status": target.get(keys["status"])}
        if target.get(keys["status"]) == records["statuses"]["captured"]:
            held.update(
                elements=[
                    {"region": region[group["region"]], "boxes": [item[element_box] for item in region[group["items"]]]}
                    for region in target.get(keys["elements"], [])
                ],
                regions=target.get(keys["regions"], []),
                names=target.get(keys["names"], {}),
                exclusions={key: target[key] for key in sorted(target) if key == keys["excludes"] or key.endswith(suffix)},
            )
            font_sizes = {role: size for role in spec.get("names", []) if (size := _font_size(target, role))}
            if font_sizes:
                held["font_sizes"] = font_sizes
        targets[name] = {"slot": spec["slot"], "names": spec.get("names", []), **held}
    return {"canvas_size": _size(record), "targets": targets}


def _fingerprint(record: dict, specs: dict) -> str:
    return hashlib.sha256(json.dumps(_inputs(record, specs), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _named(record: dict, specs: dict) -> dict:
    records = _records()
    keys, group, element_box = records["target"], records["element_group"], records["element"]["box"]
    named = {}
    for name, spec in specs.items():
        target = record.get(records["stage"]["targets"], {}).get(name, {})
        if not spec.get("slot") or target.get(keys["status"]) != records["statuses"]["captured"]:
            continue
        for role in spec.get("names", []):
            box = target.get(keys["names"], {}).get(role)
            if box is None:
                continue
            region = next(
                (item[group["region"]] for item in target.get(keys["elements"], []) if any(element[element_box] == box for element in item[group["items"]])),
                None,
            )
            named.setdefault(name, {})[role] = {"element": box, "region": region}
    return named


def resolve(record: dict, specs: dict) -> dict:
    records = _records()
    keys, room_keys, layout_keys = records["target"], records["text_room"], records["text_layout"]
    targets = records["stage"]["targets"]
    named = _named(record, specs)
    every = [
        tuple(item[records["element"]["box"]])
        for name, spec in specs.items()
        if spec.get("slot") and record.get(targets, {}).get(name, {}).get(keys["status"]) == records["statuses"]["captured"]
        for region in record[targets][name].get(keys["elements"], [])
        for item in region[records["element_group"]["items"]]
    ]
    shared = {tuple(item["element"]) for roles in named.values() for item in roles.values() if _box(item["element"])}
    rooms = {}
    for name, roles in named.items():
        for role, item in roles.items():
            if not _box(item["element"]) or not _box(item["region"]):
                continue
            box = tuple(item["element"])
            room = slots.room(box, tuple(item["region"]), [other for other in every if other != box], shared)
            rooms.setdefault(name, {})[role] = {room_keys["element"]: list(box), room_keys["box"]: list(room)}
    size = _size(record)
    if size:
        _fit_named(rooms, record, every, size[1])
    return {
        layout_keys["inputs_sha256"]: _fingerprint(record, specs),
        layout_keys["rooms"]: rooms,
        layout_keys["file"]: records["stage_files"]["text_layout"] if rooms else None,
    }


def placed(room: dict, alignment: str | None = None) -> tuple[int, int, int, int]:
    records = _records()
    keys = records["text_room"]
    left, top, right, bottom = room[keys["element"]]
    held = room[keys["box"]]
    line = room.get(keys["fit"], {}).get(records["text_fit"]["line_height"], bottom - top)
    start = max(held[1], min(top, (top + bottom - line) // 2))
    if alignment == "right":
        return held[0], start, min(held[2], right), held[3]
    if alignment == "center":
        reach = min(left + right - 2 * held[0], 2 * held[2] - left - right) // 2
        return (left + right) // 2 - reach, start, (left + right) // 2 + reach, held[3]
    return max(held[0], left), start, held[2], held[3]


def alignment(target: dict, role: str) -> str | None:
    run = (target.get(_records()["target"]["typography"]) or {}).get(role)
    return run.get("alignment") if isinstance(run, dict) else None


def _fit_named(rooms: dict, record: dict, elements: list[tuple], canvas_height: int) -> None:
    records = _records()
    keys, room_keys, fit_keys = records["target"], records["text_room"], records["text_fit"]
    suffix = records["target_suffixes"]["excludes"]
    named = [room for roles in rooms.values() for room in roles.values()]
    for name, roles in rooms.items():
        target = record[records["stage"]["targets"]][name]
        exclusions = [box for key, values in target.items() if key == keys["excludes"] or key.endswith(suffix) for box in values]
        for role, room in roles.items():
            font_size = _font_size(target, role)
            if not font_size:
                continue
            line_height = text_metrics.line_height(font_size)
            left, top, right, bottom = room[room_keys["box"]]
            glyph = tuple(room[room_keys["element"]])
            obstacles = [box for box in elements if box != glyph] + exclusions + [other[room_keys["box"]] for other in named if other is not room]
            across = [box for box in obstacles if box[0] < right and left < box[2]]
            above = max([0, *(min(top, box[3]) for box in across if box[1] < top)])
            below = min([canvas_height, *(max(bottom, box[1]) for box in across if box[3] > bottom)])
            required = max(0, line_height - (bottom - top))
            down = min(required, below - bottom)
            up = min(required - down, top - above)
            room[room_keys["fit"]] = {fit_keys["font_size"]: font_size, fit_keys["line_height"]: line_height, fit_keys["source_room"]: room[room_keys["box"]]}
            room[room_keys["box"]] = [left, top - up, right, bottom + down]


def _sized(node, path=()):
    if isinstance(node, dict):
        keys = _records()["design_node"]
        run = node.get(keys["typography"])
        size = run.get("fontSize") if isinstance(run, dict) else None
        if _box(node.get(keys["box"])) and isinstance(size, str) and template_text_runs.TEXT_SIZE.fullmatch(size):
            yield path, node[keys["box"]], size
        for key, child in node.items():
            yield from _sized(child, (*path, key))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _sized(child, (*path, index))


def _named_sizes(target: dict):
    names = _records()["target"]["names"]
    for role, box in (target.get(names) or {}).items():
        size = _font_size(target, role)
        if _box(box) and size:
            yield (names, role), box, size


def size_warnings(record: dict, guide: dict) -> list[dict]:
    records = _records()
    keys, warning, ids = records["target"], records["warning"], records["warning_ids"]
    warnings = []
    for name, target in sorted(record.get(records["stage"]["targets"], {}).items()):
        if not isinstance(target, dict) or target.get(keys["status"]) != records["statuses"]["captured"]:
            continue
        for path, box, size in (*_named_sizes(target), *_sized(target.get(keys["design"]), (keys["design"],))):
            height, em = box[3] - box[1], text_metrics.font_pixels(size)
            if guide["glyph_min"] * em <= height <= guide["glyph_max"] * em:
                continue
            where = ids["record_path"].format(name=name, path=ids["path_separator"].join(map(str, path)))
            warnings.append(
                {
                    warning["id"]: ids["text_size"].format(where=where),
                    warning["code"]: records["warning_codes"]["text_size_mismatch"],
                    warning["status"]: records["warning_statuses"]["active"],
                    warning["regions"]: [list(box)],
                    warning["message"]: guide["message"].format(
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
    records = _records()
    layout_keys, room_keys, fit_keys, warning = records["text_layout"], records["text_room"], records["text_fit"], records["warning"]
    warnings = []
    layout = record.get(records["stage"]["text_layout"])
    if not isinstance(layout, dict) or not isinstance(layout.get(layout_keys["rooms"]), dict):
        return []
    for name, roles in layout[layout_keys["rooms"]].items():
        if not isinstance(roles, dict):
            continue
        for role, room in roles.items():
            if not isinstance(room, dict) or not _box(room.get(room_keys["box"])):
                continue
            fit = room.get(room_keys["fit"])
            if not isinstance(fit, dict) or type(fit.get(fit_keys["line_height"])) is not int or not isinstance(fit.get(fit_keys["font_size"]), str):
                continue
            box = room[room_keys["box"]]
            height = box[3] - box[1]
            if fit[fit_keys["line_height"]] > height:
                warnings.append(
                    {
                        warning["id"]: records["warning_ids"]["text_fit"].format(name=name, role=role),
                        warning["code"]: records["warning_codes"]["text_line_overflow"],
                        warning["status"]: records["warning_statuses"]["active"],
                        warning["regions"]: [box],
                        warning["message"]: _messages()["fit"].format(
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
    records, messages = _records(), _messages()
    layout_keys, room_keys, fit_keys = records["text_layout"], records["text_room"], records["text_fit"]
    named, layout = _named(record, specs), record.get(records["stage"]["text_layout"])
    if layout is None and not named:
        return []
    if not isinstance(layout, dict) or set(layout) != {layout_keys["inputs_sha256"], layout_keys["rooms"], layout_keys["file"]}:
        return [messages["layout_keys"]]
    out = []
    if layout[layout_keys["inputs_sha256"]] != _fingerprint(record, specs):
        out.append(messages["stale"])
    expected_file = records["stage_files"]["text_layout"] if named else None
    if layout[layout_keys["file"]] != expected_file:
        out.append(messages["overlay"])
    rooms = layout[layout_keys["rooms"]]
    if not isinstance(rooms, dict):
        return [*out, messages["rooms"]]
    if set(rooms) != set(named):
        out.append(messages["targets"])
    size = _size(record)
    for name, roles in named.items():
        saved = rooms.get(name)
        if not isinstance(saved, dict) or set(saved) != set(roles):
            out.append(messages["roles"].format(name=name))
            continue
        _role_problems(name, roles, saved, record, records, messages, room_keys, fit_keys, size, out)
    return out


def _role_problems(name, roles, saved, record, records, messages, room_keys, fit_keys, size, out) -> None:
    for role, source in roles.items():
        item = saved[role]
        where = messages["where"].format(name=name, role=role)
        if (
            not isinstance(item, dict)
            or set(item) - {room_keys["element"], room_keys["box"], room_keys["fit"]}
            or item.get(room_keys["element"]) != source["element"]
        ):
            out.append(messages["element"].format(where=where))
            continue
        box, glyph, region = item.get(room_keys["box"]), source["element"], source["region"]
        if not _box(box):
            out.append(messages["box"].format(where=where))
            continue
        font_size = _font_size(record[records["stage"]["targets"]][name], role)
        fit = item.get(room_keys["fit"], {})
        if (
            not isinstance(fit, dict)
            or (fit and not font_size)
            or (
                font_size
                and (
                    fit.get(fit_keys["font_size"]) != font_size
                    or fit.get(fit_keys["line_height"]) != text_metrics.line_height(font_size)
                    or fit_keys["source_room"] not in fit
                )
            )
        ):
            out.append(messages["line_height"].format(where=where))
            continue
        _room_problems(box, glyph, region, fit, fit_keys, size, where, messages, out)


def _room_problems(box, glyph, region, fit, fit_keys, size, where, messages, out) -> None:
    original = fit.get(fit_keys["source_room"], box)
    if (
        not _box(glyph)
        or not _box(region)
        or not _box(original)
        or not _contains(region, original)
        or not _contains(original, glyph)
        or box[::2] != original[::2]
        or not _contains(box, original)
        or box[3] - box[1] > max(original[3] - original[1], fit.get(fit_keys["line_height"], 0))
    ):
        out.append(messages["contain"].format(where=where))
    if size is None or not _contains([0, 0, *size], box):
        out.append(messages["canvas"].format(where=where))
