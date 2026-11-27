from pathlib import Path

from ....core import project
from ....exchange import instructions, layout, runs
from .. import state
from .authorization import project_authorization


def options(args, project: Path | None) -> runs.Options:
    return runs.Options(
        bool(getattr(args, instructions.dest("authorized"), False)),
        bool(getattr(args, instructions.dest("approved"), False)),
        list(getattr(args, instructions.ARGV, None) or []),
        project,
    )


def arguments(args) -> dict:
    left_out = {instructions.dest(role) for role in ("authorized", "approved")}
    return {k: v for k, v in vars(args).items() if not callable(v) and k not in left_out and k not in (instructions.ARGV, instructions.JSON)}


def project_run(found: project.Project, args) -> runs.Run:
    subject = layout.project_subject(found.kind, found.guid, found.work)
    given = {**arguments(args), instructions.dest("project"): str(found.dir)}
    return runs.Run(subject, args.command, given, options(args, found.dir), project_authorization(found), lambda kind: state.forget_kind(found, kind))


def finish_runs(complete: bool = True) -> None:
    runs.finish(complete)
