import json

from ....exchange import layout


def _field_path(parent, key, keys):
    if not key or any(char in key for char in ".[]"):
        return keys["id_subscript"].format(parent=parent, index=json.dumps(key, ensure_ascii=False))
    return keys["id_path"].format(parent=parent, key=key) if parent else key


def result_ids(result) -> dict[str, str]:
    names = layout.names()
    keys = names["run_log"]
    found = {}
    pending = [("", result)]
    while pending:
        parent, node = pending.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, (dict, list)):
                    pending.append((_field_path(parent, str(key), keys), value))
                elif isinstance(value, str) and isinstance(key, str) and (key == names["result"]["id"] or key.endswith(keys["id_suffix"])):
                    found[_field_path(parent, key, keys)] = value
        elif isinstance(node, list):
            for index, value in enumerate(node):
                if isinstance(value, (dict, list)):
                    pending.append((keys["id_subscript"].format(parent=parent, index=index), value))
    return found
