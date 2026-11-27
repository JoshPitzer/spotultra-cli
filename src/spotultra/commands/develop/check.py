import tempfile
from pathlib import Path

from ... import config, datafiles
from ...core import checks as checks_spec
from ...core import dax, naming, settings, specyaml
from ...core.catalog import naming as catalog_naming
from ...core.catalog.layout import MODEL_KIND, REPORT_KIND
from ...core.model import references
from ...core.model.semantic import Model
from ...core.project import CHECKS_FILE, MODEL_FILE, REPORT_FILE, WORKFLOWS, Project
from ...core.report import writer as report_writer
from ...errors import ServiceError, SpecError
from ...exchange import layout
from ..shared import catalog_context, target
from ..shared.publish.loading import parse_model
from ..shared.publish.member_palette import report_palette_members
from ..shared.session import command_run, opening


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["check"]


def run(project: Project, work: target.Work, shape: Model | None = None) -> dict:
    texts, keys = _texts(), layout.names()["result"]
    errors: list[str] = []
    warnings: list[str] = []
    governing = catalog_context.root(project)
    patterns = catalog_naming.naming(governing)
    model = None
    if project.report_only:
        if not project.path(REPORT_FILE).exists():
            raise SpecError(texts["report_missing"].format(path=project.path(REPORT_FILE)))
        model = shape or work.shape(target.resolve(project))[0]
    else:
        try:
            expected = naming.render(patterns, MODEL_KIND, project.name, project.requirement)
            model, warnings, messages, locations = parse_model(project, expected)
            errors += messages
        except SpecError as e:
            errors += str(e).splitlines()
    result = {keys["model"]: model.name if model else None}
    if model is not None and not project.report_only:
        result.update({keys["tables"]: len(model.tables), **model.counts()})
        references.resolve(model, locations, errors, warnings)
        if model.name != expected:
            errors.append(naming.mismatch(patterns, catalog_naming.naming_path(governing), MODEL_KIND, project.path(MODEL_FILE), model.name, expected))
    errors, warnings = _check_report(project, work, model, governing, patterns, result, keys, errors, warnings)
    errors = _check_checks(project, model, texts, result, keys, errors, warnings)
    if errors:
        raise SpecError("\n".join(dict.fromkeys(errors)))
    result[keys["warnings"]] = warnings
    return result


def _check_report(project, work, model, governing, patterns, result, keys, errors, warnings) -> tuple[list[str], list[str]]:
    if model is not None and project.path(REPORT_FILE).exists():
        try:
            spec = report_writer.load(project.path(REPORT_FILE))
            report_name = config.data(*datafiles.PROJECT_SPEC_KEYS)[REPORT_FILE]["name"]
            expected = naming.render(patterns, REPORT_KIND, project.name, project.requirement)
            if project.report_only and (spec.get(report_name) or expected) != expected:
                errors.append(
                    naming.mismatch(
                        patterns, catalog_naming.naming_path(governing), REPORT_KIND, project.path(REPORT_FILE), str(spec.get(report_name)), expected
                    )
                )
            folder = settings.template_dir(governing, project.report_template)
            template = settings.report_template_in(folder)
            problems = settings.problems_in(folder, template, project.theme)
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
                        references.expression(model, where, texts["check_owner"].format(name=c[name_key]), str(c[dax_key]), errors, warnings)
                    for key in (check_keys["by"], column_key):
                        if key in c and (found := checks_spec.field(str(c[key]))):
                            references.expression(model, where, texts["field_owner"].format(name=c[name_key], key=key), dax.column(*found), errors, warnings)
            result[keys["checks"]] = len(loaded)
            if len(loaded) > checks_spec.BUDGET:
                warnings.append(texts["budget"].format(count=len(loaded)))
        except SpecError as e:
            errors += str(e).splitlines()
    elif project.workflow == WORKFLOWS[1] and not project.report_only:
        warnings.append(texts["no_checks"])
    return errors


def register(command) -> None:
    command("check", exchange=True).describe()


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only))
