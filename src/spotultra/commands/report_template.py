from pathlib import Path

import yaml

from ..core import catalog, settings
from ..errors import ProjectError, SpecError

ACTIONS = ("new", "set", "default", "check")


def run(
    action: str | None,
    reference: str | None,
    name: str | None = None,
    source: str | None = None,
    default: bool = False,
    values: list[str] | None = None,
    file: str | None = None,
):
    root = catalog.resolve(None, Path.cwd())
    if action is None:
        return catalog.report_templates(root)
    if action == "new":
        copied = catalog.locate_report_template(root, source)
        problems = settings.problems_in(copied)
        if problems:
            raise SpecError("\n".join([f"{catalog.template_record(copied)['name']} ({copied.name}) cannot be copied until it is valid:", *problems]))
        made = catalog.new_report_template(root, name, copied, default)
        made["next"] = (
            f"set its values with `spotultra report-template set {made['report_template']} --value <file>.<path>=<value>` "
            f"or `-f <values.yaml>`; `spotultra report-template default {made['report_template']}` makes it the default"
        )
        return made
    if action == "check":
        return check(root, reference)
    if not (reference or "").strip():
        raise ProjectError(f"report-template {action} names the template: its id or name; `spotultra report-template` lists them")
    folder = catalog.locate_report_template(root, reference)
    if action == "default":
        return {**catalog.set_default_report_template(root, folder), "name": catalog.template_record(folder)["name"]}
    return settings.set_values(folder, parse(values or [], file))


def check(root: Path, reference: str | None) -> list[dict]:
    templates = catalog.report_templates_index(root).parent
    homes = [catalog.locate_report_template(root, reference)] if reference else [templates / t["report_template"] for t in catalog.report_templates(root)]
    results = []
    for home in homes:
        try:
            problems = settings.problems_in(home)
        except ProjectError as e:
            problems = [str(e)]
        results.append({**catalog.template_record(home), "problems": problems})
    failed = [r for r in results if r["problems"]]
    if failed:
        raise SpecError("\n".join(f"{r['name']} ({r['report_template']}): {p}" for r in failed for p in r["problems"]))
    return [{**r, "ok": True} for r in results]


def parse(values: list[str], file: str | None) -> dict:
    if bool(values) == bool(file):
        raise ProjectError("report-template set takes `--value <file>.<path>=<value>` (repeatable) or `-f <values.yaml>`, not both and not neither")
    if file:
        path = Path(file)
        if not path.is_file():
            raise ProjectError(f"{path} not found")
        try:
            data = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ProjectError(f"{path}: not readable as YAML: {e}") from None
        if not isinstance(data, dict) or not data:
            raise ProjectError(f"{path}: expected a mapping of template files to the values to set, such as theme: {{colors: {{accent: '#1B8CF5'}}}}")
        return data
    out: dict = {}
    for item in values:
        key, sep, raw = item.partition("=")
        parts = [p for p in key.strip().split(".")]
        if not sep or len(parts) < 2 or any(not p for p in parts):
            raise ProjectError(f"{item!r}: a value is written <file>.<path>=<value>, such as theme.colors.accent=#1B8CF5")
        node = out
        for depth, part in enumerate(parts[:-1]):
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ProjectError(f"{item!r}: {'.'.join(parts[: depth + 1])} is already set to a value by an earlier --value")
        if parts[-1] in node:
            raise ProjectError(f"{item!r}: {key.strip()} is already set by an earlier --value; give each path once")
        node[parts[-1]] = scalar(raw.strip())
    return out


def scalar(raw: str):
    if raw == "":
        return ""
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw
    if value is None and raw not in ("null", "~"):
        return raw
    if isinstance(value, dict) and ":" not in raw:
        return raw
    return value
