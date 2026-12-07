import re
import unicodedata
import uuid
from datetime import UTC, datetime

from ... import config, datafiles
from ...errors import SpecError


def names() -> dict:
    return config.data(*datafiles.FORMATS_PBIR)


def _values() -> dict:
    return config.data(*datafiles.REPORT_PBIR)


SCHEMA = names()["schema"]["root"]
PAGE_VISUAL_ID_MAX_LENGTH = _values()["page_visual_id_max_length"]


def schema_url(name: str) -> str:
    schema = names()["schema"]
    return schema["urls"][name].format(root=schema["root"])


def literal(value) -> dict:
    forms, query = names()["literals"], names()["query"]
    if value is None:
        text = forms["null_value"]
    elif isinstance(value, bool):
        text = forms["true_value"] if value else forms["false_value"]
    elif isinstance(value, (int, float)):
        text = forms["number"].format(value=value)
    else:
        text = forms["text"].format(value=str(value).replace(forms["quote"], forms["quote_escaped"]))
    return {query["expr"]: {query["literal"]: {query["value"]: text}}}


def solid(hex_color: str) -> dict:
    fill = names()["fill"]
    return {fill["solid"]: {fill["color"]: literal(hex_color)}}


def datetime_literal(value) -> dict:
    forms, query, written = names()["literals"], names()["query"], _values()["datetime"]
    try:
        if not isinstance(value, (str, datetime)):
            raise ValueError
        parsed = config.parse(value) if isinstance(value, str) else value
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
        encoded = parsed.isoformat(timespec=written["timespec"])
    except ValueError:
        raise SpecError(config.data(*datafiles.MESSAGES_CORE_REPORT)["pbir"]["datetime"]) from None
    return {query["expr"]: {query["literal"]: {query["value"]: forms["datetime"].format(value=encoded)}}}


def resource(name: str) -> dict:
    query = names()["query"]
    return {query["expr"]: {query["resource"]: {query["package_name"]: names()["resources"]["package"], query["package_type"]: 1, query["item_name"]: name}}}


def measure_color(measure_field: dict) -> dict:
    fill, query = names()["fill"], names()["query"]
    return {fill["solid"]: {fill["color"]: {query["expr"]: measure_field}}}


def field(kind: str, entity: str, prop: str) -> dict:
    query = names()["query"]
    return {kind: {query["expression"]: {query["source_ref"]: {query["entity"]: entity}}, query["property"]: prop}}


def projection(kind: str, entity: str, prop: str, label: str | None = None) -> dict:
    keys = names()["projection"]
    p = {
        keys["field"]: field(kind, entity, prop),
        keys["query_ref"]: names()["projection_values"]["query_ref"].format(entity=entity, prop=prop),
        keys["native_query_ref"]: prop,
    }
    if label:
        p[keys["display_name"]] = label
    return p


def categorical_filter(name: str, entity: str, prop: str, values: list[str], negate: bool = False) -> dict:
    vocab = names()
    query, sources, codes, keys, kinds = vocab["query"], vocab["query_sources"], vocab["query_values"], vocab["filter"], vocab["filter_values"]
    column = {query["column"]: {query["expression"]: {query["source_ref"]: {query["source"]: sources["table"]}}, query["property"]: prop}}
    condition = {query["in"]: {query["expressions"]: [column], query["values"]: [[{query["literal"]: {query["value"]: v}}] for v in values]}}
    if negate:
        condition = {query["not"]: {query["expression"]: condition}}
    return {
        keys["name"]: name,
        keys["field"]: field(query["column"], entity, prop),
        keys["type"]: kinds["categorical"],
        keys["how_created"]: kinds["how_created"],
        keys["filter"]: {
            query["version"]: codes["version"],
            query["from"]: [{query["name"]: sources["table"], query["entity"]: entity, query["type"]: 0}],
            query["where"]: [{query["condition"]: condition}],
        },
    }


def field_card(name: str, entity: str, prop: str) -> dict:
    vocab = names()
    keys = vocab["filter"]
    return {keys["name"]: name, keys["field"]: field(vocab["query"]["column"], entity, prop), keys["type"]: vocab["filter_values"]["categorical"]}


def measure_filter(name: str, entity: str, measure: str, kind: int, literal: str) -> dict:
    vocab = names()
    query, sources, codes, keys, kinds = vocab["query"], vocab["query_sources"], vocab["query_values"], vocab["filter"], vocab["filter_values"]
    left = {query["measure"]: {query["expression"]: {query["source_ref"]: {query["source"]: sources["table"]}}, query["property"]: measure}}
    compared = {query["comparison_kind"]: kind, query["left"]: left, query["right"]: {query["literal"]: {query["value"]: literal}}}
    return {
        keys["name"]: name,
        keys["field"]: field(query["measure"], entity, measure),
        keys["type"]: kinds["advanced"],
        keys["how_created"]: kinds["how_created"],
        keys["filter"]: {
            query["version"]: codes["version"],
            query["from"]: [{query["name"]: sources["table"], query["entity"]: entity, query["type"]: 0}],
            query["where"]: [{query["condition"]: {query["comparison"]: compared}}],
        },
    }


