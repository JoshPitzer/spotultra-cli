import tempfile
from pathlib import Path

from ... import config, datafiles
from ...core import checks as checks_spec
from ...core import dax, naming, settings, specyaml
from ...core.catalog.layout import MODEL_KIND, REPORT_KIND
from ...core.model.semantic import Model
from ...core.project import CHECKS_FILE, MODEL_FILE, REPORT_FILE, WORKFLOWS, Project
from ...core.report import writer as report_writer
from ...errors import ServiceError, SpecError
from ...exchange import layout
from ..shared import target
from ..shared.publish.loading import model_name, parse_model
from ..shared.publish.member_palette import report_palette_members
from ..shared.session import command_run, opening


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["check"]


def run(project: Project, work: target.Work, shape: Model | None = None) -> dict:
    texts, keys = _texts(), layout.names()["result"]
    errors: list[str] = []
    warnings: list[str] = []
    model = None
    if project.report_only:
        if not project.path(REPORT_FILE).exists():
            raise SpecError(texts["report_missing"].format(path=project.path(REPORT_FILE)))
        model = shape or work.shape(target.resolve(project))[0]
    else:
        try:
            model, warnings, messages, locations = parse_model(project)
            errors += messages
        except SpecError as e:
            errors += str(e).splitlines()
    result = {keys["model"]: model.name if model else None}
    governing = naming.governed(project.dir, project.requirement)
    if model is not None and not project.report_only:
        result.update({keys["tables"]: len(model.tables), **model.counts()})
        resolve(model, locations, errors, warnings)
        expected = model_name(project)
        if model.name != expected:
            errors.append(naming.mismatch(governing, MODEL_KIND, project.path(MODEL_FILE), model.name, expected))
    errors, warnings = _check_report(project, work, model, governing, result, keys, errors, warnings)
    errors = _check_checks(project, model, texts, result, keys, errors, warnings)
    if errors:
        raise SpecError("\n".join(dict.fromkeys(errors)))
    result[keys["warnings"]] = warnings
    return result


def _check_report(project, work, model, governing, result, keys, errors, warnings) -> tuple[list[str], list[str]]:
    if model is not None and project.path(REPORT_FILE).exists():
        try:
            spec = report_writer.load(project.path(REPORT_FILE))
            report_name = config.data(*datafiles.PROJECT_SPEC_KEYS)[REPORT_FILE]["name"]
            expected = naming.item(REPORT_KIND, project.dir, project.name, project.requirement)
            if project.report_only and (spec.get(report_name) or expected) != expected:
                errors.append(naming.mismatch(governing, REPORT_KIND, project.path(REPORT_FILE), str(spec.get(report_name)), expected))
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
                result[keys["report"]] = {keys["pages"]: built["pages"], keys["visuals"]: built["visuals"]}
                warnings += built["warnings"]
        except (SpecError, ServiceError) as e:
            errors += str(e).splitlines()
    return errors, warnings


def _check_checks(project, model, texts, result, keys, errors, warnings) -> list[str]:
    if project.path(CHECKS_FILE).exists():
        try:
            loaded, messages = checks_spec.parse(project.path(CHECKS_FILE))
            errors += messages
            if model is not None:
                check_keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[CHECKS_FILE]
                name_key, dax_key, column_key = check_keys["name"], check_keys["dax"], check_keys["column"]
                for i, c in enumerate(loaded):
                    if not isinstance(c, dict) or name_key not in c or (dax_key not in c and column_key not in c):
                        continue
                    where = specyaml.where(project.path(CHECKS_FILE), loaded, i)
                    if dax_key in c:
                        _resolve(model, where, texts["check_owner"].format(name=c[name_key]), str(c[dax_key]), errors, warnings)
                    for key in (check_keys["by"], column_key):
                        if key in c and (found := checks_spec.field(str(c[key]))):
                            _resolve(model, where, texts["field_owner"].format(name=c[name_key], key=key), dax.column(*found), errors, warnings)
            result[keys["checks"]] = len(loaded)
            if len(loaded) > checks_spec.BUDGET:
                warnings.append(texts["budget"].format(count=len(loaded)))
        except SpecError as e:
            errors += str(e).splitlines()
    elif project.workflow == WORKFLOWS[1] and not project.report_only:
        warnings.append(texts["no_checks"])
    return errors


def resolve(model: Model, locations: dict, errors: list[str], warnings: list[str]) -> None:
    for key, owner, expr, rows in _expressions(model):
        _resolve(model, locations.get(key, ""), owner, expr, errors, warnings, rows)


def _expressions(model: Model):
    texts = _texts()
    for t in model.tables:
        if t.dax:
            yield ("table", t.name), texts["table_owner"].format(name=t.name), t.dax, True
        for m in t.measures:
            yield ("measure", m.name), texts["measure_owner"].format(name=m.name), m.expr, False
        for c in t.columns:
            if c.expr:
                yield (t.name, c.name), config.data(*datafiles.LANGUAGES_DAX)["references"]["member"].format(table=t.name, column=c.name), c.expr, True


def _resolve(model: Model, where: str, owner: str, expr: str, errors: list[str], warnings: list[str], rows: bool = True) -> None:
    texts = _texts()
    prefix = texts["located"].format(where=where, owner=owner) if where else owner
    names = [t.name for t in model.tables]
    by_lower = {n.lower(): n for n in names}
    columns = {(t.lower(), c.lower()) for t, c in model.columns()}
    measures = {name.lower(): table.lower() for name, table in model.measures().items()}
    column_names = {c.lower() for _, c in model.columns()}
    try:
        found = dax.references(expr, names)
    except SpecError as e:
        errors.append(texts["unparsed"].format(prefix=prefix, error=e))
        return
    for name in dax.reserved_variables(expr):
        errors.append(texts["reserved_variable"].format(prefix=prefix, name=name))
    for table_name, name in found["qualified"]:
        key = table_name.lower()
        if key not in by_lower:
            errors.append(texts["unknown_table"].format(prefix=prefix, table=table_name, name=name))
        elif (key, name.lower()) not in columns and measures.get(name.lower()) != key:
            errors.append(texts["unknown_column"].format(prefix=prefix, table=by_lower[key], name=name))
    for table_name, name in [] if rows else found["unwrapped"]:
        if (table_name.lower(), name.lower()) in columns and measures.get(name.lower()) != table_name.lower():
            errors.append(texts["no_row_context"].format(prefix=prefix, table=by_lower[table_name.lower()], name=name))
    strings = {s.lower() for s in found["strings"]}
    for name in found["bare"]:
        if found["constructed"] and dax.constructed_column(name):
            continue
        if name.lower() not in measures and name.lower() not in column_names and name.lower() not in strings:
            warnings.append(texts["unknown_reference"].format(prefix=prefix, name=name))


def register(command) -> None:
    command("check", exchange=True).describe()


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only))
