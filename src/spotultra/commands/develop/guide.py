from pathlib import Path

import yaml

from ... import config, datafiles
from ...core import check_rules, library, settings
from ...core.catalog import content as catalog_content
from ...core.catalog import records as catalog_records
from ...core.catalog import roots as catalog_roots
from ...core.catalog import templates as catalog_templates
from ...core.catalog.layout import MODEL_KIND
from ...core.model.parsing import terms as model_terms
from ...core.project import MODEL_FILE, PROJECT_FILE, WORKFLOWS, Project
from ...core.report import theme as theme_mod
from ...core.report.template import options as template_options
from ...errors import ProjectError, SpecError, SpotUltraError
from ...exchange import instructions
from ...exchange import layout as exchange_layout
from ..shared import catalog_context, state
from ..shared.session import opening


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["guide"]


def section_name(key: str) -> str:
    return str(exchange_layout.names()["guide_sections"][key])


def _headings() -> dict:
    return exchange_layout.names()["guide_headings"]


def leaves() -> dict[str, tuple[str, ...]]:
    return {section_name(key): tuple(headings) for key, headings in _headings()["leaves"].items()}


def run(project_dir: str | None = None, section: str | None = None, reference: str = "", report_template: str | None = None, rules: bool = False) -> str:
    if report_template is not None and (section != section_name("report") or not report_template.strip()):
        raise ProjectError(_texts()["template_needs_report"])
    project = opening.open_project(project_dir) if project_dir and Path(project_dir, PROJECT_FILE).exists() else None
    if rules and section:
        return join(*(rules_section(group, project, report_template) for group in check_rules.shown_by(_leaf_key(section))))
    if report_template is not None:
        return template_section(project, report_template)
    if section:
        return leaf(section, project)
    return project_guide(project, reference)


def project_guide(project: Project | None, reference: str = "") -> str:
    if project is None:
        return join(_body(), reference)
    if project.report_only:
        return join(_body(), leaf(section_name("report"), project), (config.data_root().joinpath(*datafiles.GUIDE_REPORT)).read_text(), reference)
    if not project.path(MODEL_FILE).exists():
        return join(_body(), reference)
    return leaf(step(project), project)


def step(project: Project) -> str:
    if not _model_shipped(project):
        return section_name("model")
    return section_name("report_project") if project.workflow == WORKFLOWS[0] else section_name("hardening")


def _model_shipped(project: Project) -> bool:
    try:
        return bool(state.item(project, MODEL_KIND).get(exchange_layout.names()["records"]["refreshed_at"]))
    except SpotUltraError:
        return False


def leaf(section: str, project: Project | None = None, rules: bool = False) -> str:
    found = leaves()
    if section not in found:
        raise ProjectError(_texts()["unknown_section"].format(section=section, sections=config.listed(found)))
    parts = [_sections()[h] for h in found[section]]
    if section == section_name("model") and project is not None and project.workflow == WORKFLOWS[1]:
        parts.append(_sections()[_headings()["checks"]])
    if section == section_name("report"):
        parts.insert(0, template_section(project))
    if section == section_name("model") and project and project.sources:
        named = exchange_layout.texts()["guide"]["named_source"]
        parts += [named.format(name=n, expression=project.source_expression(n)) + _source(s) for n, s in project.sources.items()]
    elif section == section_name("model") and project and project.source:
        parts.append(_source(project.source))
    held = _leaf_key(section)
    if check_rules.pointed(held) and not rules:
        parts.append(check_rules.pointer(section))
    else:
        parts += [rules_section(group, project) for group in check_rules.shown_by(held)]
    return join(*parts)


def _leaf_key(section: str) -> str:
    return next((k for k in _headings()["leaves"] if section_name(k) == section), section)


def rules_section(group: str, project: Project | None = None, report_template: str | None = None) -> str:
    found = _template(project, report_template)
    if found is None:
        return check_rules.unavailable()
    _, template, layout = found
    return "\n".join(
        check_rules.lines(group, layout=layout, rules=template["rules"], core_limits=exchange_layout.names()["core_limits"], modes=model_terms.mode_lists())
    )


def _template(project: Project | None, report_template: str | None) -> tuple | None:
    root = catalog_context.root(project) if project else catalog_roots.catalog_root(required=report_template is not None)
    if root is None:
        return None
    chosen = report_template or (project.report_template if project else None)
    folder = catalog_templates.locate_report_template(root, chosen) if chosen else catalog_records.report_template_dir(root)
    template = catalog_content.read_report_template(folder)
    override = project.theme if project and report_template is None else None
    problems = settings.problems_in(folder, template, override)
    if problems:
        raise SpecError("\n".join(problems))
    return folder, template, theme_mod.values_of(template["theme"], template["layout"], override)["layout"]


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
    return join(*(_sections()[h] for h in _headings()["body"]))


def _sections() -> dict[str, str]:
    found: dict[str, list[str]] = {"": []}
    current = ""
    for line in (config.data_root().joinpath(*datafiles.GUIDE)).read_text().replace(_texts()["keys_marker"], _model_keys()).splitlines():
        if line.startswith(_headings()["prefix"]):
            current = line.strip()
            found[current] = []
        found[current].append(line)
    return {h: "\n".join(lines).rstrip() for h, lines in found.items()}


def _model_keys() -> str:
    found, listed = model_terms.keys(), model_terms.listed
    fields, sourced = found["column_fields"], found["forms"]["source"]["columns"]
    return _texts()["model_keys"].format(
        model=listed(found["model_keys"]),
        tables=listed(found["table_keys"]),
        columns=listed(fields),
        label_columns=listed(k for k in found["column_keys"] if k not in fields and k not in sourced),
        source_columns=listed(k for k in found["column_keys"] if k in sourced),
        measures=listed(found["measure_keys"]),
        types=listed(dict.fromkeys(model_terms.KINDS.values())),
    )


