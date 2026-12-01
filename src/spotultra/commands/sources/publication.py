from collections.abc import Callable
from contextlib import ExitStack, contextmanager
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
        "listed_values": settings.listed_values(root),
        "model_name": catalog_context.item("semantic_model", root, project.name, project.requirement),
        "rules": settings.rules(root, project.report_template),
    }


@contextmanager
def restore_on_error(path: Path):
    previous = path.read_bytes() if path.exists() else None
    try:
        yield
    except BaseException:
        if previous is None:
            path.unlink(missing_ok=True)
        elif not path.exists() or path.read_bytes() != previous:
            storage.atomic_write(path, previous)
        raise


def _commit(transaction: ExitStack, files: dict[Path, str | None]) -> None:
    for path, content in files.items():
        transaction.enter_context(restore_on_error(path))
        if content is None:
            path.unlink(missing_ok=True)
        else:
            storage.atomic_text(path, content)


def write(
    project: Project,
    source: dict,
    work: Path,
    summary: dict,
    log: Callable[[str], None],
    into: Path | None = None,
    *,
    model_name: str,
    listed_values: int,
    rules: dict,
    rendered: tuple[str, str] | None = None,
    transaction: ExitStack | None = None,
) -> dict:
    names, texts = layout.names(), config.data(*datafiles.MESSAGES_SOURCES)["discover"]
    markdown, profiled = rendered if rendered is not None else (render.markdown(project.name, summary, listed_values), render.to_json(summary))
    content = draft.model_yaml(model_name, summary, source, rules, listed_values)
    guidance = guide.leaf("model", project, rules=True)
    profile = project.path(PROFILE_FILE)
    lock = profile.with_suffix(config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"])
    with ExitStack() as local:
        transaction = transaction or local
        transaction.enter_context(storage.lock(lock))
        model = project.path(MODEL_FILE)
        destination = into or (work / names["work_files"]["model_draft"] if model.exists() else model)
        _commit(transaction, {destination: content, profile: markdown, work / names["work_files"]["profile_json"]: profiled})
        log(texts["drafted"].format(path=destination, holds=config.listed(texts["draft_holds"]), steps=config.listed(texts["draft_steps"])))
        log(guidance)
    shown, record = names["result"], names["profile_record"]
    return {
        shown["tables"]: len(summary.get(record["tables"]) or []),
        shown["joins"]: len(summary.get(record["joins"]) or []),
        shown["profile"]: str(profile),
        "draft": str(destination),
        **({"documented_relationships": summary["documented_relationships"]} if "documented_relationships" in summary else {}),
    }


def without_draft(project: Project, work: Path, summary: dict, generated: Path, transaction: ExitStack) -> None:
    profile = project.path(PROFILE_FILE)
    listed_values = settings.listed_values(catalog_context.root(project))
    files = {
        profile: render.markdown(project.name, summary, listed_values),
        work / layout.names()["work_files"]["profile_json"]: render.to_json(summary),
        generated: None,
    }
    transaction.enter_context(storage.lock(profile.with_suffix(config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"])))
    _commit(transaction, files)
