import json
import shutil
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from ... import config, datafiles
from ...errors import ProjectError
from .. import storage
from . import content, layout, records


def locate_report_template(root: Path, reference: str | None) -> Path:
    reference = (reference or "").strip()
    if not reference:
        return records.report_template_dir(root)
    templates = records.report_templates(root)
    keys = layout.exchange_names()["template_record"]
    by_id = [t for t in templates if t[keys["report_template"]] == reference]
    by_name = [t for t in templates if t[keys["name"]].casefold() == reference.casefold()]
    found = by_id or by_name
    if found:
        return records.report_templates_index(root).parent / found[0][keys["report_template"]]
    by_prefix = [t for t in templates if t[keys["report_template"]].startswith(reference)]
    if len(by_prefix) == 1:
        return records.report_templates_index(root).parent / by_prefix[0][keys["report_template"]]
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
    names = layout.exchange_names()
    keys = names["template_index"]
    with storage.lock(index.with_suffix(config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"])):
        for target in storage.pending_directories(index.parent):
            if records.is_uuid(target.name):
                storage.recover_directory(target)
        data = records.index_data(index)
        if keys["pending_default"] in data:
            pending = data.pop(keys["pending_default"])
            if not isinstance(pending, str) or not records.is_uuid(pending):
                raise ProjectError(layout.messages("templates")["pending_default"].format(index=index))
            target = index.parent / pending
            if target.is_dir():
                data[keys["default"]] = records.template_record(target)[names["template_record"]["report_template"]]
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
        (staged / layout.TEMPLATE_RECORD).write_text(json.dumps(record, indent=layout.json_indent()) + "\n")
    return {**record, **changes}


def new_report_template(root: Path, name: str | None, source: Path | None = None, default: bool = False, prepare: Callable[[Path], dict] | None = None) -> dict:
    name = (name or "").strip()
    texts = layout.messages("templates")
    if not name:
        raise ProjectError(texts["unnamed"])
    if records.is_uuid(name):
        raise ProjectError(texts["id_as_name"].format(name=name))
    names = layout.exchange_names()
    keys = names["template_record"]
    index = records.report_templates_index(root)
    taken = [t for t in records.report_templates(root) if t[keys["name"]].casefold() == name.casefold()]
    if taken:
        raise ProjectError(texts["taken"].format(name=name, id=taken[0][keys["report_template"]]))
    source = source or records.report_template_dir(root)
    template_id = str(uuid.uuid4())
    folder = index.parent / template_id
    now = config.now()
    record = {keys["report_template"]: template_id, keys["name"]: name, keys["created_utc"]: now, keys["modified_utc"]: now}
    if default:
        previous = records.index_data(index)
        storage.atomic_json(index, {**previous, names["template_index"]["pending_default"]: template_id})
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
    shown = names["template_result"]
    return {**made, shown["default"]: default, shown["from"]: source.name}


def update_report_template(folder: Path, prepare: Callable[[Path], dict]) -> dict:
    record = {**records.template_record(folder), layout.exchange_names()["template_record"]["modified_utc"]: config.now()}
    return publish_report_template(folder, folder, record, prepare)


def set_default_report_template(root: Path, folder: Path) -> dict:
    index = records.report_templates_index(root)
    names = layout.exchange_names()
    storage.atomic_json(index, {names["template_index"]["default"]: folder.name})
    return {names["template_result"]["default"]: folder.name}
