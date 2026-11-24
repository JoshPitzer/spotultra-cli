import math

from ..... import config, datafiles
from .....core.report import pbir, slots
from .....errors import ProjectError
from . import samples

LEGEND_POSITIONS = tuple(pbir.names()["visual_legend_positions"])
LABEL_POSITIONS = tuple(pbir.names()["label_position_values"]["chart"])


def chart_appearance(value: object, parent: tuple) -> dict:
    texts, keys = samples.messages(), samples.records()
    chart, marks_keys, role = keys["visual_chart"], keys["visual_marks"], keys["visual_role"]
    if not isinstance(value, dict) or set(value) != set(chart.values()):
        raise ProjectError(texts["chart_keys"])
    marks = value[chart["marks"]]
    if not isinstance(marks, dict) or set(marks) != set(marks_keys.values()):
        raise ProjectError(texts["marks"])
    transparency = marks[marks_keys["transparency"]]
    if type(transparency) not in (int, float) or not math.isfinite(transparency) or not 0 <= transparency <= 100:
        raise ProjectError(texts["mark_transparency"])
    if any(type(marks[marks_keys[name]]) is not bool for name in ("border", "gradient")):
        raise ProjectError(texts["mark_flags"])
    found = {chart["marks"]: dict(marks)}
    for name, shown in (("axis", "axis_name"), ("legend", "legend_name"), ("labels", "labels_name")):
        key = chart[name]
        given = value[key]
        if given is None:
            found[key] = None
            continue
        if name == "axis":
            found[key] = samples.text_role(given, parent, texts[shown])
            continue
        positions = LEGEND_POSITIONS if name == "legend" else LABEL_POSITIONS
        optional = {role["binding"]} if name == "legend" else set()
        if not isinstance(given, dict) or set(given) - optional != samples.ROLE_KEYS | {role["position"]} or given[role["position"]] not in positions:
            raise ProjectError(texts["chart_role"].format(key=key, positions=config.listed(positions)))
        found[key] = {**samples.text_role({item: given[item] for item in samples.ROLE_KEYS}, parent, texts[shown]), role["position"]: given[role["position"]]}
        if role["binding"] in given:
            if given[role["binding"]] not in slots.LEGEND_BINDINGS:
                raise ProjectError(texts["legend_binding"].format(bindings=config.listed(slots.LEGEND_BINDINGS)))
            found[key][role["binding"]] = given[role["binding"]]
    return found


def _columns(value: object, parent: tuple) -> list[dict]:
    texts, keys, values = samples.messages(), samples.records(), config.data(*datafiles.REPORT_SLOTS)
    column, bars_keys = keys["visual_column"], keys["visual_databars"]
    if not isinstance(value, list):
        raise ProjectError(texts["columns"])
    found = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != set(column.values()):
            raise ProjectError(texts["column_keys"])
        index, kind = item[column["index"]], item[column["type"]]
        if type(index) is not int or index < 0 or index in found:
            raise ProjectError(texts["column_index"])
        if kind not in values["field_types"].values():
            raise ProjectError(texts["column_type"])
        bars = item[column["databars"]]
        if bars is not None:
            if kind != values["databar_type"]:
                raise ProjectError(texts["databars_number"])
            if not isinstance(bars, dict) or set(bars) != set(bars_keys.values()):
                raise ProjectError(texts["databars"])
            if any(type(bars[bars_keys[name]]) is not bool for name in ("hide_text", "reverse")):
                raise ProjectError(texts["databars_flags"])
            positive = samples.sampled(bars[bars_keys["positive"]], parent, texts["positive_name"])
            if positive is None:
                raise ProjectError(texts["databars_positive"])
            bars = {
                bars_keys["positive"]: positive,
                **{
                    bars_keys[name]: samples.sampled(bars[bars_keys[name]], parent, texts["databar_name"].format(key=bars_keys[name]))
                    for name in ("negative", "axis")
                },
                **{bars_keys[name]: bars[bars_keys[name]] for name in ("hide_text", "reverse")},
            }
        found[index] = {column["index"]: index, column["type"]: kind, column["databars"]: bars}
    return [found[index] for index in sorted(found)]


def grid_appearance(value: object, parent: tuple) -> dict:
    texts, keys = samples.messages(), samples.records()
    grid, lines_keys = keys["visual_grid"], keys["visual_lines"]
    if not isinstance(value, dict) or set(value) != set(grid.values()):
        raise ProjectError(texts["grid_keys"])
    if type(value[grid["heatmap"]]) is not bool:
        raise ProjectError(texts["heatmap"])
    lines = value[grid["lines"]]
    if not isinstance(lines, dict) or set(lines) != set(lines_keys.values()):
        raise ProjectError(texts["lines"])
    width = lines[lines_keys["width"]]
    if type(width) not in (int, float) or not math.isfinite(width) or width < 0:
        raise ProjectError(texts["line_width"])
    return {
        **{
            grid[name]: samples.text_role(value[grid[name]], parent, texts[shown], True)
            for name, shown in (("header", "header_name"), ("values", "values_name"))
        },
        grid["alternate"]: samples.sampled(value[grid["alternate"]], parent, texts["alternate_name"]),
        grid["total"]: samples.text_role(value[grid["total"]], parent, texts["total_name"], True) if value[grid["total"]] is not None else None,
        grid["lines"]: {
            lines_keys["width"]: width,
            **{
                lines_keys[name]: samples.sampled(lines[lines_keys[name]], parent, texts["line_name"].format(key=lines_keys[name]))
                for name in ("horizontal", "vertical")
            },
        },
        grid["heatmap"]: value[grid["heatmap"]],
        grid["columns"]: _columns(value[grid["columns"]], parent),
    }
