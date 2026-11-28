import re
from pathlib import Path

from spotultra_source_adapters.runtime import binding, read_request, registration

from ... import config, datafiles
from ...errors import ProjectError, SpecError
from . import entries as held_entries
from . import files, names, paths, protocol, render, resolve


def shape(file, data: dict, structure: dict, required: bool = True, prefix: tuple = ()) -> list[str]:
    texts, problems = names.messages(), []
    for path, kind in structure.items():
        for where, present, value in paths.expand(data, path):
            place = paths.join((*prefix, where))
            if not present and required:
                problems.append(names.problem(file, place, texts["missing"].format(type=kind)))
            elif present and not isinstance(value, names.python_type(kind)):
                problems.append(names.problem(file, place, texts["wrong_type"].format(type=kind)))
    return problems


def measure_problems(file: Path, source: dict, spec: dict) -> list[str]:
    group, target = spec["measure_names"], spec["measure_definitions"]
    definitions = source.get(target)
    problems = []
    if isinstance(definitions, dict):
        supported = set(definitions) | set(spec.get("measure_special", []))
        for path, _, measures in paths.expand(source, paths.join((group, names.rules()["wildcard"]))):
            if isinstance(measures, list):
                for measure in measures:
                    if not isinstance(measure, str) or measure not in supported:
                        problems.append(names.problem(file, path, names.messages()["undefined_reference"].format(value=measure, target=target)))
    for pattern, target in spec.get("references", {}).items():
        definitions = source.get(target)
        for path, present, value in paths.expand(source, pattern):
            if present and (not isinstance(value, str) or not isinstance(definitions, dict) or value not in definitions):
                problems.append(names.problem(file, path, names.messages()["undefined_reference"].format(value=value, target=target)))
    return problems


def bounded_read_problems(file: Path, source: dict, spec: dict) -> list[str]:
    problems = []
    patterns = config.data(*datafiles.PROFILING_KIT_SETTINGS)["row_unit_reads"]
    for path, feature in spec.get("bounded_reads", {}).items():
        if not paths.lookup(source, feature):
            continue
        for field in dict.fromkeys((feature, path)):
            template = paths.lookup(source, field)
            if isinstance(template, str) and not re.fullmatch(patterns[field], template.strip()):
                problems.append(names.problem(file, field, names.messages()["unknown_read_unit"]))
        whole, bounded = paths.lookup(source, "reads.whole"), paths.lookup(source, path)
        if isinstance(whole, str) and isinstance(bounded, str) and whole.split() == bounded.split():
            problems.append(names.problem(file, path, names.messages()["unbounded_read"]))
    for path in spec.get("read_consumers", []):
        template = paths.lookup(source, path)
        if isinstance(template, str) and template.strip() and not render.uses_read(template):
            problems.append(names.problem(file, path, names.messages()["unused_read"]))
    return problems


def template_problems(file: Path, source: dict, spec: dict) -> list[str]:
    problems, texts = [], names.messages()
    for feature, required in spec.get("dependencies", {}).items():
        if paths.lookup(source, feature):
            for path in required:
                template = paths.lookup(source, path)
                if not isinstance(template, str) or not template.strip():
                    problems.append(names.problem(file, path, texts["dependency"].format(feature=feature)))
    for path, inputs in spec.get("read_templates", {}).items():
        template = paths.lookup(source, path)
        if isinstance(template, str):
            try:
                template.format_map(inputs)
            except render.RENDER_ERRORS as error:
                problems.append(names.problem(file, path, texts["render"].format(error=error)))
    problems.extend(bounded_read_problems(file, source, spec))
    return problems


