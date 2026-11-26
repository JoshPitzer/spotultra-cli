import re

from .... import config, datafiles
from ... import specyaml

MODEL_SECTION = "model.yaml"
SOURCE_SECTION = "source"


def keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]


def texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_MODEL)


def storage() -> dict:
    return config.data(*datafiles.FORMATS_TMDL)


def member(table: str, column: str) -> str:
    return config.data(*datafiles.LANGUAGES_DAX)["references"]["member"].format(table=table, column=column)


def source_name() -> str:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)[SOURCE_SECTION]["expression"]


def resolved_keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)[SOURCE_SECTION]["resolved"]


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


def reads_source(spec, name: str | None = None) -> bool:
    form, found = form_of(spec), keys()
    if form is None or found["expression"] not in found["forms"][form]["keys"]:
        return False
    return (specyaml.raw(spec, found["expression"]) or source_name()) == (name or source_name())


def named(items) -> str:
    joins = texts()["joins"]
    return joins["list"].join(joins["key"].format(key=item) for item in items)


def mode_lists() -> dict[str, str]:
    modes = storage()["modes"]
    return {key: either(modes[m] for m in value) for key, value in keys().items() if isinstance(value, list) and value and all(m in modes for m in value)}


def either(items) -> str:
    joins = texts()["joins"]
    return joins["either"].join(joins["key"].format(key=item) for item in items)


def listed(items) -> str:
    return texts()["joins"]["list"].join(str(item) for item in items)


TYPES = {name: storage()["data_types"][kind] for name, kind in storage()["column_types"].items()}
RELATIONSHIP = re.compile(keys()["relationship"])
COLUMN_KEYS = set(keys()["column_keys"])
COLUMN_FIELDS = set(keys()["column_fields"])
MODEL_FUNCTIONS = set(config.data(*datafiles.LANGUAGES_DAX)["row_level"]["model_functions"])
KINDS = dict(storage()["column_types"])
MEASURE_KEYS = set(keys()["measure_keys"])
TABLE_KEYS = table_keys()
MODEL_KEYS = set(keys()["model_keys"])
