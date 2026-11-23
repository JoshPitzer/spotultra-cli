from collections import Counter

from ... import config
from .. import library
from ..model.semantic import Column, Model, Table

MESSAGES_PATH = ("messages", "core", "discovery.yaml")


def settings() -> dict:
    return library.probe()


def model(name: str, expressions: dict) -> Model:
    conf = settings()
    table = Table(conf["table"], conf["walker_m"].strip(), [Column(conf["columns"][k], t) for k, t in conf["column_types"].items()])
    return Model(name, [table], dict(expressions))


def summarize(rows: list[dict]) -> dict:
    conf = settings()
    known, marker, kinds = conf.get("formats") or {}, conf["delta_marker"], conf["kinds"]
    kind_column, name, path, extension = (conf["columns"][k] for k in ("kind", "name", "path", "extension"))
    record, dataset = library.exchange_names()["connection_record"], library.exchange_names()["probe_dataset"]
    entries = [{k: r.get(k) for k in conf["columns"].values()} for r in rows if r.get(name) is not None]
    by_parent: dict[str, list[dict]] = {}
    for e in entries:
        parent = str(e[path] or "").rsplit("/", 1)[0] if "/" in str(e[path] or "") else ""
        by_parent.setdefault(parent, []).append(e)
    datasets = []
    for e in entries:
        kind = str(e[kind_column] or "").lower()
        if str(e[name]) == marker:
            continue
        if kind in known and kind in conf["dataset_kinds"]:
            datasets.append({dataset["name"]: e[name], dataset["path"]: e[path], dataset["format"]: known[kind], dataset["kind"]: kind})
        elif kind == kinds["folder"]:
            children = by_parent.get(str(e[path]), [])
            if any(str(c[name]) == marker for c in children):
                datasets.append({dataset["name"]: e[name], dataset["path"]: e[path], dataset["format"]: conf["delta_format"], dataset["kind"]: kinds["folder"]})
            else:
                found = Counter(known[str(c[extension]).lower()] for c in children if c[kind_column] == kinds["file"] and str(c[extension]).lower() in known)
                if found:
                    datasets.append(
                        {dataset["name"]: e[name], dataset["path"]: e[path], dataset["format"]: found.most_common(1)[0][0], dataset["kind"]: kinds["folder"]}
                    )
    counts = Counter(d[dataset["format"]] for d in datasets)
    dominant = counts.most_common(1)[0][0] if counts else None
    return {
        record["entries"]: len(entries),
        record["datasets"]: datasets,
        record["formats"]: dict(counts),
        record["format"]: dominant,
        record["mixed"]: len(counts) > 1,
    }


def choose_template(connection_type: str | None, summary: dict) -> tuple[str | None, str]:
    texts, record = config.data(*MESSAGES_PATH)["probe"], library.exchange_names()["connection_record"]
    wanted = (connection_type or "").lower()
    fmt = summary.get(record["format"])
    candidates = {name: t for name, t in library.sources().items() if ((t.get("connection") or {}).get("type") or "").lower() == wanted}
    if not candidates:
        return None, texts["unbound"].format(type=connection_type)
    if not fmt:
        return None, texts["unrecognised"].format(entries=summary.get(record["entries"], 0))
    matching = [name for name, t in candidates.items() if (t.get("connection") or {}).get("format") == fmt]
    if len(matching) == 1:
        others = (
            texts["others"].format(formats=config.listed(f for f in summary.get(record["formats"], {}) if f != fmt)) if summary.get(record["mixed"]) else ""
        )
        return matching[0], texts["found"].format(format=fmt, template=matching[0], others=others)
    if not matching:
        return None, texts["no_reader"].format(format=fmt, type=connection_type, templates=config.listed(candidates))
    return None, texts["several"].format(format=fmt, type=connection_type, templates=config.listed(matching))
