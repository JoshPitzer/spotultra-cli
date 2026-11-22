from collections import Counter

from ... import config
from .. import library
from ..model.semantic import Column, Model, Table

MESSAGES_PATH = ("messages", "core", "discovery.yaml")
COLUMNS = ("kind", "name", "path", "extension", "leaf", "depth")


def settings() -> dict:
    return library.probe()


def model(name: str, expressions: dict) -> Model:
    table = Table(
        settings()["table"],
        settings()["walker_m"].strip(),
        [Column("kind"), Column("name"), Column("path"), Column("extension"), Column("leaf", "boolean"), Column("depth", "int64")],
    )
    return Model(name, [table], dict(expressions))


def summarize(rows: list[dict]) -> dict:
    conf = settings()
    known, marker = conf.get("formats") or {}, conf.get("delta_marker") or "_delta_log"
    entries = [{k: r.get(k) for k in COLUMNS} for r in rows if r.get("name") is not None]
    by_parent: dict[str, list[dict]] = {}
    for e in entries:
        parent = str(e["path"] or "").rsplit("/", 1)[0] if "/" in str(e["path"] or "") else ""
        by_parent.setdefault(parent, []).append(e)
    datasets = []
    for e in entries:
        kind = str(e["kind"] or "").lower()
        if str(e["name"]) == marker:
            continue
        if kind in known and kind in ("table", "view"):
            datasets.append({"name": e["name"], "path": e["path"], "format": known[kind], "kind": kind})
        elif kind == "folder":
            children = by_parent.get(str(e["path"]), [])
            if any(str(c["name"]) == marker for c in children):
                datasets.append({"name": e["name"], "path": e["path"], "format": "delta", "kind": "folder"})
            else:
                found = Counter(known[str(c["extension"]).lower()] for c in children if c["kind"] == "file" and str(c["extension"]).lower() in known)
                if found:
                    datasets.append({"name": e["name"], "path": e["path"], "format": found.most_common(1)[0][0], "kind": "folder"})
    counts = Counter(d["format"] for d in datasets)
    dominant = counts.most_common(1)[0][0] if counts else None
    return {"entries": len(entries), "datasets": datasets, "formats": dict(counts), "format": dominant, "mixed": len(counts) > 1}


def choose_template(connection_type: str | None, summary: dict) -> tuple[str | None, str]:
    wanted = (connection_type or "").lower()
    fmt = summary.get("format")
    candidates = {name: t for name, t in library.sources().items() if ((t.get("connection") or {}).get("type") or "").lower() == wanted}
    if not candidates:
        return None, f"no source template binds to connection type {connection_type!r}; add one under data/library/sources"
    if not fmt:
        return None, f"the probe found nothing it recognises at this connection ({summary.get('entries', 0)} entries); pass --template explicitly"
    matching = [name for name, t in candidates.items() if (t.get("connection") or {}).get("format") == fmt]
    if len(matching) == 1:
        others = (
            config.data(*MESSAGES_PATH)["probe"]["others"].format(formats=config.listed(f for f in summary.get("formats", {}) if f != fmt))
            if summary.get("mixed")
            else ""
        )
        return matching[0], f"{fmt} found: template {matching[0]}{others}"
    if not matching:
        return None, config.data(*MESSAGES_PATH)["probe"]["no_reader"].format(format=fmt, type=connection_type, templates=config.listed(candidates))
    return None, config.data(*MESSAGES_PATH)["probe"]["several"].format(format=fmt, type=connection_type, templates=config.listed(matching))
