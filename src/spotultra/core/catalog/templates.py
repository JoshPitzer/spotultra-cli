import json
import shutil
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from ... import config
from ...errors import ProjectError
from .. import storage
from . import content, layout, records


def locate_report_template(root: Path, reference: str | None) -> Path:
    reference = (reference or "").strip()
    if not reference:
        return records.report_template_dir(root)
    templates = records.report_templates(root)
    by_id = [t for t in templates if t["report_template"] == reference]
    by_name = [t for t in templates if t["name"].casefold() == reference.casefold()]
    found = by_id or by_name
    if found:
        return records.report_templates_index(root).parent / found[0]["report_template"]
    by_prefix = [t for t in templates if t["report_template"].startswith(reference)]
    if len(by_prefix) == 1:
        return records.report_templates_index(root).parent / by_prefix[0]["report_template"]
    texts = layout.messages("templates")
    if by_prefix:
        several = config.listed(_shown(texts["several_item"], t) for t in by_prefix)
        raise ProjectError(texts["several"].format(reference=reference, templates=several))
    known = config.listed(_shown(texts["known_item"], t) for t in templates) or layout.messages("empty")["none"]
    raise ProjectError(texts["unknown"].format(reference=reference, templates=known))


def _shown(item: str, template: dict) -> str:
    keys = layout.exchange_names()["template_record"]
    return item.format(name=template[keys["name"]], id=template[keys["report_template"]])


@contextmanager
def template_lock(root: Path):
    index = records.report_templates_index(root)
    with storage.lock(index.with_suffix(".lock")):
        for target in storage.pending_directories(index.parent):
            if records.is_uuid(target.name):
                storage.recover_directory(target)
        data = records.index_data(index)
        if "pending_default" in data:
            pending = data.pop("pending_default")
            if not isinstance(pending, str) or not records.is_uuid(pending):
                raise ProjectError(f"{index}: invalid pending default template id")
            target = index.parent / pending
            if target.is_dir():
                data["default"] = records.template_record(target)["report_template"]
            storage.atomic_json(index, data)
        yield


def publish_report_template(source: Path, folder: Path, record: dict, prepare: Callable[[Path], dict] | None = None) -> dict:
    with storage.staged_directory(folder) as staged:
        if source == folder:
            shutil.copytree(source, staged, dirs_exist_ok=True, symlinks=True)
        else:
            for kind in layout.TEMPLATE_FILES:
                path = records.template_path(source / f"{kind}.yaml")
                shutil.copy2(path, staged / path.name)
            (staged / layout.ASSETS_DIR).mkdir()
            for name, data in content.read_assets(source).items():
                (staged / layout.ASSETS_DIR / name).write_bytes(data)
        changes = prepare(staged) if prepare else {}
        example_source = layout.exchange_names()["template_record"]["example_source"]
        if example_source in changes:
            record = {**record, example_source: changes[example_source]}
        elif source != folder and (origin := records.template_record(source).get(example_source)):
            record = {**record, example_source: origin}
        (staged / layout.TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    return {**record, **changes}


def new_report_template(root: Path, name: str | None, source: Path | None = None, default: bool = False, prepare: Callable[[Path], dict] | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ProjectError("name the template: `--name <what the user calls this house style>`")
    if records.is_uuid(name):
        raise ProjectError(f"{name!r} is an id, not a name: a template's name is what the user calls it")
    index = records.report_templates_index(root)
    taken = [t for t in records.report_templates(root) if t["name"].casefold() == name.casefold()]
    if taken:
        raise ProjectError(f"a report template is already called {name!r} ({taken[0]['report_template']}); `spotultra report-template set` changes it")
    source = source or records.report_template_dir(root)
    template_id = str(uuid.uuid4())
    folder = index.parent / template_id
    now = layout.now()
    record = {"report_template": template_id, "name": name, "created_utc": now, "modified_utc": now}
    if default:
        previous = records.index_data(index)
        storage.atomic_json(index, {**previous, "pending_default": template_id})
    try:
        made = publish_report_template(source, folder, record, prepare)
        if default:
            set_default_report_template(root, folder)
    except BaseException:
        if default:
            if folder.is_dir():
                shutil.rmtree(folder)
            storage.atomic_json(index, previous)
        raise
    return {**made, "default": default, "from": source.name}


def update_report_template(folder: Path, prepare: Callable[[Path], dict]) -> dict:
    record = {**records.template_record(folder), "modified_utc": layout.now()}
    return publish_report_template(folder, folder, record, prepare)


def set_default_report_template(root: Path, folder: Path) -> dict:
    index = records.report_templates_index(root)
    storage.atomic_json(index, {"default": folder.name})
    return {"default": folder.name}