def source(root: Path, name: str, run_settings: dict) -> tuple[dict, list[str]]:
    rules, keys, texts = names.rules(), names.keys(), names.messages()
    try:
        merged, owns = resolve.chain(root, name)
    except ProjectError as e:
        return {}, [str(e)]
    file = owns[0][0]
    problems = [names.problem(path, key, texts["manifest_only"]) for path, own in owns for key in rules["file"]["manifest_only"] if key in own]
    problems += shape(file, merged, rules["file"]["required"])
    style, rendered = merged.get(keys["style"]), {}
    if isinstance(style, str) and style not in rules["styles"]:
        problems.append(names.problem(file, keys["style"], texts["unknown_style"].format(style=style, styles=names.listed(rules["styles"]))))
    elif isinstance(style, str):
        spec = rules["styles"][style]
        problems += shape(file, merged, spec["required"]) + shape(file, merged, spec["optional"], required=False)
        if "measure_names" in spec:
            problems += measure_problems(file, merged, spec)
        else:
            try:
                settings = config.data(*datafiles.PROFILING_KIT_SETTINGS)
                batch_limit = run_settings["batch_max_bytes"]
                request_limit = run_settings.get("request_bytes", batch_limit)
                if type(request_limit) is not int or request_limit < 1 or type(batch_limit) is not int or batch_limit < 1:
                    raise ValueError("request_bytes and batch_max_bytes must be positive integers")
                request_limit = min(request_limit, batch_limit)
                if style == settings["adapter_style"]:
                    adapter, digest = protocol.release(merged)
                    if merged["sink"] != binding(adapter.TRANSPORT)[0].SINK:
                        raise ValueError("sink for the installed adapter transport")
                    first = read_request(adapter, merged["options"], "inventory", None, None, request_limit)
                    rendered = {"adapter": merged["adapter"], "sha256": digest, "methods": adapter.METHODS, "inventory": first, "access": merged["access"]}
                else:
                    protocol.validate(merged, request_limit)
            except ValueError as error:
                problems.append(names.problem(file, str(error), texts["invalid_protocol"]))
        problems += template_problems(file, merged, spec)
        for pattern in spec.get("nonblank", []):
            for path, _, value in paths.expand(merged, pattern):
                if isinstance(value, str) and not value.strip():
                    problems.append(names.problem(file, path, texts["blank"]))
        for path, allowed in spec.get("values", {}).items():
            value = paths.lookup(merged, path)
            if value is not None and value not in allowed:
                problems.append(names.problem(file, path, texts["allowed"].format(values=names.listed(allowed))))
        preview, failed = render.questions(merged, spec, run_settings)
        rendered = rendered or preview
        if not problems and style == config.data(*datafiles.PROFILING_KIT_SETTINGS)["protocol_style"]:
            rendered = {"inventory": merged["metadata"]["request"], "access": merged["access"], "projection": merged["projection"]}
            if "count" in merged:
                rendered["count"] = merged["count"]["request"]
        problems += [names.problem(file, path, gap) for path, gaps in failed.items() for gap in gaps]
    result_keys = names.result_keys()
    return {result_keys["file"]: str(file), result_keys["chain"]: [path.stem for path, _ in owns], result_keys["questions"]: rendered}, problems


def entries(root: Path, folder: Path) -> list[str]:
    path = files.manifest_path(folder)
    problems = shape(path, files.read(path), names.rules()["manifest"]["optional"], required=False)
    defined = held_entries.structures(path).items()
    problems += [problem for name, kinds in defined if isinstance(kinds, dict) for problem in defined_problems(root, path, kinds, name)]
    return problems + [problem for kind, entry in files.connectors(folder).items() for problem in entry_problems(root, path, kind, entry)]


