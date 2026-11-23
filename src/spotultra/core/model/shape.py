from ... import config
from . import declare
from .semantic import Column, Measure, Model, Relationship, Table

FORMAT_PATH = ("formats", "tmdl.yaml")
SHAPE_PATH = ("model", "shape.yaml")
LAYOUT_PATH = ("exchange", "layout.yaml")
TYPES = {reply: config.data(*FORMAT_PATH)["data_types"][kind] for reply, kind in config.data(*SHAPE_PATH)["data_types"].items()}
GENERATED_TABLES = tuple(config.data(*SHAPE_PATH)["generated_tables"])


def from_rows(name: str, tables: list[dict], columns: list[dict], measures: list[dict], relationships: list[dict]) -> Model:
    shape, words = config.data(*SHAPE_PATH), config.data(*FORMAT_PATH)
    f = config.data(*LAYOUT_PATH)["members"]["shape"]
    unknown, summarize = words["data_types"][shape["unknown_data_type"]], words["column_defaults"]["summarize"]
    kept = [t for t in tables if not str(t.get(f["name"], "")).startswith(GENERATED_TABLES)]
    by_table = {t[f["name"]]: Table(t[f["name"]], "", hidden=_flag(t.get(f["hidden"])), desc=_text(t.get(f["description"]))) for t in kept}
    for c in columns:
        table = by_table.get(c.get(f["table"]))
        if table is None or str(c.get(f["type"], "")).lower() in shape["generated_column_types"]:
            continue
        table.columns.append(
            Column(
                c[f["name"]],
                TYPES.get(str(c.get(f["data_type"], "")).lower(), unknown),
                format=_text(c.get(f["format"])),
                hidden=_flag(c.get(f["hidden"])),
                folder=_text(c.get(f["folder"])),
                category=_text(c.get(f["category"])) if str(c.get(f["category"], "")).lower() not in ("", shape["plain_category"]) else None,
                summarize=str(c.get(f["summarize"]) or summarize).lower(),
                sort_by=_text(c.get(f["sort_by"])),
                desc=_text(c.get(f["description"])),
            )
        )
    for m in measures:
        table = by_table.get(m.get(f["table"]))
        if table is None:
            continue
        table.measures.append(
            Measure(
                m[f["name"]],
                str(m.get(f["expression"]) or ""),
                format=_text(m.get(f["format"])),
                folder=_text(m.get(f["folder"])),
                hidden=_flag(m.get(f["hidden"])),
                desc=_text(m.get(f["description"])),
                zero_for=declare.zero_display_base(str(m.get(f["expression"]) or "")),
            )
        )
    links = [
        Relationship(
            r[f["from_table"]],
            r[f["from_column"]],
            r[f["to_table"]],
            r[f["to_column"]],
            active=_flag(r.get(f["active"]), True),
            both_directions=str(r.get(f["cross_filtering"], "")).lower() == shape["both_directions"],
        )
        for r in relationships
        if r.get(f["from_table"]) in by_table and r.get(f["to_table"]) in by_table
    ]
    return Model(name, list(by_table.values()), {}, links)


def _flag(value, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).lower() in config.data(*SHAPE_PATH)["flags"]


def _text(value) -> str | None:
    text = "" if value is None else str(value)
    return text if text.strip() else None
