from pathlib import Path

from ... import config
from ...errors import ProjectError, SpecError
from . import files, names, render, resolve


def shape(file, data: dict, required: dict, prefix: str = "") -> list[str]:
    problems = []
    for key, kind in required.items():
        path = f"{prefix}{key}"
        if key not in data:
            problems.append(names.problem(file, path, names.messages()["missing"].format(type=kind)))
        elif not isinstance(data[key], names.python_type(kind)):
            problems.append(names.problem(file, path, names.messages()["wrong_type"].format(type=kind)))
    return problems


def source(root: Path, name: str) -> tuple[dict, list[str]]:
    rules, keys, texts = names.rules(), names.keys(), names.messages()
    try:
        merged, paths = resolve.chain(root, name)
    except ProjectError as e:
        return {}, [str(e)]
    file = paths[0]
    problems = [names.problem(path, key, texts["manifest_only"]) for path in paths for key in rules["file"]["manifest_only"] if key in files.read(path)]
    problems += shape(file, merged, rules["file"]["required"])
    style = merged.get(keys["style"])
    if isinstance(style, str) and style not in rules["styles"]:
        problems.append(names.problem(file, keys["style"], texts["unknown_style"].format(style=style, styles=names.listed(rules["styles"]))))
    elif isinstance(style, str):
        spec = rules["styles"][style]
        problems += shape(file, merged, spec["required"])
        metadata = merged.get(keys["metadata"])
        for kind, question in (metadata if isinstance(metadata, dict) else {}).items():
            prefix = rules["path_separator"].join((keys["metadata"], kind, ""))
            problems += shape(file, question if isinstance(question, dict) else {}, spec["metadata_entry"], prefix)
    rendered, failed = render.questions(merged)
    problems += [names.problem(file, path, texts["render"].format(error=error)) for path, error in failed.items()]
    result_keys = names.result_keys()
    return {result_keys["file"]: str(file), result_keys["chain"]: [p.stem for p in paths], result_keys["questions"]: rendered}, problems


def entries(root: Path, folder: Path) -> list[str]:
    path = files.manifest_path(folder)
    return [problem for kind, entry in files.connectors(folder).items() for problem in entry_problems(root, path, kind, entry)]


def entry_problems(root: Path, path: Path, kind: str, entry) -> list[str]:
    rules, manifest = names.rules(), names.manifest_keys()
    prefix = rules["path_separator"].join((manifest["connectors"], kind, ""))
    if not isinstance(entry, dict):
        return [names.problem(path, prefix.rstrip(rules["path_separator"]), names.messages()["not_mapping"])]
    problems = shape(path, entry, rules["entry"]["required"], prefix)
    name = entry.get(manifest["source"])
    if isinstance(name, str) and resolve.locate(root, name) is None:
        text = names.messages()["no_file"].format(name=name, folders=names.listed(str(p) for p in files.folders(root).values()))
        problems.append(names.problem(path, f"{prefix}{manifest['source']}", text))
    return problems


def check(root: Path, name: str | None = None) -> list[dict]:
    folder = files.user_folder(root)
    held = files.sources(folder)
    if name and name not in held:
        raise ProjectError(names.messages()["not_in_user"].format(folder=folder, name=name, names=names.listed(held)))
    problems = entries(root, folder)
    results = []
    for each in [name] if name else held:
        result, found = source(root, each)
        results.append(result)
        problems += found
    if problems:
        raise SpecError(config.listed(problems))
    return [{**r, names.result_keys()["ok"]: True} for r in results]
