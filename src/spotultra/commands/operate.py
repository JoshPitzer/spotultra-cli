import re
import uuid
from pathlib import Path

import yaml

from .. import config
from ..core import catalog, datasource, dax, library, naming, requirement, settings
from ..core import project as project_spec
from ..core.discovery import models as discovery_models
from ..core.project import MODEL_FILE, PROJECT_FILE, REPORT_FILE, WORKFLOWS, Project
from ..core.report import pbir, regions
from ..core.report import theme as theme_mod
from ..core.report import writer as report_writer
from ..errors import ProjectError, ServiceError, SpotUltraError
from ..service import fabric, powerbi
from . import connect, state, target
from .publish import load_model


def _target(project: Project, model: str | None) -> tuple[str, str]:
    found = target.resolve(project, None if project.report_only and model is None else (model or load_model(project)[0].name))
    return found.workspace_id, found.model_id


def connections(
    project: Project | None = None, model: str | None = None, name: str | None = None, kind: str | None = None, details: str | None = None
) -> list[dict]:
    if project is None:
        return connect.available(name, kind, details)
    workspace, model_id = _target(project, model)
    return [vars(m) for m in connect.plan(workspace, model_id, project.connection)]


def refresh(project: Project, model: str | None = None) -> dict:
    target.refuse_model_commands(project, "refresh")
    return powerbi.refresh(*_target(project, model))


_SCALAR_START = re.compile(
    r"^\s*(?:\[|[-+]?\d|\"|(?:COUNTROWS|COUNT|COUNTA|COUNTX|COUNTBLANK|DISTINCTCOUNT|SUM|SUMX|AVERAGE|AVERAGEX|MIN|MINX|MAX|MAXX|CALCULATE|DIVIDE|IF|SWITCH"
    r"|FORMAT|DATEDIFF|LOOKUPVALUE|ISBLANK|SELECTEDVALUE|HASONEVALUE|CONCATENATEX|COALESCE|RANKX|NOW|TODAY|UTCNOW|YEAR|MONTH|DAY|DATE|VALUE|LEN|ROUND"
    r"|ABS|MEDIAN|MEDIANX|PERCENTILE\.INC|PERCENTILE\.EXC|FIRSTNONBLANK|LASTNONBLANK|MAXA|MINA|BLANK|TRUE|FALSE|NOT|AND|OR|INT|CONTAINSSTRING)\s*\()",
    re.I,
)


def query(project: Project, text: str, model: str | None = None) -> list[dict]:
    head = dax.skip_comments(text)
    if head.upper().startswith(("EVALUATE", "DEFINE")):
        wrapped = text
    elif _SCALAR_START.match(head):
        wrapped = f"EVALUATE {{ {text}\n}}"
    else:
        wrapped = f"EVALUATE {text}\n"
    try:
        return powerbi.execute_dax(*_target(project, model), dax.quote_tables(wrapped, _table_names(project, model)))
    except ServiceError as e:
        if model == naming.item("discovery", project.dir, project.name, project.requirement):
            raise ServiceError(
                f"{e}\nthe Discovery model holds only the profile tables ({', '.join(discovery_models.PROFILE_TABLES)}), not the source tables; "
                "read profile.md, or query the source tables after `ship --until model` against the model itself"
            ) from None
        if _uses_info(text):
            raise ServiceError(
                f"INFO functions are not available on this model; use `spotultra inspect`, or SUMMARIZECOLUMNS over the table, instead\n{e}"
            ) from None
        if wrapped is text:
            raise
        raise ServiceError(
            f'{e}\nwrapped as: {wrapped.strip()}\nfor a scalar use ROW("v", <expr>) or {{ <expr> }}; for a table pass the table expression'
        ) from None


_INFO_FAMILY = "INFO."


def _uses_info(text: str) -> bool:
    return any(kind == "word" and word.upper().startswith(_INFO_FAMILY) for kind, _, word in dax.tokens(text))


TEXT_ESCAPES = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}


def cell(value) -> str:
    return "" if value is None else "".join(TEXT_ESCAPES.get(ch, ch) for ch in str(value))


def _table_names(project: Project, model: str | None) -> list[str]:
    if model == naming.item("discovery", project.dir, project.name, project.requirement):
        return list(discovery_models.PROFILE_TABLES)
    if project.report_only:
        return target.read_table_names(target.resolve(project)) if model is None else []
    try:
        spec_model = load_model(project)[0]
    except SpotUltraError:
        return []
    return [t.name for t in spec_model.tables] if model in (None, spec_model.name) else []