def entry_problems(root: Path, path: Path, connection_type: str, entry) -> list[str]:
    rules, manifest = names.rules(), names.manifest_keys()
    prefix = (manifest["connectors"], connection_type)
    if not isinstance(entry, dict):
        return [names.problem(path, paths.join(prefix), names.messages()["not_mapping"])]
    problems = shape(path, entry, rules["entry"]["required"], prefix=prefix) + shape(path, entry, rules["entry"]["optional"], required=False, prefix=prefix)
    routes = rules["entry"]["routes"]
    held = [route for route, keys in routes.items() if any(key in entry for key in keys)]
    if len(held) != 1:
        problems.append(names.problem(path, paths.join(prefix), names.messages()["one_route"].format(routes=names.listed(routes))))
        return problems
    problems += shape(path, entry, routes[held[0]], prefix=prefix)
    forms = entry.get(manifest["files"])
    for index, form in enumerate(forms if isinstance(forms, list) else []):
        problems += form_problems(path, form, (*prefix, manifest["files"], str(index)))
    structure = entry.get(manifest["structure"])
    if isinstance(structure, str):
        problems += structure_problems(root, path, (*prefix, manifest["structure"]), structure)
    name = entry.get(manifest["source"])
    if isinstance(name, str) and resolve.locate(root, name) is None:
        text = names.messages()["no_file"].format(name=name, folders=names.listed(str(p) for p in files.folders(root).values()))
        problems.append(names.problem(path, paths.join((*prefix, manifest["source"])), text))
    elif isinstance(name, str):
        try:
            source, _ = resolve.chain(root, name)
        except ProjectError as error:
            return [*problems, str(error)]
        protocol_settings = config.data(*datafiles.PROFILING_KIT_SETTINGS)
        if source.get("style") in (protocol_settings["protocol_style"], protocol_settings["adapter_style"]):
            slot = protocol_settings["protocol_slot"]
            if source["style"] == protocol_settings["adapter_style"]:
                try:
                    adapter, _ = protocol.release(source)
                    registration(adapter, connection_type, entry, source["sink"])
                    slot = entry["slot"]
                except ValueError as error:
                    return [*problems, names.problem(path, paths.join(prefix), str(error))]
            if entry.get(manifest["slot"]) != slot:
                problems.append(names.problem(path, paths.join(prefix), names.messages()["invalid_protocol_slot"]))
            if isinstance(structure, str):
                definition = held_entries.structure(root, structure)
                if definition and not {"tables", "columns"} <= definition[1].keys():
                    problems.append(names.problem(path, paths.join(prefix), names.messages()["invalid_protocol_structure"]))
    return problems


def structure_problems(root: Path, path: Path, where: tuple, name: str) -> list[str]:
    texts = names.messages()
    held = held_entries.structure(root, name)
    if held is None:
        manifests = names.listed(str(files.manifest_path(folder)) for folder in files.folders(root).values())
        return [names.problem(path, paths.join(where), texts["no_structure"].format(name=name, manifests=manifests))]
    return defined_problems(root, *held, name)


def defined_problems(root: Path, file: Path, kinds: dict, name: str) -> list[str]:
    texts, manifest, known = names.messages(), names.manifest_keys(), names.kit_kinds()
    where = (manifest["structures"], name)
    found = held_entries.defining(root, name)
    problems = [names.problem(file, paths.join(where), texts["shadowed_structure"].format(shipped=found[-1][0]))] if len(found) > 1 else []
    if not kinds:
        problems.append(names.problem(file, paths.join(where), texts["empty_structure"].format(kinds=names.listed(known))))
    unknown = [kind for kind in kinds if kind not in known]
    return problems + [names.problem(file, paths.join((*where, kind)), texts["unknown_kind"].format(kind=kind, kinds=names.listed(known))) for kind in unknown]


def form_problems(path: Path, form, where: tuple) -> list[str]:
    rules = names.rules()["entry"]["files_form"]
    if not isinstance(form, dict):
        return [names.problem(path, paths.join(where), names.messages()["not_mapping"])]
    problems = shape(path, form, rules["required"], prefix=where)
    held = [key for key in rules["one_of"] if key in form]
    if len(held) != 1:
        return [*problems, names.problem(path, paths.join(where), names.messages()["one_of"].format(keys=names.listed(rules["one_of"])))]
    return problems + shape(path, form, {held[0]: rules["one_of"][held[0]]}, prefix=where)


def check(root: Path, run_settings: dict, name: str | None = None) -> list[dict]:
    folder = files.user_folder(root)
    held = files.sources(folder)
    if name and name not in held:
        raise ProjectError(names.messages()["not_in_user"].format(folder=folder, name=name, names=names.listed(held)))
    problems = entries(root, folder)
    results = []
    for each in [name] if name else held:
        result, found = source(root, each, run_settings)
        results.append(result)
        problems += found
    if problems:
        raise SpecError(config.listed(dict.fromkeys(problems)))
    return [{**r, names.result_keys()["ok"]: True} for r in results]
