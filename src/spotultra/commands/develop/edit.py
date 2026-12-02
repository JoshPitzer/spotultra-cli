import re
from pathlib import Path

import yaml

from ... import config, datafiles, textfiles, yamltext
from ...core import settings, specyaml
from ...core.model import edit as editor
from ...core.model import references
from ...core.model import spec as model_spec
from ...core.model.editing import yaml_text as edit_yaml_text
from ...core.project import MODEL_FILE, Project
from ...errors import ProjectError, SpecError
from ...exchange import instructions, layout
from ..shared import catalog_context, target
from ..shared.publish import loading, navigation
from ..shared.session import opening
from . import check

FORMS = editor.FORMS


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["edit"]


def _location() -> re.Pattern:
    return re.compile(_texts()["location"])


def run(project: Project, file: str | None = None, op: str | None = None, as_json: bool = False):
    texts, keys = _texts(), layout.names()["result"]
    target.refuse_model_commands(project, "edit")
    operations = _operations(file, op)
    path = project.path(MODEL_FILE)
    if not path.exists():
        raise ProjectError(texts["not_found"].format(path=path))
    before = textfiles.read(path)
    loaded = edit_yaml_text.plain(specyaml.load(path, before))
    edited, changes = editor.apply(loaded, operations)
    text = edit_yaml_text.text(edited, _head(before))
    errors, warnings = _errors(project, path, text)
    if errors:
        found = _blamed(project, path, before, loaded, operations, errors)
        failure = SpecError("\n".join([*found, texts["not_written"].format(path=path)]))
        failure.partial = {keys["path"]: str(path), keys["changes"]: changes, keys["errors"]: found, keys["written"]: False}
        raise failure
    textfiles.write(path, text)
    result = {
        keys["path"]: str(path),
        keys["changes"]: changes,
        keys["errors"]: [],
        keys["warnings"]: warnings,
        keys["written"]: True,
        keys["check"]: _check(project),
    }
    if as_json:
        return result
    return "\n".join(
        [
            *changes,
            layout.texts()["init"]["wrote"].format(path=path),
            *(texts["warning"].format(warning=w) for w in warnings),
            texts["check"].format(check=result[keys["check"]]),
        ]
    )


def _operations(file: str | None, op: str | None) -> list:
    texts = _texts()
    if bool(file) == bool(op):
        raise ProjectError(texts["file_or_op"])
    if file:
        path = Path(file).expanduser()
        if not path.is_file():
            raise ProjectError(texts["no_edits_file"].format(file=file))
        text, name = textfiles.read(path), file
    else:
        text, name = op, instructions.option("op")
    try:
        found = yamltext.load(text)
    except yaml.YAMLError as e:
        raise SpecError(config.data(*datafiles.MESSAGES_COMMON)["files"]["invalid_yaml"].format(path=name, error=e)) from None
    return [found] if isinstance(found, dict) else found


def _head(before: str) -> list[str]:
    header = _texts()["header"]
    lead = []
    for line in before.splitlines():
        if not line.startswith("#"):
            break
        lead.append(line)
    return [header, *(line for line in lead if line != header)]


def _errors(project: Project, path: Path, text: str) -> tuple[list[str], list[str]]:
    location = _location()
    try:
        model, warnings, messages, locations = model_spec.parse(
            path, navigation.model_source(project), text, settings.rules(catalog_context.root(project), project.report_template), loading.model_name(project)
        )
    except SpecError as e:
        return [location.sub("", m) for m in str(e).splitlines()], []
    if not messages:
        references.resolve(model, locations, messages, warnings)
    return list(dict.fromkeys(location.sub("", m) for m in messages)), warnings


def _blamed(project: Project, path: Path, before: str, loaded: dict, operations: list, errors: list[str]) -> list[str]:
    texts = _texts()
    head = _head(before)
    found = [set(_errors(project, path, edit_yaml_text.text(editor.apply(loaded, operations[:k])[0], head))[0]) if k else set() for k in range(len(operations))]
    found[0] = set(_errors(project, path, before)[0])
    found.append(set(errors))
    out = []
    for e in errors:
        k = len(found) - 1
        while k > 0 and e in found[k - 1]:
            k -= 1
        out.append(texts["operation"].format(number=k, operation=next(iter(operations[k - 1])), error=e) if k else texts["before_edit"].format(error=e))
    return out


def _check(project: Project) -> str:
    texts = _texts()
    try:
        check.run(project, None)
    except SpecError as e:
        lines = str(e).splitlines()
        return texts["outside"].format(count=len(lines), lines="\n".join(texts["outside_line"].format(line=line) for line in lines))
    return layout.names()["check_status"]["ok"]


def register(command) -> None:
    c = command("edit")
    c.arg(*layout.texts()["options"]["file"])
    c.arg(instructions.option("op"))
    form_line = config.data(*datafiles.HELP_COMMANDS_EDIT)["form_line"]
    c.describe([form_line.format(name=k, form=v) for k, v in FORMS.items()])


def invoke(args):
    return run(opening.open_project(args.project), getattr(args, instructions.dest("file")), getattr(args, instructions.dest("op")), args.json)
