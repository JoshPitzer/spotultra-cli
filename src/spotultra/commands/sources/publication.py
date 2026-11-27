from collections.abc import Callable
from pathlib import Path

from ... import config, datafiles
from ...core import settings, storage
from ...core.discovery import draft, render
from ...core.project import MODEL_FILE, PROFILE_FILE, Project
from ...exchange import layout
from ..develop import guide
from ..shared import catalog_context


def draft_inputs(project: Project) -> dict:
    root = catalog_context.root(project)
    return {
        "model_name": catalog_context.item("semantic_model", root, project.name, project.requirement),
        "rules": settings.rules(root, project.report_template),
    }


def _commit(files: dict[Path, str | None]) -> None:
    previous = {path: path.read_bytes() if path.exists() else None for path in files}
    changed = []
    try:
        for path, content in files.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                storage.atomic_text(path, content)
            changed.append(path)
    except BaseException:
        for path in reversed(changed):
            if previous[path] is None:
                path.unlink(missing_ok=True)
            else:
                storage.atomic_write(path, previous[path])
        raise


def write(
    project: Project,
    source: dict,
    work: Path,
    summary: dict,
    log: Callable[[str], None],
    into: Path | None = None,
    *,
    model_name: str,
    rules: dict,
    rendered: tuple[str, str] | None = None,
) -> dict:
    names, texts = layout.names(), config.data(*datafiles.MESSAGES_SOURCES)["discover"]
    markdown, profiled = rendered if rendered is not None else (render.markdown(project.name, summary), render.to_json(summary))
    content = draft.model_yaml(model_name, summary, source, rules)
    guidance = guide.leaf("model", project, rules=True)
    profile = project.path(PROFILE_FILE)
    lock = profile.with_suffix(config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"])
    with storage.lock(lock):
        model = project.path(MODEL_FILE)
        destination = into or (work / names["work_files"]["model_draft"] if model.exists() else model)
        _commit({destination: content, profile: markdown, work / names["work_files"]["profile_json"]: profiled})
    log(texts["drafted"].format(path=destination, holds=config.listed(texts["draft_holds"]), steps=config.listed(texts["draft_steps"])))
    log(guidance)
    shown, record = names["result"], names["profile_record"]
    return {
        shown["tables"]: len(summary.get(record["tables"]) or []),
        shown["joins"]: len(summary.get(record["joins"]) or []),
        shown["profile"]: str(profile),
        "draft": str(destination),
    }


def without_draft(project: Project, work: Path, summary: dict, generated: Path) -> None:
    profile = project.path(PROFILE_FILE)
    files = {profile: render.markdown(project.name, summary), work / layout.names()["work_files"]["profile_json"]: render.to_json(summary), generated: None}
    with storage.lock(profile.with_suffix(config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"])):
        _commit(files)
