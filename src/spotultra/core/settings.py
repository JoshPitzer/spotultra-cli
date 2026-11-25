import hashlib
from pathlib import Path

import yaml

from .. import config, datafiles
from ..errors import SpecError
from .catalog import content as catalog_content
from .catalog import layout as catalog_layout
from .catalog import records as catalog_records
from .catalog import roots as catalog_roots
from .catalog import templates as catalog_templates
from .report import theme
from .report.template import scalars as template_scalars
from .report.template import validation as template_validation


def template_digest(template: dict) -> str:
    content = {kind: template[kind] for kind in catalog_layout.TEMPLATE_FILES}
    content["assets"] = {name: hashlib.sha256(data).hexdigest() for name, data in template["assets"].items()}
    return hashlib.sha256(yaml.safe_dump(content, sort_keys=True).encode()).hexdigest()


def palette_baseline(root: Path) -> dict:
    path = root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.PALETTE_BASELINE_FILE
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise SpecError(_texts()["baseline_unreadable"].format(path=path, error=error)) from None
    if not isinstance(data, dict) or not isinstance(data.get("colors"), dict) or not data["colors"]:
        raise SpecError(_texts()["baseline_shape"].format(path=path))
    for name, value in [("primary", data.get("primary")), *data["colors"].items()]:
        if not isinstance(name, str) or not isinstance(value, str) or not template_scalars.COLOUR.fullmatch(value):
            raise SpecError(_texts()["not_hex"].format(path=path, name=name))
    return data


def report_template(project_dir: Path | None, requirement: str | None = None, override: dict | None = None, chosen: str | None = None) -> dict:
    folder = template_dir(project_dir, requirement, chosen)
    template = catalog_content.read_report_template(folder)
    problems = problems_in(folder, template, override)
    if problems:
        raise SpecError(config.listed(problems))
    return template


def template_problems(
    project_dir: Path | None, requirement: str | None, override: dict | None = None, template: dict | None = None, chosen: str | None = None
) -> list[str]:
    folder = template_dir(project_dir, requirement, chosen)
    template = template if template is not None else catalog_content.read_report_template(folder)
    return problems_in(folder, template, override)


def template_dir(project_dir: Path | None, requirement: str | None = None, chosen: str | None = None) -> Path:
    root = _root(project_dir, requirement)
    return catalog_templates.locate_report_template(root, chosen) if chosen else catalog_records.report_template_dir(root)


def report_template_in(folder: Path) -> dict:
    template = catalog_content.read_report_template(folder)
    problems = problems_in(folder, template)
    if problems:
        raise SpecError(config.listed(problems))
    return template


def problems_in(folder: Path, template: dict | None = None, override: dict | None = None) -> list[str]:
    template = template if template is not None else catalog_content.read_report_template(folder)
    located = config.data(*datafiles.MESSAGES_CORE_CORE)["specyaml"]["located"]
    return [located.format(location=folder / f"{kind}.yaml", message=message) for kind, message in template_validation.template_problems(template, override)]


def set_values(folder: Path, values: dict) -> dict:
    result = write_values(folder, values, catalog_content.read_report_template(folder), folder)
    record = catalog_records.touch_report_template(folder) if result[_result_keys()["files"]] else catalog_records.template_record(folder)
    return {**record, **result}


def write_values(folder: Path, values: dict, current: dict, destination: Path) -> dict:
    unknown = [str(kind) for kind in values if kind not in catalog_layout.TEMPLATE_FILES]
    if unknown:
        raise SpecError(_texts()["not_template"].format(unknown=config.listed(unknown), files=config.listed(catalog_layout.TEMPLATE_FILES)))
    bad = [kind for kind, value in values.items() if not isinstance(value, dict)]
    if bad:
        raise SpecError(_texts()["not_mapping"].format(first=bad[0], kinds=config.listed(bad)))
    merged = {**current, **{kind: theme.merged(current[kind], values.get(kind)) for kind in catalog_layout.TEMPLATE_FILES}}
    problems = problems_in(folder, merged)
    if problems:
        raise SpecError(config.listed([_texts()["refused"], *problems]))
    changed = [kind for kind in catalog_layout.TEMPLATE_FILES if merged[kind] != current[kind]]
    for kind in changed:
        (destination / f"{kind}.yaml").write_text(dump(kind, merged[kind]))
    return {
        config.data(*datafiles.EXCHANGE_LAYOUT)["template_set"]["changed"]: changes(current, merged),
        _result_keys()["files"]: [f"{kind}.yaml" for kind in changed],
    }


def changes(before: dict, after: dict, prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in after.items():
        here = f"{prefix}{_separator()}{key}" if prefix else str(key)
        if key not in before:
            out += paths(value, here) if isinstance(value, dict) and value else [here]
        elif isinstance(value, dict) and isinstance(before[key], dict):
            out += changes(before[key], value, here)
        elif value != before[key]:
            out.append(here)
    return out


def dump(kind: str, data: dict) -> str:
    body = yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=float("inf"), default_flow_style=False)
    return _texts()["header"].format(kind=kind, body=body)


def paths(values: dict, prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in values.items():
        here = f"{prefix}{_separator()}{key}" if prefix else str(key)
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


def discovery() -> dict:
    path = catalog_roots.catalog_root() / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
    if not path.is_file():
        raise SpecError(_texts()["no_discovery"].format(path=path))
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise SpecError(config.data(*datafiles.MESSAGES_COMMON)["files"]["invalid_yaml"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise SpecError(_texts()["no_discovery"].format(path=path))
    return data


def _root(project_dir: Path | None, requirement: str | None) -> Path:
    return catalog_roots.catalog_root()


def _separator() -> str:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["template_values"]["path_separator"]


def _result_keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["result"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["settings"]
