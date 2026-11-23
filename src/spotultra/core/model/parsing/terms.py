import re

from .... import config
from ... import mcode, specyaml

SPEC_KEYS = ("project", "spec-keys.yaml")
MODEL_SECTION = "model.yaml"
SOURCE_SECTION = "source"
MESSAGES_PATH = ("messages", "core", "model.yaml")
FORMAT_PATH = ("formats", "tmdl.yaml")


def keys() -> dict:
    return config.data(*SPEC_KEYS)[MODEL_SECTION]


def texts() -> dict:
    return config.data(*MESSAGES_PATH)


def storage() -> dict:
    return config.data(*FORMAT_PATH)


def source_name() -> str:
    return config.data(*SPEC_KEYS)[SOURCE_SECTION]["expression"]


def table_keys() -> set[str]:
    found = keys()
    return {*found["table_keys"], *found["forms"], *(key for shape in found["forms"].values() for key in shape["keys"])}


def table_texts() -> set[str]:
    return set(keys()["texts"])


def given_forms(spec) -> list[str]:
    return [form for form in keys()["forms"] if form in spec] if isinstance(spec, dict) else []


def form_of(spec) -> str | None:
    given = given_forms(spec)
    return given[0] if len(given) == 1 else None


def reads(spec) -> bool:
    form = form_of(spec)
    return form is not None and keys()["from"] in keys()["forms"][form]["columns"]


def bracketed(spec) -> bool:
    form = form_of(spec)
    return form is not None and bool(keys()["forms"][form].get("bracketed"))


def own_source(spec, name: str) -> str:
    if not bracketed(spec):
        return name
    shape = storage()["calculated_column"]
    return shape["source"].format(name=name.replace(shape["close"], shape["close_escaped"]))


def reads_m_source(m) -> bool:
    return source_name() in mcode.references(str(m or ""))


def reads_source(spec) -> bool:
    form, found = form_of(spec), keys()
    if form is None or found["expression"] not in found["forms"][form]["keys"]:
        return False
    return (specyaml.raw(spec, found["expression"]) or source_name()) == source_name()


def named(items) -> str:
    joins = texts()["joins"]
    return joins["list"].join(joins["key"].format(key=item) for item in items)


def either(items) -> str:
    joins = texts()["joins"]
    return joins["either"].join(joins["key"].format(key=item) for item in items)


def listed(items) -> str:
    return texts()["joins"]["list"].join(str(item) for item in items)


TYPES = {
    "string": "string",
    "text": "string",
    "int64": "int64",
    "int": "int64",
    "integer": "int64",
    "double": "double",
    "number": "double",
    "decimal": "decimal",
    "currency": "decimal",
    "datetime": "dateTime",
    "date": "dateTime",
    "boolean": "boolean",
    "bool": "boolean",
}
RELATIONSHIP = re.compile(r"^\s*(.+?)\[(.+?)\]\s*(->|<->)\s*(.+?)\[(.+?)\]\s*(inactive)?\s*$")
COLUMN_KEYS = {
    "type",
    "expr",
    "format",
    "hidden",
    "folder",
    "category",
    "summarize",
    "sort_by",
    "desc",
    "from",
    "m",
    "culture",
    "strict",
    "labels",
    "else",
    "else_sort",
}
COLUMN_FIELDS = {"type", "expr", "format", "hidden", "folder", "category", "summarize", "sort_by", "desc"}
MODEL_FUNCTIONS = {
    "related",
    "relatedtable",
    "lookupvalue",
    "calculate",
    "calculatetable",
    "earlier",
    "earliest",
    "all",
    "allexcept",
    "allselected",
    "filter",
    "values",
    "distinct",
    "countrows",
    "sumx",
    "countx",
    "maxx",
    "minx",
    "averagex",
    "productx",
    "concatenatex",
    "rankx",
    "topn",
    "summarize",
    "summarizecolumns",
    "addcolumns",
    "selectcolumns",
    "treatas",
    "userelationship",
    "crossfilter",
    "path",
    "pathitem",
    "pathlength",
    "pathcontains",
    "sum",
    "count",
    "counta",
    "min",
    "max",
    "average",
    "distinctcount",
    "generate",
    "crossjoin",
    "union",
    "except",
    "intersect",
    "naturalinnerjoin",
    "naturalleftouterjoin",
    "selectedvalue",
    "hasonevalue",
    "isfiltered",
    "iscrossfiltered",
    "isinscope",
    "now",
    "today",
    "utcnow",
    "utctoday",
    "rand",
    "userprincipalname",
    "username",
}
KINDS = {"string": "string", "text": "string", "int64": "int64", "int": "int64", "integer": "int64", "double": "double", "number": "double"}
KINDS |= {"decimal": "decimal", "currency": "decimal", "datetime": "datetime", "date": "date", "boolean": "boolean", "bool": "boolean"}
MEASURE_KEYS = {"name", "expr", "format", "folder", "hidden", "desc"}
TABLE_KEYS = table_keys()
MODEL_KEYS = {"name", "culture", "expressions", "tables", "measures", "relationships", "measures_table", "compare"}
