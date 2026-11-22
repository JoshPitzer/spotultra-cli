import yaml

from ... import specyaml
from ..parsing import terms

TEXT_KEYS = {"name", "desc", "folder", "format", "expr", "m", "source", "from", "else", "else_sort", "sort_by", "culture", "category", "summarize", "type"}
TEXT_MAPS = {"labels", "source", "expressions"}
TEXT_KEYS = TEXT_KEYS | terms.table_texts()


def plain(value, text: bool = False):
    if isinstance(value, list):
        return [plain(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        if isinstance(v, (dict, list)):
            out[str(k)] = plain(v, k in TEXT_MAPS)
        elif v is not None and not isinstance(v, str) and (text or k in TEXT_KEYS):
            out[str(k)] = specyaml.raw(value, k)
        else:
            out[str(k)] = v
    return out


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


class _Flow(dict):
    pass


def _flow(dumper, value):
    return dumper.represent_mapping("tag:yaml.org,2002:map", value.items(), flow_style=True)


def _text(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


def _lines(value) -> bool:
    if isinstance(value, dict):
        return any(_lines(v) for v in value.values())
    if isinstance(value, list):
        return any(_lines(v) for v in value)
    return isinstance(value, str) and "\n" in value


def _shaped(value):
    return _Flow(value) if isinstance(value, dict) and not _lines(value) else value


def _shaped_table(table):
    if not isinstance(table, dict):
        return table
    out = dict(table)
    if isinstance(out.get("columns"), dict):
        out["columns"] = {c: _shaped(s) for c, s in out["columns"].items()}
    if isinstance(out.get("measures"), list):
        out["measures"] = [_shaped(m) for m in out["measures"]]
    return out


def text(model: dict, head: list[str]) -> str:
    shaped = {**model, "tables": {n: _shaped_table(t) for n, t in model["tables"].items()}}
    if isinstance(model.get("measures"), list):
        shaped["measures"] = [_shaped(m) for m in model["measures"]]
    body = yaml.dump(shaped, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=float("inf"), default_flow_style=False)
    return "\n".join([*head, body])


_Dumper.add_representer(_Flow, _flow)
_Dumper.add_representer(str, _text)