def source(name: str) -> str:
    template = library.sources().get(name)
    if template is None:
        raise ProjectError(f"unknown source template '{name}'; run `spotultra sources`")
    return yaml.safe_dump(template, sort_keys=False, width=200)


def sources() -> list[dict]:
    return [
        {"template": name, "verified": bool(t.get("verified")), "params": ", ".join(t.get("parameters") or {}), "about": t.get("description", "")}
        for name, t in library.sources().items()
    ]


REPORT_GUIDE = "GUIDE-report.md"
BODY_SECTIONS = ("", "## Workflow", "## spotultra.yaml", "## Rules that save iterations")
LEAVES = {
    "model": ("## model.yaml",),
    "report-project": ("## Interactive report project",),
    "report": ("## report.yaml",),
    "review": ("## Prototype review",),
    "hardening": ("## Production hardening", "## checks.yaml"),
}


def about() -> str:
    return (config.data_root() / "scaffold" / "catalog.md").read_text()


def guide(project_dir: str | None = None, section: str | None = None, reference: str = "") -> str:
    project = project_spec.load(project_dir) if project_dir and Path(project_dir, PROJECT_FILE).exists() else None
    if section:
        return leaf(section, project)
    if project is None:
        return _join(_body(), reference)
    if project.report_only:
        return _join(_body(), leaf("report", project), (config.data_root() / REPORT_GUIDE).read_text(), reference)
    if not project.path(MODEL_FILE).exists():
        return _join(_body(), reference)
    return leaf(step(project), project)


def step(project: Project) -> str:
    if not _model_shipped(project):
        return "model"
    return "report-project" if project.workflow == "prototype" else "hardening"


def workflow(project_dir: str, name: str | None = None) -> str:
    if name:
        project_spec.set_workflow(project_dir, name)
    project = project_spec.load(project_dir)
    chosen = f"workflow: {project.workflow} ({project.path(PROJECT_FILE)})"
    if name == "production" and not project.report_only:
        return _join(chosen, leaf("hardening", project))
    return _join(chosen, guide(project_dir))


def _model_shipped(project: Project) -> bool:
    try:
        return bool(state.item(project, "SemanticModel", load_model(project)[0].name).get("refreshed_at"))
    except SpotUltraError:
        return False


def leaf(section: str, project: Project | None = None) -> str:
    if section not in LEAVES:
        raise ProjectError(f"unknown guide section '{section}'; sections: {', '.join(LEAVES)}")
    parts = [_sections()[h] for h in LEAVES[section]]
    if section == "model" and project is not None and project.workflow == "production":
        parts.append(_sections()["## checks.yaml"])
    if section == "report":
        parts.append(template_section(project))
    template = (project.source or {}).get("template") if section == "model" and project else None
    if template:
        parts.append(f"## This project's source template: {template}\n\n```yaml\n{source(template).rstrip()}\n```")
    return _join(*parts)


def _body() -> str:
    return _join(*(_sections()[h] for h in BODY_SECTIONS))


def _sections() -> dict[str, str]:
    found: dict[str, list[str]] = {"": []}
    current = ""
    for line in (config.data_root() / "GUIDE.md").read_text().splitlines():
        if line.startswith("## "):
            current = line.strip()
            found[current] = []
        found[current].append(line)
    return {h: "\n".join(lines).rstrip() for h, lines in found.items()}


def _join(*parts: str) -> str:
    return "\n\n".join(p.rstrip() for p in parts if p and p.strip()) + "\n"


def _report_override(project: Project | None) -> dict:
    report = project.path(REPORT_FILE) if project is not None else None
    spec = yaml.safe_load(report.read_text()) if report is not None and report.exists() else None
    return report_writer.override(spec if isinstance(spec, dict) else {}, project.theme if project is not None else None)


