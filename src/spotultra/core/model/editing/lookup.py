from .... import config, datafiles
from ....errors import SpecError

MODEL_SECTION = "model.yaml"


def operands(args, required: tuple[str, ...], optional) -> dict:
    texts = config.data(*datafiles.MESSAGES_CORE_MODEL)
    joined = texts["joins"]["list"].join
    if not isinstance(args, dict):
        raise SpecError(texts["edit"]["mapping_needed"].format(keys=joined(required)))
    missing = [k for k in required if args.get(k) in (None, "")]
    if missing:
        raise SpecError(texts["edit"]["needs"].format(keys=joined(missing)))
    unknown = sorted(set(args) - set(required) - set(optional))
    if unknown:
        raise SpecError(texts["edit"]["unknown_keys"].format(unknown=unknown, keys=joined([*required, *sorted(optional)])))
    return args


def valid_name(args: dict, key: str) -> str:
    value = args[key]
    if isinstance(value, (dict, list)) or not str(value).strip():
        raise SpecError(config.data(*datafiles.MESSAGES_CORE_MODEL)["edit"]["not_a_name"].format(key=key))
    return str(value).strip()


def find_named(names, given: str, what: str) -> str:
    if given in names:
        return given
    found = [n for n in names if str(n).casefold() == given.casefold()]
    if len(found) == 1:
        return found[0]
    texts = config.data(*datafiles.MESSAGES_CORE_MODEL)
    shown = texts["joins"]["list"].join(map(str, names)) or texts["edit"]["none"]
    raise SpecError(texts["edit"]["no_named"].format(what=what, given=given, names=shown))


def require_free(names, new: str, old: str | None, what: str) -> None:
    taken = next((n for n in names if n != old and str(n).casefold() == new.casefold()), None)
    if taken is not None:
        raise SpecError(config.data(*datafiles.MESSAGES_CORE_MODEL)["edit"]["named_exists"].format(what=what, taken=taken))


def tables_of(model: dict) -> dict:
    return model[config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]["tables"]]


def table_of(model: dict, given) -> tuple[str, dict]:
    tables, texts = tables_of(model), config.data(*datafiles.MESSAGES_CORE_MODEL)["edit"]
    name = find_named(tables, str(given), texts["what"]["table"])
    if not isinstance(tables[name], dict):
        raise SpecError(texts["not_mapping"].format(name=name))
    return name, tables[name]


def column_of(model: dict, args: dict) -> tuple[str, dict, str]:
    arguments, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], config.data(*datafiles.MESSAGES_CORE_MODEL)["edit"]
    table, spec = table_of(model, args[arguments["table"]])
    columns = spec.get(config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]["columns"])
    if not isinstance(columns, dict):
        raise SpecError(texts["no_columns"].format(table=table))
    return table, columns, find_named(columns, str(args[arguments["column"]]), texts["what"]["column"].format(table=table))


def entry_of(spec) -> dict:
    if isinstance(spec, dict):
        return dict(spec)
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]
    words = (spec or config.data(*datafiles.FORMATS_TMDL)["column_types"]["string"]).split() if isinstance(spec, str) or spec is None else [str(spec)]
    return {keys["type"]: words[0], **({keys["hidden"]: True} if keys["hidden"] in words[1:] else {})}


def measures_of(model: dict) -> list[tuple[list, int]]:
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]
    lists = [model.get(keys["measures"])] + [t.get(keys["measures"]) for t in tables_of(model).values() if isinstance(t, dict)]
    return [(found, i) for found in lists if isinstance(found, list) for i, m in enumerate(found) if isinstance(m, dict) and keys["name"] in m]


def measure_of(model: dict, given: str) -> tuple[list, int] | None:
    name = config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]["name"]
    found = measures_of(model)
    exact = [f for f in found if str(f[0][f[1]][name]) == given]
    loose = [f for f in found if str(f[0][f[1]][name]).casefold() == given.casefold()]
    return (exact or loose or [None])[0]


def names_of(model: dict) -> list[str]:
    return [*map(str, tables_of(model)), str(model.get(config.data(*datafiles.PROJECT_SPEC_KEYS)[MODEL_SECTION]["measures_table"], "_Measures"))]


def counted(parts: dict[str, int]) -> str:
    texts = config.data(*datafiles.MESSAGES_CORE_MODEL)
    shown = [texts["edit"]["count"].format(label=k, count=n) for k, n in parts.items() if n]
    return texts["edit"]["counted"].format(counts=texts["joins"]["list"].join(shown)) if shown else ""
