from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .. import config
from ..errors import SpecError
from . import raw, specyaml

LAYOUT_PATH = ("exchange", "layout.yaml")
MESSAGES_PATH = ("messages", "core", "core.yaml")
EXTRACTED_DIR = config.data(*LAYOUT_PATH)["catalog_files"]["extracted"]


def create(home: Path, kinds: Sequence[str]) -> None:
    files = _files()
    for kind in kinds:
        folder = home / EXTRACTED_DIR / kind
        folder.mkdir(parents=True)
        (folder / files["extracted_items"].format(kind=kind)).write_text(files["extracted_empty"])


def count(home: Path, kinds: Sequence[str]) -> int:
    record, items = _files()["extracted_record"], _record()["items"]
    return sum(
        len(raw.read_json(home / EXTRACTED_DIR / kind / record.format(kind=kind)).get(items, []))
        for kind in kinds
        if (home / EXTRACTED_DIR / kind / record.format(kind=kind)).is_file()
    )


def check(home: Path, kinds: Sequence[str], extra: Callable[[Path, Mapping, str, list[str]], bool] | None = None) -> dict[str, list[dict]]:
    known = raw.hashes(home)
    errors, seen, collected = [], {}, {}
    for kind in kinds:
        folder = home / EXTRACTED_DIR / kind
        items = []
        for path in _files_of(folder, kind):
            try:
                loaded = specyaml.load(path)
            except SpecError as e:
                errors.append(str(e))
                continue
            if loaded is None:
                continue
            if not isinstance(loaded, Sequence) or isinstance(loaded, str):
                errors.append(_texts()["not_list"].format(name=path.name, kind=kind))
                continue
            for i, item in enumerate(loaded):
                items += _item(path, loaded, i, item, kind, known, seen, errors, extra)
        collected[kind] = items
    if errors:
        raise SpecError(config.listed(errors))
    return collected


def write(home: Path, collected: dict[str, list[dict]], label: str) -> dict:
    checked = config.now()
    record, keys, result = _files()["extracted_record"], _record(), config.data(*LAYOUT_PATH)["extracted_result"]
    for kind, items in collected.items():
        (home / EXTRACTED_DIR / kind).mkdir(parents=True, exist_ok=True)
        raw.write_json(home / EXTRACTED_DIR / kind / record.format(kind=kind), {keys["kind"]: kind, keys["items"]: items, keys["checked_utc"]: checked})
    return {
        label: home.name,
        result["items"]: {kind: len(items) for kind, items in collected.items()},
        result["total"]: sum(len(v) for v in collected.values()),
        result["checked_utc"]: checked,
    }


def _files_of(folder: Path, kind: str) -> list[Path]:
    if not folder.is_dir():
        return []
    files = _files()
    primary = folder / files["extracted_items"].format(kind=kind)
    return ([primary] if primary.is_file() else []) + sorted(p for p in folder.glob(files["extracted_glob"]) if p != primary)


def _item(path: Path, parent, index: int, item, kind: str, known: set[str], seen: dict, errors: list[str], extra) -> list[dict]:
    where = specyaml.where(path, parent, index)
    texts, keys = _texts(), _item_keys()
    if not isinstance(item, Mapping):
        errors.append(texts["not_mapping"].format(where=where, kind=kind))
        return []
    ok = True
    for key in (keys["id"], keys["text"]):
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(texts["needs_value"].format(where=specyaml.where(path, item, key) if key in item else where, kind=kind, key=key))
            ok = False
    item_id = item.get(keys["id"])
    if isinstance(item_id, str) and item_id in seen:
        errors.append(texts["duplicate_id"].format(where=specyaml.where(path, item, keys["id"]), id=item_id, first=seen[item_id]))
        ok = False
    elif isinstance(item_id, str):
        seen[item_id] = where
    for key in {keys["kind"]} & set(item):
        errors.append(texts["reserved"].format(where=specyaml.where(path, item, key), key=key, kind=kind))
        ok = False
    if extra is not None and not extra(path, item, kind, errors):
        ok = False
    sources = item.get(keys["sources"])
    if not isinstance(sources, Sequence) or isinstance(sources, str) or not sources:
        located = specyaml.where(path, item, keys["sources"]) if keys["sources"] in item else where
        errors.append(texts["needs_sources"].format(where=located, kind=kind, id=item_id))
        ok = False
    else:
        for j, source in enumerate(sources):
            if not isinstance(source, Mapping) or not isinstance(source.get(keys["sha256"]), str):
                errors.append(texts["source_mapping"].format(where=specyaml.where(path, sources, j)))
                ok = False
            elif not any(h == source[keys["sha256"]] or h.startswith(source[keys["sha256"]]) for h in known):
                located = specyaml.where(path, source, keys["sha256"])
                errors.append(texts["unknown_sha"].format(where=located, sha=source[keys["sha256"]], raw=raw.RAW_DIR, manifest=raw.MANIFEST_FILE))
                ok = False
            elif unknown := sorted(set(source) - {keys["sha256"], keys["where"]}):
                errors.append(texts["unknown_source_keys"].format(where=specyaml.where(path, sources, j), keys=config.listed(map(str, unknown))))
                ok = False
    if not ok:
        return []
    listed = {keys["id"], keys["text"], keys["sources"]}
    return [
        {
            keys["id"]: item_id,
            keys["kind"]: kind,
            keys["text"]: item[keys["text"]],
            keys["sources"]: [plain(s) for s in sources],
            **{k: plain(v) for k, v in item.items() if k not in listed},
        }
    ]


def plain(value):
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [plain(v) for v in value]
    return value


def _item_keys() -> dict:
    return config.data(*LAYOUT_PATH)["extracted_item"]


def _record() -> dict:
    return config.data(*LAYOUT_PATH)["extracted_record"]


def _files() -> dict:
    return config.data(*LAYOUT_PATH)["catalog_files"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["extracted"]
