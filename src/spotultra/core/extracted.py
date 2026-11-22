from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .. import config
from ..errors import SpecError
from . import raw, specyaml

EXTRACTED_DIR = "extracted"
ITEM_KEYS = {"id", "text", "sources"}
RESERVED_KEYS = {"kind"}
SOURCE_KEYS = {"sha256", "where"}
MESSAGES_PATH = ("messages", "core", "core.yaml")


def create(home: Path, kinds: Sequence[str]) -> None:
    for kind in kinds:
        folder = home / EXTRACTED_DIR / kind
        folder.mkdir(parents=True)
        (folder / f"{kind}.yaml").write_text("[]\n")


def count(home: Path, kinds: Sequence[str]) -> int:
    return sum(
        len(raw.read_json(home / EXTRACTED_DIR / kind / f"{kind}.json").get("items", []))
        for kind in kinds
        if (home / EXTRACTED_DIR / kind / f"{kind}.json").is_file()
    )


def check(home: Path, kinds: Sequence[str], extra: Callable[[Path, Mapping, str, list[str]], bool] | None = None) -> dict[str, list[dict]]:
    known = raw.hashes(home)
    errors, seen, collected = [], {}, {}
    for kind in kinds:
        folder = home / EXTRACTED_DIR / kind
        items = []
        for path in _files(folder, kind):
            try:
                loaded = specyaml.load(path)
            except SpecError as e:
                errors.append(str(e))
                continue
            if loaded is None:
                continue
            if not isinstance(loaded, Sequence) or isinstance(loaded, str):
                errors.append(f"{path.name}: expected a list of {kind} items")
                continue
            for i, item in enumerate(loaded):
                items += _item(path, loaded, i, item, kind, known, seen, errors, extra)
        collected[kind] = items
    if errors:
        raise SpecError(config.listed(errors))
    return collected


def write(home: Path, collected: dict[str, list[dict]], label: str) -> dict:
    checked = raw.now()
    for kind, items in collected.items():
        (home / EXTRACTED_DIR / kind).mkdir(parents=True, exist_ok=True)
        raw.write_json(home / EXTRACTED_DIR / kind / f"{kind}.json", {"kind": kind, "items": items, "checked_utc": checked})
    return {
        label: home.name,
        "items": {kind: len(items) for kind, items in collected.items()},
        "total": sum(len(v) for v in collected.values()),
        "checked_utc": checked,
    }


def _files(folder: Path, kind: str) -> list[Path]:
    if not folder.is_dir():
        return []
    primary = folder / f"{kind}.yaml"
    return ([primary] if primary.is_file() else []) + sorted(p for p in folder.glob("*.yaml") if p != primary)


def _item(path: Path, parent, index: int, item, kind: str, known: set[str], seen: dict, errors: list[str], extra) -> list[dict]:
    where = specyaml.where(path, parent, index)
    if not isinstance(item, Mapping):
        errors.append(f"{where}: each {kind} item is a mapping with id, text and sources")
        return []
    ok = True
    for key in ("id", "text"):
        value = item.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{specyaml.where(path, item, key) if key in item else where}: {kind} item needs a non-empty `{key}`")
            ok = False
    item_id = item.get("id")
    if isinstance(item_id, str) and item_id in seen:
        errors.append(f"{specyaml.where(path, item, 'id')}: id {item_id!r} is already used in {seen[item_id]}")
        ok = False
    elif isinstance(item_id, str):
        seen[item_id] = where
    for key in RESERVED_KEYS & set(item):
        errors.append(f"{specyaml.where(path, item, key)}: `{key}` is reserved (the item's kind is {kind}); use another key")
        ok = False
    if extra is not None and not extra(path, item, kind, errors):
        ok = False
    sources = item.get("sources")
    if not isinstance(sources, Sequence) or isinstance(sources, str) or not sources:
        errors.append(
            f"{specyaml.where(path, item, 'sources') if 'sources' in item else where}: "
            f"{kind} item {item_id!r} needs `sources`, a list of the raw items it came from"
        )
        ok = False
    else:
        for j, source in enumerate(sources):
            if not isinstance(source, Mapping) or not isinstance(source.get("sha256"), str):
                errors.append(f"{specyaml.where(path, sources, j)}: each source is a mapping with `sha256` (and optionally `where`)")
                ok = False
            elif not any(h == source["sha256"] or h.startswith(source["sha256"]) for h in known):
                errors.append(f"{specyaml.where(path, source, 'sha256')}: sha256 {source['sha256'][:12]}… is not in {raw.RAW_DIR}/{raw.MANIFEST_FILE}")
                ok = False
            elif unknown := sorted(set(source) - SOURCE_KEYS):
                errors.append(_texts()["unknown_source_keys"].format(where=specyaml.where(path, sources, j), keys=config.listed(map(str, unknown))))
                ok = False
    if not ok:
        return []
    return [
        {
            "id": item_id,
            "kind": kind,
            "text": item["text"],
            "sources": [plain(s) for s in sources],
            **{k: plain(v) for k, v in item.items() if k not in ITEM_KEYS},
        }
    ]


def plain(value):
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [plain(v) for v in value]
    return value


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["extracted"]