def topn_filter(name: str, entity: str, prop: str, n: int, measure_entity: str, measure: str) -> dict:
    vocab = names()
    query, sources, codes, keys, kinds = vocab["query"], vocab["query_sources"], vocab["query_values"], vocab["filter"], vocab["filter_values"]
    column = {query["column"]: {query["expression"]: {query["source_ref"]: {query["source"]: sources["dimension"]}}, query["property"]: prop}}
    ordered = {query["measure"]: {query["expression"]: {query["source_ref"]: {query["source"]: sources["fact"]}}, query["property"]: measure}}
    subquery = {
        query["version"]: codes["version"],
        query["from"]: [
            {query["name"]: sources["dimension"], query["entity"]: entity, query["type"]: 0},
            {query["name"]: sources["fact"], query["entity"]: measure_entity, query["type"]: 0},
        ],
        query["select"]: [column | {query["name"]: codes["select_name"]}],
        query["order_by"]: [{query["direction"]: codes["descending"], query["expression"]: ordered}],
        query["top"]: n,
    }
    nested = {query["subquery"]: {query["query"]: subquery}}
    within = {query["in"]: {query["expressions"]: [column], query["table"]: {query["source_ref"]: {query["source"]: sources["subquery"]}}}}
    return {
        keys["name"]: name,
        keys["field"]: field(query["column"], entity, prop),
        keys["type"]: kinds["top_n"],
        keys["how_created"]: kinds["how_created"],
        keys["filter"]: {
            query["version"]: codes["version"],
            query["from"]: [
                {query["name"]: sources["subquery"], query["expression"]: nested, query["type"]: codes["subquery_source"]},
                {query["name"]: sources["dimension"], query["entity"]: entity, query["type"]: 0},
            ],
            query["where"]: [{query["condition"]: within}],
        },
    }


def styled(node, where: str = ""):
    if isinstance(node, dict):
        shorthand = _values()["styled"]
        if set(node) == {shorthand["resource"]}:
            return resource(node[shorthand["resource"]])
        if set(node) == {names()["fill"]["solid"]}:
            return solid(node[names()["fill"]["solid"]])
        if set(node) == {shorthand["date_time"]}:
            return datetime_literal(node[shorthand["date_time"]])
        selector, member = names()["objects"]["selector"], _values()["styled"]["member"]
        return {k: (v if k == selector else styled(v, member.format(where=where, key=k))) for k, v in node.items()}
    if isinstance(node, list):
        return [styled(v, where) for v in node]
    return literal(node)


def merge_entries(objects: dict, key: str, entries: list) -> None:
    keys = names()["objects"]
    existing = objects.setdefault(key, [])
    for entry in entries:
        matched = next((e for e in existing if e.get(keys["selector"]) == entry.get(keys["selector"])), None)
        if matched is not None:
            matched.setdefault(keys["properties"], {}).update(entry.get(keys["properties"], {}))
        else:
            existing.append(entry)


def panel_container(style: dict) -> dict:
    objects, props = names()["objects"], names()["properties"]
    native = styled(style)
    for source, entry in zip(style.get(objects["border"], []), native.get(objects["border"], []), strict=True):
        properties = source[objects["properties"]]
        radius = props["radius"]
        if properties.get(props["show"]) is False and isinstance(properties.get(radius), (int, float)) and properties[radius] > 0:
            border = entry[objects["properties"]]
            border.update({props["show"]: literal(True), props["width"]: literal(0)})
            fill = next(
                (
                    background[objects["properties"]].get(props["color"])
                    for background in native.get(objects["background"], [])
                    if not background.get(objects["selector"])
                ),
                None,
            )
            if fill:
                border[props["color"]] = fill
    return native


def properties(objects: dict, key: str, index: int = 0) -> dict:
    keys = names()["objects"]
    entries = objects.setdefault(key, [])
    while len(entries) <= index:
        entries.append({keys["properties"]: {}})
    return entries[index].setdefault(keys["properties"], {})


def run(text: str, style: dict) -> dict:
    words, keys = _values()["text"], names()["text_run"]
    transforms = words["transforms"]
    transform = style.get("transform", transforms["none"])
    value = text.upper() if transform == transforms["upper"] else text.lower() if transform == transforms["lower"] else text
    spacing = style.get("character_spacing", "")
    if spacing:
        value = re.sub(words["word"], lambda match: spacing.join(_characters(match.group())), value)
    return {keys["value"]: value, keys["text_style"]: {k: v for k, v in style.items() if k not in ("transform", "character_spacing", "alignment")}}


