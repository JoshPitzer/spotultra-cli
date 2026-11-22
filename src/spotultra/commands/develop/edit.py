import re
from pathlib import Path

import yaml

from ...core import settings, specyaml
from ...core.model import edit as editor
from ...core.model import spec as model_spec
from ...core.model.editing import yaml_text as edit_yaml_text
from ...core.project import MODEL_FILE, Project
from ...errors import ProjectError, SpecError
from ..shared import publish, session, target
from . import check

FORMS = editor.FORMS
HEADER = "# maintained by `spotultra edit -p <folder> -f edits.yaml`: change it with edit operations, do not retype it"
_LOCATION = re.compile(r"^\S+?:\d+:\d+: ")


def run(project: Project, file: str | None = None, op: str | None = None, as_json: bool = False):
    target.refuse_model_commands(project, "edit")
    operations = _operations(file, op)
    path = project.path(MODEL_FILE)
    if not path.exists():
        raise ProjectError(f"{path} not found: write it by hand, then edit it")
    before = path.read_text()
    loaded = edit_yaml_text.plain(specyaml.load(path, before))
    edited, changes = editor.apply(loaded, operations)
    text = edit_yaml_text.text(edited, _head(before))
    errors, warnings = _errors(project, path, text)
    if errors:
        found = _blamed(project, path, before, loaded, operations, errors)
        failure = SpecError("\n".join([*found, f"{path} not written"]))
        failure.partial = {"path": str(path), "changes": changes, "errors": found, "written": False}
        raise failure
    path.write_text(text)
    result = {"path": str(path), "changes": changes, "errors": [], "warnings": warnings, "written": True, "check": _check(project)}
    if as_json:
        return result
    return "\n".join([*changes, f"wrote {path}", *(f"warning: {w}" for w in warnings), f"check: {result['check']}"])


def _operations(file: str | None, op: str | None) -> list:
    if bool(file) == bool(op):
        raise ProjectError("give -f <edits.yaml> or --op '<one operation>', not both")
    if file:
        path = Path(file).expanduser()
        if not path.is_file():
            raise ProjectError(f"edits file not found: {file}")
        text, name = path.read_text(), file
    else:
        text, name = op, "--op"
    try:
        found = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise SpecError(f"{name}: invalid YAML: {e}") from None
    return [found] if isinstance(found, dict) else found


def _head(before: str) -> list[str]:
    lead = []
    for line in before.splitlines():
        if not line.startswith("#"):
            break
        lead.append(line)
    return [HEADER, *(line for line in lead if line != HEADER)]


def _errors(project: Project, path: Path, text: str) -> tuple[list[str], list[str]]:
    try:
        model, warnings, messages, locations = model_spec.parse(
            path, publish.model_source(project), text, settings.rules(project.dir, project.requirement, project.report_template)
        )
    except SpecError as e:
        return [_LOCATION.sub("", m) for m in str(e).splitlines()], []
    if not messages:
        check.resolve(model, locations, messages, warnings)
    return list(dict.fromkeys(_LOCATION.sub("", m) for m in messages)), warnings


def _blamed(project: Project, path: Path, before: str, loaded: dict, operations: list, errors: list[str]) -> list[str]:
    head = _head(before)
    found = [set(_errors(project, path, edit_yaml_text.text(editor.apply(loaded, operations[:k])[0], head))[0]) if k else set() for k in range(len(operations))]
    found[0] = set(_errors(project, path, before)[0])
    found.append(set(errors))
    out = []
    for e in errors:
        k = len(found) - 1
        while k > 0 and e in found[k - 1]:
            k -= 1
        out.append(f"operation {k} ({next(iter(operations[k - 1]))}): {e}" if k else f"before the edit: {e}")
    return out


def _check(project: Project) -> str:
    try:
        check.run(project, None)
    except SpecError as e:
        lines = str(e).splitlines()
        return f"{len(lines)} errors outside model.yaml; fix them:\n" + "\n".join(f"  {line}" for line in lines)
    return "ok"


def register(command) -> None:
    c = command("edit")
    c.arg("-f", "--file")
    c.arg("--op")
    c.describe([f"  {k}: {v}" for k, v in FORMS.items()])


def invoke(args):
    return run(session.open_project(args.project), args.file, args.op, args.json)
