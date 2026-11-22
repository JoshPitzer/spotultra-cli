import itertools
import re

from .. import library, mcode
from ..model.semantic import Column, Model, Table

TABLES = "_Tables"
SCHEMA = "_Schema"
ROWS = "_Rows"
VALUES = "_Values"
FRESHNESS = "_Freshness"
TIMES = "_Times"
PAIRS = "_Pairs"
PROFILE_TABLES = (TABLES, SCHEMA, ROWS, VALUES, FRESHNESS, TIMES, PAIRS)
IS_DATETIME = (
    "(T as table, c as text) as logical => let s = Table.Schema(T){[Name = c]}[TypeName], "
    "v = List.First(List.RemoveNulls(List.FirstN(Table.Column(T, c), 200)), null) in "
    's = "DateTime.Type" or s = "DateTimeZone.Type" or ((s = "Text.Type" or s = "Any.Type") and v <> null and '
    "(v is datetime or v is datetimezone or (v is text and Text.Length(v) >= 10 and not (try DateTime.FromText(v))[HasError])))"
)
TO_DATETIME = (
    "(v as any) as nullable datetime => if v = null then null else if v is text then (try DateTime.FromText(v) otherwise null) "
    "else (try DateTime.From(v) otherwise null)"
)
VALUE_KIND = (
    '(v as any) as text => if v is logical then "logical" else if v is number then "number" else if v is datetimezone then "datetimezone" '
    'else if v is datetime then "datetime" else if v is date then "date" else if v is time then "time" else if v is duration then "duration" '
    'else if v is text then "text" else if v is binary then "binary" else if v is list then "list" else if v is record then "record" '
    'else if v is table then "table" else if v is function then "function" else "other"'
)


def table_function(table_m: str) -> str:
    body = mcode.PLACEHOLDER.sub(lambda m: f'" & Text.From(Record.Field(row, {mcode.text(m.group(1))})) & "', table_m.strip())
    return f"(row as record) as table =>\n    {body}"


def generated(source: dict) -> dict[str, str]:
    keys = library.spec_keys()["discovery"]
    expressions = source.get("expressions") or {}
    texts = [*expressions.values(), *(v for v in source.values() if isinstance(v, str))]
    taken = {n.casefold() for n in expressions} | {n.casefold() for text in texts for n in re.findall(keys["identifier"], text)}
    named = {}
    for name in keys["generated"].values():
        candidates = (name if n == 0 else keys["generated_name"].format(name=name, n=n) for n in itertools.count())
        named[name] = next(c for c in candidates if c.casefold() not in taken)
        taken.add(named[name].casefold())
    return named


