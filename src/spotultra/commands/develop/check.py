import tempfile
from pathlib import Path

from ... import config
from ...core import checks as checks_spec
from ...core import dax, naming, settings, specyaml
from ...core.model.semantic import Model
from ...core.project import CHECKS_FILE, MODEL_FILE, REPORT_FILE, Project
from ...core.report import writer as report_writer
from ...errors import ServiceError, SpecError
from ..shared import session, target
from ..shared.publish import parse_model, report_palette_members


def run(project: Project, work: target.Work, shape: Model | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    model = None
    if project.report_only:
        if not project.path(REPORT_FILE).exists():
            raise SpecError(f"{project.path(REPORT_FILE)} not found: a report project needs report.yaml (see `spotultra guide -p .`)")
        model = shape or work.shape(target.resolve(project))[0]
    else:
        try:
            model, warnings, messages, locations = parse_model(project)
            errors += messages
        except SpecError as e:
            errors += str(e).splitlines()
    result = {"model": model.name if model else None}
    governing = naming.governed(project.dir, project.requirement)
    if model is not None and not project.report_only:
        result.update({"tables": len(model.tables), **model.counts()})
        resolve(model, locations, errors, warnings)
        expected = naming.item("semantic_model", project.dir, project.name, project.requirement)
        if model.name != expected:
            errors.append(naming.mismatch(governing, "semantic_model", project.path(MODEL_FILE), model.name, expected))
    if model is not None and project.path(REPORT_FILE).exists():
        try:
            spec = report_writer.load(project.path(REPORT_FILE))
            expected = naming.item("report", project.dir, project.name, project.requirement)
            if project.report_only and (spec.get("name") or expected) != expected:
                errors.append(naming.mismatch(governing, "report", project.path(REPORT_FILE), str(spec.get("name")), expected))
            template = settings.report_template(project.dir, project.requirement, chosen=project.report_template)
            problems = settings.template_problems(project.dir, project.requirement, project.theme, template, project.report_template)
            errors += problems
            if not problems:
                members = report_palette_members(project, spec, model, template, work, target.resolve(project))
                with tempfile.TemporaryDirectory() as out:
                    built = report_writer.write(
                        spec,
                        model,
                        Path(out),
                        template,
                        config.get("cloud", "powerbi_xmla"),
                        None,
                        project.path(REPORT_FILE),
                        project.theme,
                        palette_members=members,
                    )
                result["report"] = {"pages": built["pages"], "visuals": built["visuals"]}
                warnings += built["warnings"]
        except (SpecError, ServiceError) as e:
            errors += str(e).splitlines()
    if project.path(CHECKS_FILE).exists():
        try:
            loaded, messages = checks_spec.parse(project.path(CHECKS_FILE))
            errors += messages
            if model is not None:
                for i, c in enumerate(loaded):
                    if not isinstance(c, dict) or "name" not in c or ("dax" not in c and "column" not in c):
                        continue
                    where = specyaml.where(project.path(CHECKS_FILE), loaded, i)
                    if "dax" in c:
                        _resolve(model, where, f"check '{c['name']}'", str(c["dax"]), errors, warnings)
                    for key in ("by", "column"):
                        if key in c and (found := checks_spec.field(str(c[key]))):
                            _resolve(model, where, f"check '{c['name']}' {key}", dax.column(*found), errors, warnings)
            result["checks"] = len(loaded)
            if len(loaded) > checks_spec.BUDGET:
                warnings.append(
                    f"checks.yaml holds {len(loaded)} checks and every ship runs all of them; keep the documented control totals, "
                    f"one row-count check per table and the requirement's decisions (about 50)"
                )
        except SpecError as e:
            errors += str(e).splitlines()
    elif project.workflow == "production" and not project.report_only:
        warnings.append("workflow production without checks.yaml: write the documented control totals (`spotultra guide hardening`)")
    if errors:
        raise SpecError("\n".join(dict.fromkeys(errors)))
    result["warnings"] = warnings
    return result


def resolve(model: Model, locations: dict, errors: list[str], warnings: list[str]) -> None:
    for key, owner, expr in _expressions(model):
        _resolve(model, locations.get(key, ""), owner, expr, errors, warnings)


def _expressions(model: Model):
    for t in model.tables:
        for m in t.measures:
            yield ("measure", m.name), f"measure '{m.name}'", m.expr
        for c in t.columns:
            if c.expr:
                yield (t.name, c.name), f"{t.name}[{c.name}]", c.expr


def _resolve(model: Model, where: str, owner: str, expr: str, errors: list[str], warnings: list[str]) -> None:
    prefix = f"{where}: {owner}" if where else owner
    names = [t.name for t in model.tables]
    by_lower = {n.lower(): n for n in names}
    columns = {(t.lower(), c.lower()) for t, c in model.columns()}
    measures = {name.lower(): table.lower() for name, table in model.measures().items()}
    column_names = {c.lower() for _, c in model.columns()}
    try:
        found = dax.references(expr, names)
    except SpecError as e:
        errors.append(f"{prefix}: {e}")
        return
    for name in dax.reserved_variables(expr):
        errors.append(f"{prefix}: VAR {name} is named after a DAX function or reserved word and fails at deploy; rename it (for example _{name})")
    for table_name, name in found["qualified"]:
        key = table_name.lower()
        if key not in by_lower:
            errors.append(f"{prefix}: unknown table '{table_name}' in {table_name}[{name}]")
        elif (key, name.lower()) not in columns and measures.get(name.lower()) != key:
            errors.append(f"{prefix}: unknown column {by_lower[key]}[{name}]")
    strings = {s.lower() for s in found["strings"]}
    for name in found["bare"]:
        if name.lower() not in measures and name.lower() not in column_names and name.lower() not in strings:
            warnings.append(f"{prefix}: [{name}] is not a measure or column in the model")


def register(command) -> None:
    command("check", exchange=True).describe()


def invoke(args):
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args), project.report_only))
