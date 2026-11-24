from pathlib import Path

import yaml

from ... import config
from ...core import library, settings
from ...core.catalog import content as catalog_content
from ...core.catalog import records as catalog_records
from ...core.catalog import roots as catalog_roots
from ...core.catalog import templates as catalog_templates
from ...core.model.parsing import terms as model_terms
from ...core.project import MODEL_FILE, PROJECT_FILE, WORKFLOWS, Project
from ...core.report import theme as theme_mod
from ...core.report.template import options as template_options
from ...errors import ProjectError, SpecError, SpotUltraError
from ...exchange import instructions
from ...exchange import layout as exchange_layout
from ..shared import publish, session, state

REPORT_GUIDE = "GUIDE-report.md"
MESSAGES = ("messages", "develop.yaml")
HELP = ("help", "commands", "guide.yaml")
BODY_SECTIONS = ("", "## Workflow", "## spotultra.yaml", "## Rules that save iterations")
LEAVES = {
    "model": ("## model.yaml",),
    "report_project": ("## Interactive report project",),
    "report": ("## report.yaml",),
    "review": ("## Prototype review",),
    "hardening": ("## Production hardening", "## checks.yaml"),
}


def _texts() -> dict:
    return config.data(*MESSAGES)["guide"]


def section_name(key: str) -> str:
    return str(exchange_layout.names()["guide_sections"][key])


def leaves() -> dict[str, tuple[str, ...]]:
    return {section_name(key): headings for key, headings in LEAVES.items()}


def run(project_dir: str | None = None, section: str | None = None, reference: str = "", report_template: str | None = None) -> str:
    if report_template is not None and (section != section_name("report") or not report_template.strip()):
        raise ProjectError(_texts()["template_needs_report"])
    project = session.open_project(project_dir) if project_dir and Path(project_dir, PROJECT_FILE).exists() else None
    if report_template is not None:
        return template_section(project, report_template)
    if section:
        return leaf(section, project)
    if project is None:
        return join(_body(), reference)
    if project.report_only:
        return join(_body(), leaf(section_name("report"), project), (config.data_root() / REPORT_GUIDE).read_text(), reference)
    if not project.path(MODEL_FILE).exists():
        return join(_body(), reference)
    return leaf(step(project), project)


def step(project: Project) -> str:
    if not _model_shipped(project):
        return section_name("model")
    return section_name("report_project") if project.workflow == WORKFLOWS[0] else section_name("hardening")


def _model_shipped(project: Project) -> bool:
    try:
        return bool(state.item(project, publish.MODEL_KIND).get(exchange_layout.names()["records"]["refreshed_at"]))
    except SpotUltraError:
        return False


def leaf(section: str, project: Project | None = None) -> str:
    found = leaves()
    if section not in found:
        raise ProjectError(_texts()["unknown_section"].format(section=section, sections=config.listed(found)))
    parts = [_sections()[h] for h in found[section]]
    if section == section_name("model") and project is not None and project.workflow == WORKFLOWS[1]:
        parts.append(_sections()["## checks.yaml"])
    if section == section_name("report"):
        parts.insert(0, template_section(project))
    if section == section_name("model") and project and project.source:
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
    return texts["own_source"].format(source=yaml.safe_dump(own, sort_keys=False, width=names["output"]["yaml_width"]).rstrip())


def _body() -> str:
    return join(*(_sections()[h] for h in BODY_SECTIONS))


def _sections() -> dict[str, str]:
    found: dict[str, list[str]] = {"": []}
    current = ""
    for line in (config.data_root() / "GUIDE.md").read_text().replace(_texts()["keys_marker"], _model_keys()).splitlines():
        if line.startswith("## "):
            current = line.strip()
            found[current] = []
        found[current].append(line)
    return {h: "\n".join(lines).rstrip() for h, lines in found.items()}


def _model_keys() -> str:
    found, listed = model_terms.keys(), model_terms.listed
    fields = found["column_fields"]
    return _texts()["model_keys"].format(
        model=listed(found["model_keys"]),
        tables=listed(found["table_keys"]),
        columns=listed(fields),
        source_columns=listed(k for k in found["column_keys"] if k not in fields),
        measures=listed(found["measure_keys"]),
        types=listed(dict.fromkeys(model_terms.KINDS.values())),
    )


def join(*parts: str) -> str:
    return _texts()["parts"].join(p.rstrip() for p in parts if p and p.strip()) + "\n"