def join(*parts: str) -> str:
    return _texts()["parts"].join(p.rstrip() for p in parts if p and p.strip()) + "\n"


def _page_bindings(slots: list[dict]) -> list[str]:
    texts = _texts()
    values, headers = config.data(*datafiles.REPORT_SLOTS), config.data(*datafiles.REPORT_HEADERS)
    controls, figures = config.data(*datafiles.REPORT_CONTROLS), config.data(*datafiles.REPORT_FIGURES)
    roles, header_keys, content_keys = values["roles"], headers["item_keys"], headers["content_keys"]
    control_keys, child_keys, child_roles = controls["item_keys"], figures["component_keys"], figures["roles"]
    unbound = tuple(child_roles[name] for name in figures["unbound_roles"])
    lines = []
    figure = 0
    for slot in slots:
        role = slot[values["role_key"]]
        if role == roles["header"]:
            for item in slot.get(role, {}).get(headers["definition_keys"]["items"], []):
                content = item.get(header_keys["content"], {})
                if content_keys["intent"] in content:
                    binding = content[content_keys["binding"]]
                    bound = texts["default_measure"].format(binding=binding) if binding else texts["required_measure"]
                    lines.append(texts["header_binding"].format(id=item[header_keys["id"]], intent=content[content_keys["intent"]], bound=bound))
        elif role == roles["control"]:
            for item in slot.get(role, {}).get(controls["definition_keys"]["items"], []):
                if item[control_keys["kind"]] == controls["item_kinds"]["button"]:
                    binding = item[control_keys["binding"]]
                    flow = yaml.safe_dump(binding, default_flow_style=True, sort_keys=False).strip() if binding else None
                    bound = texts["default_action"].format(binding=flow) if binding else texts["required_action"]
                    label = item[control_keys["intent"]] or item.get(control_keys["label"]) or texts["control_label"]
                    lines.append(texts["control_binding"].format(id=item[control_keys["id"]], label=label, bound=bound))
        elif role == roles["figure"]:
            figure += 1
            for child in slot.get(role, {}).get(figures["style_keys"]["components"], []):
                if child[child_keys["role"]] in unbound:
                    continue
                bound = texts["progress_bound"] if child[child_keys["role"]] == child_roles["progress"] else texts["component_bound"]
                lines.append(texts["component_binding"].format(figure=figure, id=child["id"], role=child["role"], bound=bound))
    return lines


def template_section(project: Project | None = None, report_template: str | None = None) -> str:
    texts, joins = _texts(), exchange_layout.texts()["joins"]
    lookup = texts["lookup"]
    found = _template(project, report_template)
    if found is None:
        return texts["no_catalog"].format(lookup=lookup)
    folder, template, layout = found
    chosen = report_template or (project.report_template if project else None)
    name = catalog_records.template_record(folder)[exchange_layout.names()["template_record"]["name"]]
    rules = template["rules"]
    facts = texts["slicer_modes"].format(
        modes=joins["list"].join(rules["slicers"]["modes"]), date=rules["slicers"]["date"], default=rules["slicers"]["default"]
    )
    selection = texts["named_template"] if report_template is not None else texts["project_selection"] if chosen else texts["catalog_default"]
    lines = [texts["heading"].format(name=name, selection=selection), lookup, ""]
    _slot_lines(lines, texts, joins, layout, rules)
    lines += [facts, ""]
    _visual_lines(lines, texts, joins, template)
    lines.append(texts["text_box"])
    lines.append("")
    lines.append(texts["every_visual"])
    return "\n".join(lines)


def _slot_lines(lines, texts, joins, layout, rules) -> None:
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
        lines.append(texts["page_limits"].format(overflow=layout["regions"]["body"]["overflow"]))
        lines.append(texts["no_bindings"])


def _visual_lines(lines, texts, joins, template) -> None:
    grouped: dict[str, list[str]] = {}
    without = []
    for name, entry in template["visuals"].items():
        supported = [option for option in template_options.KNOWN_OPTIONS if option in template_options.visual_options(entry)]
        options = texts["visual_options"].format(options=joins["list"].join(texts["visual_option"].format(option=o) for o in supported)) if supported else ""
        roles = [k for k, role in entry["roles"].items() if role != config.data(*datafiles.FORMATS_PBIR)["visual_roles"]["tooltips"]]
        if len(roles) == len(entry["roles"]):
            without.append(texts["visual_name"].format(name=name))
        grouped.setdefault(texts["visual_roles"].format(roles=joins["list"].join(roles), options=options), []).append(texts["visual_name"].format(name=name))
    lines += [texts["visual_line"].format(names=joins["list"].join(names), roles=roles) for roles, names in grouped.items()]
    if len(without) < len(template["visuals"]):
        lines.append(texts["tooltips"].format(except_kinds=texts["tooltips_except"].format(names=joins["list"].join(without)) if without else ""))


def register(command) -> None:
    c = command("guide", logged=False)
    c.arg(exchange_layout.names()["arguments"]["section"], nargs="?", choices=list(leaves()))
    c.arg(instructions.option("report_template"), metavar=config.data(*datafiles.HELP_COMMANDS_GUIDE)["metavars"]["report_template"])
    c.arg(instructions.option("rules"), action="store_true")


def invoke(args):
    return run(args.project, args.section, args.reference(), getattr(args, instructions.dest("report_template")), getattr(args, instructions.dest("rules")))
