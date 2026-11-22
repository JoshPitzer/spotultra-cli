from pathlib import Path

import yaml

from ... import config
from ...core import library, settings
from ...core.catalog import content as catalog_content
from ...core.catalog import records as catalog_records
from ...core.catalog import roots as catalog_roots
from ...core.catalog import templates as catalog_templates
from ...core.project import MODEL_FILE, PROJECT_FILE, Project
from ...core.report import theme as theme_mod
from ...core.report.template import options as template_options
from ...errors import ProjectError, SpecError, SpotUltraError
from ...exchange import layout as exchange_layout
from ..shared import publish, session, state

REPORT_GUIDE = "GUIDE-report.md"
BODY_SECTIONS = ("", "## Workflow", "## spotultra.yaml", "## Rules that save iterations")
LEAVES = {
    "model": ("## model.yaml",),
    "report-project": ("## Interactive report project",),
    "report": ("## report.yaml",),
    "review": ("## Prototype review",),
    "hardening": ("## Production hardening", "## checks.yaml"),
}


def run(project_dir: str | None = None, section: str | None = None, reference: str = "", report_template: str | None = None) -> str:
    if report_template is not None and (section != "report" or not report_template.strip()):
        raise ProjectError("use `spotultra guide report --report-template <id or name>` to inspect a catalog template")
    project = session.open_project(project_dir) if project_dir and Path(project_dir, PROJECT_FILE).exists() else None
    if report_template is not None:
        return template_section(project, report_template)
    if section:
        return leaf(section, project)
    if project is None:
        return join(_body(), reference)
    if project.report_only:
        return join(_body(), leaf("report", project), (config.data_root() / REPORT_GUIDE).read_text(), reference)
    if not project.path(MODEL_FILE).exists():
        return join(_body(), reference)
    return leaf(step(project), project)


def step(project: Project) -> str:
    if not _model_shipped(project):
        return "model"
    return "report-project" if project.workflow == "prototype" else "hardening"


def _model_shipped(project: Project) -> bool:
    try:
        return bool(state.item(project, publish.MODEL_KIND).get(exchange_layout.names()["records"]["refreshed_at"]))
    except SpotUltraError:
        return False


def leaf(section: str, project: Project | None = None) -> str:
    if section not in LEAVES:
        raise ProjectError(f"unknown guide section '{section}'; sections: {', '.join(LEAVES)}")
    parts = [_sections()[h] for h in LEAVES[section]]
    if section == "model" and project is not None and project.workflow == "production":
        parts.append(_sections()["## checks.yaml"])
    if section == "report":
        parts.insert(0, template_section(project))
    if section == "model" and project and project.source:
        parts.append(_source(project.source))
    return join(*parts)


def _source(source: dict) -> str:
    names, texts = exchange_layout.names(), exchange_layout.texts()["guide"]
    key, laid = names["project_config"]["template"], names["profile_source"]
    template = source.get(key)
    if template and template != laid["laid_over"]:
        return texts["template_source"].format(template=template, source=library.source_text(template).rstrip())
    shipped = library.sources().get(template) or {}
    own = {**{k: shipped[k] for k in laid["compared"]["source"] if k in shipped}, **{k: v for k, v in source.items() if k != key}}
    return texts["own_source"].format(source=yaml.safe_dump(own, sort_keys=False, width=200).rstrip())


def _body() -> str:
    return join(*(_sections()[h] for h in BODY_SECTIONS))


def _sections() -> dict[str, str]:
    found: dict[str, list[str]] = {"": []}
    current = ""
    for line in (config.data_root() / "GUIDE.md").read_text().splitlines():
        if line.startswith("## "):
            current = line.strip()
            found[current] = []
        found[current].append(line)
    return {h: "\n".join(lines).rstrip() for h, lines in found.items()}


def join(*parts: str) -> str:
    return "\n\n".join(p.rstrip() for p in parts if p and p.strip()) + "\n"