def _page_bindings(slots: list[dict]) -> list[str]:
    texts = _texts()
    lines = []
    figure = 0
    for slot in slots:
        role = slot["role"]
        if role == "header":
            for item in slot.get("header", {}).get("items", []):
                content = item.get("content", {})
                if "intent" in content:
                    bound = texts["default_measure"].format(binding=content["binding"]) if content["binding"] else texts["required_measure"]
                    lines.append(texts["header_binding"].format(id=item["id"], intent=content["intent"], bound=bound))
        elif role == "control":
            for item in slot.get("control", {}).get("items", []):
                if item["kind"] == "button":
                    binding = item["binding"]
                    flow = yaml.safe_dump(binding, default_flow_style=True, sort_keys=False).strip() if binding else None
                    bound = texts["default_action"].format(binding=flow) if binding else texts["required_action"]
                    label = item["intent"] or item.get("label") or texts["control_label"]
                    lines.append(texts["control_binding"].format(id=item["id"], label=label, bound=bound))
        elif role == "figure":
            figure += 1
            for child in slot.get("figure", {}).get("components", []):
                if child["role"] in ("decoration", "unsupported"):
                    continue
                bound = texts["progress_bound"] if child["role"] == "progress" else texts["component_bound"]
                lines.append(texts["component_binding"].format(figure=figure, id=child["id"], role=child["role"], bound=bound))
    return lines


def template_section(project: Project | None = None, report_template: str | None = None) -> str:
    texts, joins = _texts(), exchange_layout.texts()["joins"]
    root = catalog_roots.catalog_root(required=bool(project) or report_template is not None)
    lookup = texts["lookup"]
    if root is None:
        return texts["no_catalog"].format(lookup=lookup)
    chosen = report_template or (project.report_template if project else None)
    folder = catalog_templates.locate_report_template(root, chosen) if chosen else catalog_records.report_template_dir(root)
    template = catalog_content.read_report_template(folder)
    override = project.theme if project and report_template is None else None
    problems = settings.problems_in(folder, template, override)
    if problems:
        raise SpecError("\n".join(problems))
    name = catalog_records.template_record(folder)[exchange_layout.names()["template_record"]["name"]]
    layout = theme_mod.values_of(template["theme"], template["layout"], override)["layout"]
    rules = template["rules"]
    facts = texts["slicer_modes"].format(
        modes=joins["list"].join(rules["slicers"]["modes"]), date=rules["slicers"]["date"], default=rules["slicers"]["default"]
    )
    selection = texts["named_template"] if report_template is not None else texts["project_selection"] if chosen else texts["catalog_default"]
    lines = [texts["heading"].format(name=name, selection=selection), lookup, ""]
    if slots := layout.get("slots"):
        roles = [slot["role"] for slot in slots]
        lines.append(texts["page_slots"].format(figures=roles.count("figure"), visuals=roles.count("visual"), slicers=roles.count("slicer")))
        lines += _page_bindings(slots) or [texts["no_bindings"]]
        styles = []
        for slot in slots:
            if slot["role"] == "visual":
                style = slot.get("visual") or {}
                family = style.get("kind", texts["any_kind"])
                styles.append(texts["slot_style"].format(family=family, visual=style["visual"]) if style.get("visual") else family)
        if styles:
            lines.append(texts["slot_styles"].format(styles=joins["list"].join(styles)))
        lines.append(texts["overflow"])
    else:
        budgets = layout["budgets"]
        lines.append(
            texts["page_limits"].format(
                page=budgets["page"], visuals=budgets["visuals"], views=rules["limits"]["views"], overflow=layout["regions"]["body"]["overflow"]
            )
        )
        lines.append(texts["no_bindings"])
    labels = texts["label_fit"] if rules["limits"]["label_fit"] else ""
    lines += [texts["text_limits"].format(subtitle=layout["budgets"]["subtitle_chars"], labels=labels), facts, ""]
    grouped: dict[str, list[str]] = {}
    without = []
    for name, entry in template["visuals"].items():
        supported = [option for option in template_options.KNOWN_OPTIONS if option in template_options.visual_options(entry)]
        options = texts["visual_options"].format(options=joins["list"].join(texts["visual_option"].format(option=o) for o in supported)) if supported else ""
        roles = [k for k, role in entry["roles"].items() if role != "Tooltips"]
        if len(roles) == len(entry["roles"]):
            without.append(texts["visual_name"].format(name=name))
        grouped.setdefault(texts["visual_roles"].format(roles=joins["list"].join(roles), options=options), []).append(texts["visual_name"].format(name=name))
    lines += [texts["visual_line"].format(names=joins["list"].join(names), roles=roles) for roles, names in grouped.items()]
    if len(without) < len(template["visuals"]):
        lines.append(texts["tooltips"].format(except_kinds=texts["tooltips_except"].format(names=joins["list"].join(without)) if without else ""))
    lines.append(texts["text_box"])
    lines.append("")
    lines.append(texts["every_visual"])
    return "\n".join(lines)


def register(command) -> None:
    c = command("guide", logged=False)
    c.arg(exchange_layout.names()["arguments"]["section"], nargs="?", choices=list(leaves()))
    c.arg(instructions.option("report_template"), metavar=config.data(*HELP)["metavars"]["report_template"])


def invoke(args):
    return run(args.project, args.section, args.reference(), getattr(args, instructions.dest("report_template")))
