import json

from . import names


def ipynb(cells: dict[str, str], data: dict) -> str:
    nb = names.notebook()
    keys, document = nb["cell"], nb["document"]
    data = {**data, "settings": {**data["settings"], "source_done_stage": names.route()["result"]["done"]}}
    literal = json.dumps(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    body = [_cell(nb, keys["markdown"], nb["markdown"])]
    for entry in nb["cells"]:
        text = nb["data_cell"].format(variable=nb["data_variable"], literal=literal) if entry.get("data") else cells[entry["file"]]
        body.append(_cell(nb, keys["code"], text, entry.get("tag")))
    shell = {document["nbformat"]: nb["nbformat"], document["nbformat_minor"]: nb["nbformat_minor"], document["metadata"]: nb["metadata"]}
    return json.dumps({**shell, document["cells"]: body}, ensure_ascii=False) + "\n"


def _cell(nb: dict, kind: str, text: str, tag: str | None = None) -> dict:
    keys = nb["cell"]
    found = {keys["type"]: kind, keys["metadata"]: {}, keys["source"]: text.splitlines(keepends=True)}
    if kind == keys["code"]:
        found.update({keys["execution_count"]: None, keys["outputs"]: [], keys["metadata"]: json.loads(json.dumps(nb["code_cell_metadata"]))})
    if tag:
        found[keys["metadata"]][keys["tags"]] = [tag]
    return found