def _page_bindings(slots: list[dict]) -> list[str]:
    lines = []
    figure = 0
    for slot in slots:
        role = slot["role"]
        if role == "header":
            for item in slot.get("header", {}).get("items", []):
                content = item.get("content", {})
                if "intent" in content:
                    bound = f"default measure {content['binding']}" if content["binding"] else "required measure"
                    lines.append(f"headers.{item['id']}: {content['intent']}; {bound}")
        elif role == "control":
            for item in slot.get("control", {}).get("items", []):
                if item["kind"] == "button":
                    binding = item["binding"]
                    bound = f"default {yaml.safe_dump(binding, default_flow_style=True, sort_keys=False).strip()}" if binding else "required action"
                    lines.append(f"controls.{item['id']}: {item['intent'] or item.get('label') or 'button'}; {bound}")
        elif role == "figure":
            figure += 1
            for child in slot.get("figure", {}).get("components", []):
                if child["role"] in ("decoration", "unsupported"):
                    continue
                bound = "value and remaining measures" if child["role"] == "progress" else "measure"
                lines.append(f"Figure {figure} components.{child['id']}: {child['role']}; required {bound}")
    return lines


def template_section(project: Project | None = None, report_template: str | None = None) -> str:
    root = catalog_roots.catalog_root(required=bool(project) or report_template is not None)
    lookup = 'Project: `spotultra guide report -p "<project>"`. Other template: `spotultra guide report --report-template "<name or id>"`.'
    if root is None:
        return f"Select a catalog for template details. {lookup}"
    chosen = report_template or (project.report_template if project else None)
    folder = catalog_templates.locate_report_template(root, chosen) if chosen else catalog_records.report_template_dir(root)
    template = catalog_content.read_report_template(folder)
    override = project.theme if project and report_template is None else None
    problems = settings.problems_in(folder, template, override)
    if problems:
        raise SpecError("\n".join(problems))
    name = catalog_records.template_record(folder)["name"]
    layout = theme_mod.values_of(template["theme"], template["layout"], override)["layout"]
    rules = template["rules"]
    facts = f"Slicer modes: {', '.join(rules['slicers']['modes'])} (dates: {rules['slicers']['date']}, else {rules['slicers']['default']})."
    selection = "named template" if report_template is not None else "project selection" if chosen else "catalog default"
    lines = [f"## The report template: {name} ({selection})", lookup, ""]
    if slots := layout.get("slots"):
        roles = [slot["role"] for slot in slots]
        lines.append(f"Page slots: {roles.count('figure')} figures, {roles.count('visual')} visuals, {roles.count('slicer')} slicers.")
        lines += _page_bindings(slots) or ["Page bindings: none."]
        styles = []
        for slot in slots:
            if slot["role"] == "visual":
                style = slot.get("visual") or {}
                family = style.get("kind", "any")
                styles.append(f"{family}/{style['visual']}" if style.get("visual") else family)
        if styles:
            lines.append(f"Visual slot styles in order: {', '.join(styles)}.")
        lines.append("Move overflow to another page. Slotted pages omit headline, strip, views and open.")
    else:
        budgets = layout["budgets"]
        lines.append(
            f"Page limits: {budgets['page']} figures and visuals combined, {budgets['visuals']} charts and tables, {rules['limits']['views']} views. "
            f"Available body space can reduce fit. Overflow policy: {layout['regions']['body']['overflow']}."
        )
        lines.append("Page bindings: none.")
    lines += [facts, ""]
    grouped: dict[str, list[str]] = {}
    without = []
    for name, entry in template["visuals"].items():
        supported = [option for option in template_options.KNOWN_OPTIONS if option in template_options.visual_options(entry)]
        options = f"; also {', '.join(f'`{o}: true`' for o in supported)} as a key of the visual" if supported else ""
        roles = [k for k, role in entry["roles"].items() if role != "Tooltips"]
        if len(roles) == len(entry["roles"]):
            without.append(f"`{name}`")
        grouped.setdefault(f"{', '.join(roles)}{options}", []).append(f"`{name}`")
    lines += [f"- {', '.join(names)}: {roles}" for roles, names in grouped.items()]
    if len(without) < len(template["visuals"]):
        lines.append(f"- `tooltips` (hover fields): every kind{' except ' + ', '.join(without) if without else ''}; `rows` is small multiples")
    lines.append("- `text`: a text box (`text: Title`, `body:` lines: `# heading`, `**Label:** text`)")
    lines.append("")
    lines.append("Every visual takes sort (`Field asc|desc`), filters, width, subtitle; charts also labels (true/false).")
    return "\n".join(lines)


def register(command) -> None:
    c = command("guide", logged=False)
    c.arg("section", nargs="?", choices=list(LEAVES))
    c.arg("--report-template", metavar="ID|NAME")


def invoke(args):
    return run(args.project, args.section, args.reference(), args.report_template)