def model(name: str, source: dict, sample_rows: int | None) -> Model:
    base = library.spec_keys()["discovery"]["generated"]
    named = generated(source)
    own = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(named, key=len, reverse=True)) + r")\b")

    def mine(text: str) -> str:
        return own.sub(lambda m: named[m.group(0)], text)

    expressions = {
        **source["expressions"],
        named[base["list"]]: source["list_m"].strip(),
        named[base["table"]]: table_function(source["table_m"]),
        named[base["sampled"]]: mine(
            f"(row as record) as table => {'Table.FirstN(SourceTable(row), ' + str(int(sample_rows)) + ')' if sample_rows else 'SourceTable(row)'}"
        ),
        named[base["value_kind"]]: VALUE_KIND,
        named[base["is_datetime"]]: IS_DATETIME,
        named[base["to_datetime"]]: TO_DATETIME,
    }
    each_table = "List.Transform(Table.ToRecords(SourceTables), (r) => {})"
    schema = (
        "Table.Combine("
        + each_table.format('Table.AddColumn(Table.SelectColumns(Table.Schema(SourceTable(r)), {"Name", "Position", "TypeName"}), "Table", each r[Name])')
        + ")"
    )
    rows = (
        "Table.FromRecords("
        + each_table.format("[Table = r[Name], Rows = Table.RowCount(SampledTable(r))]")
        + ", type table [Table = text, Rows = Int64.Type])"
    )
    values = (
        "Table.Combine("
        + each_table.format(
            "let\n"
            '        T = Table.AddIndexColumn(SampledTable(r), "__row", 1, 1, Int64.Type),\n'
            '        Pairs = Table.TransformColumns(T, List.Transform(List.RemoveItems(Table.ColumnNames(T), {"__row"}),\n'
            "            (n) => {n, each if _ = null then null else {ValueKind(_),\n"
            '                if List.Contains({"list", "record", "table", "binary", "function", "other"}, ValueKind(_)) then "[" & ValueKind(_) & "]"\n'
            '                else Text.From(_, "en-US")}})),\n'
            '        Long = Table.UnpivotOtherColumns(Pairs, {"__row"}, "Column", "Pair"),\n'
            '        Typed = Table.AddColumn(Table.AddColumn(Long, "Value", each [Pair]{1}, type text), "Kind", each [Pair]{0}, type text)\n'
            '    in\n        Table.AddColumn(Table.RemoveColumns(Typed, {"Pair"}), "Table", each r[Name], type text)'
        )
        + ")"
    )
    times = (
        "Table.Combine("
        + each_table.format(
            "let\n"
            "        T = SampledTable(r),\n"
            "        Cols = List.Select(Table.ColumnNames(T), each IsDateTime(T, _)),\n"
            "        Per = List.Transform(Cols, (c) => let\n"
            '            H = Table.SelectRows(Table.AddColumn(Table.SelectColumns(T, {c}), "Hour", each let d = ToDateTime(Record.Field(_, c)) in '
            "if d = null then null else Time.Hour(DateTime.Time(d)), Int64.Type), each [Hour] <> null),\n"
            '            G = Table.Group(H, {"Hour"}, {{"Rows", Table.RowCount, Int64.Type}})\n'
            '        in Table.AddColumn(Table.AddColumn(G, "Column", each c, type text), "Table", each r[Name], type text)),\n'
            "        Empty = #table(type table [Table = text, Column = text, Hour = Int64.Type, Rows = Int64.Type], {})\n"
            '    in Table.SelectColumns(Table.Combine({Empty} & Per), {"Table", "Column", "Hour", "Rows"})'
        )
        + ")"
    )
    pairs = (
        "Table.Combine("
        + each_table.format(
            "let\n"
            "        T = SampledTable(r),\n"
            "        Cols = List.Sort(List.Select(Table.ColumnNames(T), each IsDateTime(T, _))),\n"
            "        Rows = List.Combine(List.Transform(Cols, (a) => List.Transform(List.Select(Cols, each _ > a), (b) => let\n"
            "            Both = Table.SelectRows(T, each ToDateTime(Record.Field(_, a)) <> null and ToDateTime(Record.Field(_, b)) <> null)\n"
            "        in [Table = r[Name], Column = a, Other = b, "
            "Equal = Table.RowCount(Table.SelectRows(Both, each (try ToDateTime(Record.Field(_, a)) = ToDateTime(Record.Field(_, b)) otherwise false))), "
            "Rows = Table.RowCount(Both)])))\n"
            "    in Table.FromRecords(Rows, type table [Table = text, Column = text, Other = text, Equal = Int64.Type, Rows = Int64.Type])"
        )
        + ")"
    )
    schema, rows, values, times, pairs = (mine(text) for text in (schema, rows, values, times, pairs))
    tables = [
        Table(TABLES, named[base["list"]], [Column(c) for c in source.get("list_columns") or ["Name"]]),
        Table(SCHEMA, schema, [Column("Table"), Column("Name"), Column("Position", "int64"), Column("TypeName")]),
        Table(ROWS, rows, [Column("Table"), Column("Rows", "int64")]),
        Table(VALUES, values, [Column("Table"), Column("__row", "int64"), Column("Column"), Column("Value"), Column("Kind")]),
        Table(TIMES, times, [Column("Table"), Column("Column"), Column("Hour", "int64"), Column("Rows", "int64")]),
        Table(PAIRS, pairs, [Column("Table"), Column("Column"), Column("Other"), Column("Equal", "int64"), Column("Rows", "int64")]),
    ]
    if source.get("freshness_m"):
        tables.append(Table(FRESHNESS, source["freshness_m"], [Column("Name"), Column("LastModifiedUtc", "dateTime")]))
    return Model(name, tables, expressions)
