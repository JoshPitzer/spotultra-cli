import os
from pathlib import Path

from ..core.summary import render

SUMMARY = "summary.md"
INDEX = "index.md"
HEADER = ("report_format", "model_format")


def run(root: Path, mapping: dict[str, dict]) -> dict:
    converted = sorted(((s, e) for s, e in mapping.items() if e.get("report")), key=lambda item: item[1]["conversion"])
    base = Path(os.path.commonpath([Path(s).parent for s, _ in converted])) if converted else root
    rows = []
    for source, entry in converted:
        name = entry["conversion"]
        stats = write(root, name, {"source": source, **{k: entry.get(k) for k in HEADER}})
        rows.append({"conversion": name, "source": Path(source).parent.relative_to(base).as_posix(), "report_format": entry.get("report_format"), **stats})
    (root / INDEX).write_text(render.index(rows))
    return {"index": str(root / INDEX), "summaries": len(rows), "chars": sum(r["chars"] for r in rows)}


def write(root: Path, name: str, header: dict) -> dict:
    folder = root / name
    model_files, report_files = (_texts(folder / f"{name}.{kind}") for kind in ("SemanticModel", "Report"))
    text, stats = render.summarize(name, model_files, report_files, header)
    (folder / SUMMARY).write_text(text)
    return stats


def _texts(folder: Path) -> dict[str, str]:
    if not folder.is_dir():
        return {}
    paths = {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file()}
    return {rel: p.read_text(encoding="utf-8-sig", errors="replace") for rel, p in paths.items() if render.relevant(rel)}
