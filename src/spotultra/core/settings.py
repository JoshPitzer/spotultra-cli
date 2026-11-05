from pathlib import Path

import yaml

from ..errors import SpecError
from . import catalog
from .report import theme


def report_template(project_dir: Path | None, requirement: str | None = None, override: dict | None = None, chosen: str | None = None) -> dict:
    folder = template_dir(project_dir, requirement, chosen)
    template = catalog.read_report_template(folder)
    problems = problems_in(folder, template, override)
    if problems:
        raise SpecError("\n".join(problems))
    return template


def template_problems(
    project_dir: Path | None, requirement: str | None, override: dict | None = None, template: dict | None = None, chosen: str | None = None
) -> list[str]:
    folder = template_dir(project_dir, requirement, chosen)
    template = template if template is not None else catalog.read_report_template(folder)
    return problems_in(folder, template, override)


def template_dir(project_dir: Path | None, requirement: str | None = None, chosen: str | None = None) -> Path:
    root = _root(project_dir, requirement)
    return catalog.locate_report_template(root, chosen) if chosen else catalog.report_template_dir(root)


def report_template_in(folder: Path) -> dict:
    template = catalog.read_report_template(folder)
    problems = problems_in(folder, template)
    if problems:
        raise SpecError("\n".join(problems))
    return template


def problems_in(folder: Path, template: dict | None = None, override: dict | None = None) -> list[str]:
    template = template if template is not None else catalog.read_report_template(folder)
    return [f"{folder / f'{kind}.yaml'}: {message}" for kind, message in theme.template_problems(template, override)]


def set_values(folder: Path, values: dict) -> dict:
    unknown = [str(kind) for kind in values if kind not in catalog.TEMPLATE_FILES]
    if unknown:
        raise SpecError(f"{', '.join(unknown)}: not a template file; a path starts with one of {', '.join(catalog.TEMPLATE_FILES)}")
    bad = [kind for kind, value in values.items() if not isinstance(value, dict)]
    if bad:
        raise SpecError(f"{', '.join(bad)}: a template file holds a mapping; give a path into it, such as {bad[0]}.<key>=<value>")
    current = catalog.read_report_template(folder)
    merged = {kind: theme.merged(current[kind], values.get(kind)) for kind in catalog.TEMPLATE_FILES}
    merged["assets"] = current["assets"]
    problems = problems_in(folder, merged)
    if problems:
        raise SpecError("\n".join(["refused, nothing written:", *problems]))
    changed = [kind for kind in catalog.TEMPLATE_FILES if merged[kind] != current[kind]]
    for kind in changed:
        (folder / f"{kind}.yaml").write_text(dump(kind, merged[kind]))
    record = catalog.touch_report_template(folder) if changed else catalog.template_record(folder)
    return {**record, "changed": changes(current, merged), "files": [f"{kind}.yaml" for kind in changed]}


def changes(before: dict, after: dict, prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in after.items():
        here = f"{prefix}.{key}" if prefix else str(key)
        if key not in before:
            out += paths(value, here) if isinstance(value, dict) and value else [here]
        elif isinstance(value, dict) and isinstance(before[key], dict):
            out += changes(before[key], value, here)
        elif value != before[key]:
            out.append(here)
    return out


def dump(kind: str, data: dict) -> str:
    body = yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=float("inf"), default_flow_style=False)
    return f"# {kind}.yaml, maintained by `spotultra report-template set`: change it with that command, do not retype it\n{body}"


def paths(values: dict, prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in values.items():
        here = f"{prefix}.{key}" if prefix else str(key)
        out += paths(value, here) if isinstance(value, dict) and value else [here]
    return out


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def report_template_file(project_dir: Path | None, requirement: str | None, kind: str, chosen: str | None = None) -> Path:
    return template_dir(project_dir, requirement, chosen) / f"{kind}.yaml"


def rules(project_dir: Path, requirement: str | None = None, chosen: str | None = None) -> dict:
    return report_template(project_dir, requirement, chosen=chosen)["rules"]


def report_template_here() -> dict:
    return report_template(None)


def visuals(project_dir: Path | None = None, requirement: str | None = None, chosen: str | None = None) -> dict:
    return report_template(project_dir, requirement, chosen=chosen)["visuals"]


def _root(project_dir: Path | None, requirement: str | None) -> Path:
    return catalog.root_of(project_dir, requirement) if project_dir is not None else catalog.resolve(None, Path.cwd())