def template_section(project: Project | None = None) -> str:
    override = _report_override(project)
    template = settings.report_template(
        project.dir if project else None, project.requirement if project else None, override, project.report_template if project else None
    )
    values, rules = theme_mod.values_of(template["theme"], template["layout"], override), template["rules"]
    page = regions.Layout(values["layout"])
    canvas, fit, limits, budgets = page.canvas, page.fit, rules["limits"], page.budgets
    content = int(canvas["width"]) - 2 * int(canvas["margin"])
    gap, grid = int(canvas["gap"]), int(canvas["grid"])
    figures, holder = page.region("figures"), page.holder("filters")
    per_line = regions.per_line(content, int(figures["min_width"]), gap) if figures else 1
    card_fit = pbir.label_chars(round((content - gap * (per_line - 1)) / per_line) // grid * grid, float(values["fonts"]["card_label"]), fit)
    strip_fit = pbir.label_chars(content // int(limits["strip_max"]), float(values["fonts"]["card_label"]), fit)
    slicers = f"{holder[1]['capacity']} {holder[0]} slicers" if holder else "slicers in their own region"
    facts = (
        f"Canvas {canvas['width']} x {canvas['height']}. Per page at most {budgets['page']} cards and visuals, {budgets['visuals']} charts and "
        f"tables, {slicers}, {limits['views']} views. A strip holds {limits['strip_min']} to {limits['strip_max']} figures, "
        f"a card up to {limits['reference_labels']} reference labels. A card label fits about {card_fit} characters, a strip label about {strip_fit}, "
        f"a subtitle {budgets['subtitle_chars']}. Slicer modes: {', '.join(rules['slicers']['modes'])} (dates: {rules['slicers']['date']}, "
        f"else {rules['slicers']['default']})."
    )
    lines = ["## The report template", "", facts, ""]
    grouped: dict[str, list[str]] = {}
    without = []
    for name, entry in template["visuals"].items():
        options = f"; also {', '.join(f'`{o}: true`' for o in entry['options'])} as a key of the visual" if entry.get("options") else ""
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


def init(
    directory: str | None,
    template: str | None,
    params: list[str],
    workspace: str,
    connection: str | None = None,
    name: str | None = None,
    force: bool = False,
    model: str | None = None,
    model_workspace: str | None = None,
    workflow: str = WORKFLOWS[0],
    requirement_ref: str | None = None,
    report_template: str | None = None,
) -> str:
    if bool(template) == bool(model):
        raise ProjectError("init needs --template <source template> for a model project, or --model <deployed model name> for a report project")
    kind = catalog.INTERACTIVE_REPORTS_DIR if model else catalog.SEMANTIC_MODELS_DIR
    link = _link(requirement_ref, kind) if requirement_ref else None
    directory = directory or (link["folder"] if link else ".")
    name = name or (link["name"] if link else None)
    if link and not name:
        raise ProjectError(
            f"requirement {link['requirement']} has no project name: "
            f"its extracted/{requirement.OVERVIEW_KIND} has no `{requirement.FIELD_KEY}: {requirement.NAME_FIELD}` item. "
            f"Add one (what the deliverable will be called; ask the user when the material does not say) to "
            f"{link['home'] / requirement.EXTRACTED_DIR / requirement.OVERVIEW_KIND / f'{requirement.OVERVIEW_KIND}.yaml'}, "
            f"run `spotultra requirement check {link['requirement']}`, then init again"
        )
    chosen = _chosen_template(report_template)
    if model:
        return _init_report(directory, workspace, name, force, model, model_workspace, link, chosen)
    templates = library.sources()
    if template not in templates:
        raise ProjectError(f"unknown source template '{template}'; available: {', '.join(templates)}")
    declared = templates[template].get("parameters") or {}
    values = {}
    for item in params or []:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ProjectError(f"--param {item}: use NAME=VALUE")
        values[key.strip()] = value
    unknown = sorted(set(values) - set(declared))
    if unknown:
        raise ProjectError(f"template {template} has no parameters {unknown}; its parameters: {', '.join(declared) or 'none'}")
    missing = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and "default" in v)]
    if missing:
        about = "; ".join(f"{k}: {(declared[k] or {}).get('about', '')}" for k in missing)
        raise ProjectError(f"template {template} needs --param for {', '.join(missing)} ({about})")
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    if link and not link["data_sources"]:
        raise ProjectError(
            f"requirement {link['requirement']} names no data source: add `data_source: <id>` to its extracted/sources items "
            f"and run `spotultra requirement check {link['requirement']}`; `spotultra data-source` lists the ids"
        )
    config_data = {"name": name or root.name, "workspace": workspace, "source": {"template": template, "params": values}}
    if link:
        config_data["requirement"] = link["requirement"]
        config_data["data_sources"] = link["data_sources"]
    if connection:
        config_data["connection"] = connection
    if chosen:
        config_data["report_template"] = chosen
    if workflow != WORKFLOWS[0]:
        config_data["workflow"] = workflow
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=200, allow_unicode=True))
    loaded = project_spec.load(root)
    table_m = project_spec.resolve_source(loaded)["table_m"].strip()
    lines = [f"wrote {path}", _registered(link, root), f"table_m (what an `m:` table uses to reach a source table):\n{table_m}", _same_named(loaded)]
    lines.append(f"workflow: {loaded.workflow}")
    lines.append("next: `spotultra discover`; it prints the model guide")
    return "\n".join(line for line in lines if line) + "\n"