def _characters(word: str) -> list[str]:
    out: list[str] = []
    for char in word:
        code = ord(char)
        attached = unicodedata.category(char).startswith("M") or char == "‍" or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F
        regional_pair = out and len(out[-1]) == 1 and 0x1F1E6 <= ord(out[-1]) <= 0x1F1FF and 0x1F1E6 <= code <= 0x1F1FF
        if out and (attached or regional_pair or out[-1].endswith("‍")):
            out[-1] += char
        else:
            out.append(char)
    return out


def paragraphs(runs: dict, text: str) -> list[dict]:
    markup, key = _values()["paragraphs"], names()["paragraph"]["text_runs"]
    out = []
    for line in str(text).strip().split(markup["line_break"]):
        if line.startswith(markup["heading"]):
            out.append({key: [run(line.removeprefix(markup["heading"]), runs["heading"])]})
            continue
        match = re.match(markup["lead"], line)
        parts = [run(match.group(1) + markup["lead_gap"], runs["lead"]), run(match.group(2), runs["body"])] if match else [run(line, runs["body"])]
        out.append({key: parts})
    return out


def gradient(low: str, high: str, nulls: str, measure_field: dict) -> dict:
    vocab = names()
    keys, query, fill, text = vocab["gradient"], vocab["query"], vocab["fill"], vocab["literals"]["text"]
    rule = {
        keys["linear"]: {
            keys["min"]: {keys["color"]: {query["literal"]: {query["value"]: text.format(value=low)}}},
            keys["max"]: {keys["color"]: {query["literal"]: {query["value"]: text.format(value=high)}}},
            keys["nulls"]: {keys["strategy"]: {query["literal"]: {query["value"]: text.format(value=nulls)}}},
        }
    }
    return {fill["solid"]: {fill["color"]: {query["expr"]: {query["fill_rule"]: {query["input"]: measure_field, query["fill_rule"]: rule}}}}}


def bounded_object_id(candidate: str) -> str:
    if len(candidate) <= PAGE_VISUAL_ID_MAX_LENGTH:
        return candidate
    return uuid.uuid5(uuid.NAMESPACE_URL, candidate).hex


def stable_id(prefix: str, *parts: str) -> str:
    ids = _values()["stable_id"]
    return ids["format"].format(prefix=prefix, uuid=uuid.uuid5(uuid.NAMESPACE_URL, ids["separator"].join(parts)))


def points(size: str) -> float:
    units = _values()["sizes"]
    value = str(size)
    return float(value.removesuffix(units["pixels"])) * 0.75 if value.endswith(units["pixels"]) else float(value.removesuffix(units["points"]))


def label_chars(width: int, label_pt: float, fit: dict) -> int:
    return int((width - fit["inner"]) / (label_pt * fit["pt_px"] * fit["label_char"]))


def display_units(sample: str, width: int, value_pt: float, fit: dict) -> tuple[str, int | None]:
    units = fit["units"]
    char_px = value_pt * fit["pt_px"] * fit["value_char"]
    digits = sum(ch.isdigit() for ch in sample.split(_values()["sizes"]["decimal_point"])[0])
    currency = sample.startswith(str(units["currency_marker"]))
    if currency and digits >= int(units["currency_min_digits"]):
        return str(units["currency_scale"]), int(units["precision"])
    if len(sample) * char_px <= width - fit["inner"] or any(str(w) in sample for w in units["never_scale"]):
        return names()["display_units"]["auto"], None
    return str(units["currency_scale"] if currency else units["other_scale"]), int(units["precision"])


def bookmark(name: str, label: str, page_id: str, shown: list[str], hidden: list[str]) -> dict:
    keys, codes = names()["bookmark"], names()["bookmark_values"]
    state = {n: {keys["single_visual"]: {}} for n in shown} | {n: {keys["single_visual"]: {keys["display"]: {keys["mode"]: codes["hidden"]}}} for n in hidden}
    return {
        names()["schema"]["key"]: schema_url("bookmark"),
        keys["name"]: name,
        keys["display_name"]: label,
        keys["options"]: {
            keys["target_visual_names"]: shown + hidden,
            keys["suppress_data"]: True,
            keys["suppress_display"]: False,
            keys["suppress_active_section"]: True,
            keys["apply_only_to_target_visuals"]: False,
        },
        keys["exploration_state"]: {
            keys["version"]: codes["version"],
            keys["active_section"]: page_id,
            keys["sections"]: {page_id: {keys["visual_containers"]: state}},
        },
    }


def drillthrough_binding(page_id: str, filter_name: str, column_field: dict) -> dict:
    keys, codes = names()["page_binding"], names()["page_binding_values"]
    parameter = _values()["drillthrough"]["parameter"].format(page_id=page_id)
    return {
        keys["name"]: stable_id(codes["name"], page_id),
        keys["type"]: codes["type"],
        keys["parameters"]: [{keys["name"]: parameter, keys["bound_filter"]: filter_name, keys["field_expr"]: column_field}],
    }
