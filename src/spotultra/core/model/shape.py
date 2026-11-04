from . import declare
from .semantic import Column, Measure, Model, Relationship, Table

TYPES = {
    "text": "string",
    "string": "string",
    "integer": "int64",
    "int64": "int64",
    "double": "double",
    "number": "double",
    "decimal": "decimal",
    "currency": "decimal",
    "datetime": "dateTime",
    "date": "dateTime",
    "boolean": "boolean",
}
GENERATED_TABLES = ("LocalDateTable_", "DateTableTemplate_")
_GENERATED_COLUMN_TYPES = {"rownumber"}


def from_rows(name: str, tables: list[dict], columns: list[dict], measures: list[dict], relationships: list[dict]) -> Model:
    kept = [t for t in tables if not str(t.get("Name", "")).startswith(GENERATED_TABLES)]
    by_table = {t["Name"]: Table(t["Name"], "", hidden=_flag(t.get("IsHidden")), desc=_text(t.get("Description"))) for t in kept}
    for c in columns:
        table = by_table.get(c.get("Table"))
        if table is None or str(c.get("Type", "")).lower() in _GENERATED_COLUMN_TYPES:
            continue
        table.columns.append(
            Column(
                c["Name"],
                TYPES.get(str(c.get("DataType", "")).lower(), "string"),
                format=_text(c.get("FormatString")),
                hidden=_flag(c.get("IsHidden")),
                folder=_text(c.get("DisplayFolder")),
                category=_text(c.get("DataCategory")) if str(c.get("DataCategory", "")).lower() not in ("", "regular") else None,
                summarize=str(c.get("SummarizeBy") or "none").lower(),
                sort_by=_text(c.get("SortByColumn")),
                desc=_text(c.get("Description")),
            )
        )
    for m in measures:
        table = by_table.get(m.get("Table"))
        if table is None:
            continue
        table.measures.append(
            Measure(
                m["Name"],
                str(m.get("Expression") or ""),
                format=_text(m.get("FormatString")),
                folder=_text(m.get("DisplayFolder")),
                hidden=_flag(m.get("IsHidden")),
                desc=_text(m.get("Description")),
                zero_for=declare.zero_display_base(str(m.get("Expression") or "")),
            )
        )
    links = [
        Relationship(
            r["FromTable"],
            r["FromColumn"],
            r["ToTable"],
            r["ToColumn"],
            active=_flag(r.get("IsActive"), True),
            both_directions=str(r.get("CrossFilteringBehavior", "")).lower() == "bothdirections",
        )
        for r in relationships
        if r.get("FromTable") in by_table and r.get("ToTable") in by_table
    ]
    return Model(name, list(by_table.values()), {}, links)


def _flag(value, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).lower() in ("true", "1")


def _text(value) -> str | None:
    text = "" if value is None else str(value)
    return text if text.strip() else None