def _link(reference: str, kind: str) -> dict:
    root = catalog.resolve(None, Path.cwd())
    home = requirement.find(root, reference)
    listed = {r["requirement"]: r for r in requirement.listing(root)}
    sources = [datasource.locate(root, ds).name for ds in requirement.named_sources(home)]
    return {
        "root": root,
        "home": home,
        "requirement": home.name,
        "name": (listed.get(home.name) or {}).get("name"),
        "data_sources": sources,
        "kind": kind,
        "folder": str(root / catalog.PROJECTS_DIR / kind / str(uuid.uuid4())),
    }


def _registered(link: dict | None, root: Path) -> str:
    if not link:
        return ""
    requirement.register_project(link["home"], link["kind"], root.name)
    names = (
        ", ".join(datasource.record(link["root"] / catalog.DATA_SOURCES_DIR / ds).get("name") or ds for ds in link["data_sources"])
        if link["data_sources"]
        else "none"
    )
    return f"requirement: {link['requirement']} ({link['name']}); data sources: {names}; registered in {link['home'] / requirement.PROJECTS_FILE}"


def _model_project(link: dict, model: str) -> str | None:
    for pid in requirement.projects_of(link["home"])[catalog.SEMANTIC_MODELS_DIR]:
        folder = link["root"] / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / pid
        if catalog.deployed_model(folder)[0] == model:
            return pid
    return None


def _chosen_template(reference: str | None) -> str | None:
    if not reference:
        return None
    root = catalog.resolve(None, Path.cwd())
    return catalog.locate_report_template(root, reference).name


def _init_report(
    directory: str, workspace: str, name: str | None, force: bool, model: str, model_workspace: str | None, link: dict | None = None, chosen: str | None = None
) -> str:
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    config_data = {"name": name or root.name, "workspace": workspace, "model": model}
    if chosen:
        config_data["report_template"] = chosen
    if link:
        config_data["requirement"] = link["requirement"]
        model_project = _model_project(link, model)
        if model_project:
            config_data["model_project"] = model_project
    if model_workspace and model_workspace != workspace:
        config_data["model_workspace"] = model_workspace
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=200, allow_unicode=True))
    loaded = project_spec.load(root)
    lines = [
        f"wrote {path}",
        _registered(link, root),
        f"report project: the report is named '{naming.item('report', loaded.dir, loaded.name, loaded.requirement)}' "
        f"and binds to the deployed semantic model '{model}' in workspace "
        f"'{model_workspace or workspace}'; nothing here builds, deploys or refreshes that model",
        f"report template: {catalog.template_record(settings.template_dir(loaded.dir, loaded.requirement, loaded.report_template))['name']}",
        _same_named(loaded),
        "next: `spotultra dictionary` (reads the deployed model into dictionary.md), write report.yaml, `spotultra check`, `spotultra ship`",
    ]
    return "\n".join(line for line in lines if line) + "\n"


def _deployable(project: Project) -> list[tuple[str, str]]:
    if project.report_only:
        return [("Report", naming.item("report", project.dir, project.name, project.requirement))]
    names = dict.fromkeys(
        [
            project.name,
            naming.item("semantic_model", project.dir, project.name, project.requirement),
            naming.item("discovery", project.dir, project.name, project.requirement),
        ]
    )
    return [(item_type, name) for name in names for item_type in ("SemanticModel", "Report")]


def _same_named(project: Project) -> str:
    try:
        workspace = fabric.workspace_id(project.workspace)
        found = [
            (item_type, name, item_id)
            for item_type, name in _deployable(project)
            for item_id in [fabric.find(workspace, item_type, name)]
            if item_id and state.item(project, item_type, name).get("item_id") != item_id
        ]
    except Exception as e:
        return f"could not check the workspace for same-named items: {' '.join(str(e).split())[:200]}"
    if not found:
        return "same-named workspace items: none; `--replace` is not needed"
    listed = ", ".join(f"{item_type} '{name}' (id {item_id})" for item_type, name, item_id in found)
    return (
        f"the workspace already has {listed}; discover and ship refuse to overwrite these; "
        "pass `--replace` to each if overwriting is intended, or change `name`"
    )
