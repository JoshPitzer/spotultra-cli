from ....exchange import layout


def result_ids(result, prefix: str = "", depth: int = 0) -> dict:
    names = layout.names()
    keys = names["run_log"]
    found = {}
    if isinstance(result, dict) and depth < names["limits"]["run_log_id_depth"]:
        for k, v in result.items():
            if isinstance(v, str) and (k == names["result"]["id"] or k.endswith(keys["id_suffix"])):
                found[keys["id_path"].format(prefix=prefix, key=k)] = v
            elif isinstance(v, dict):
                found.update(result_ids(v, keys["id_prefix"].format(prefix=prefix, key=k), depth + 1))
    return found
