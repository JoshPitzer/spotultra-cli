from pathlib import Path

from ....core import visual_vocabulary
from ....errors import ProjectError
from . import readiness, staging, transaction, warning


def run(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    transaction.require(stage)
    record = staging.manifest(stage)
    specs = staging.targets()
    pending = [name for name, target in record["targets"].items() if target["status"] == staging.PENDING]
    if pending:
        raise ProjectError(f"review comes last: {', '.join(pending)} still pending; set each with --box or mark it absent with --box none")
    unmeasured = [
        name
        for name, spec in specs.items()
        if spec.get("slot") and record["targets"][name]["status"] == staging.CAPTURED and not record["targets"][name].get("elements")
    ]
    if unmeasured:
        raise ProjectError(f"review requires measured elements for {', '.join(unmeasured)}; run `example <example> render`, inspect and correct its elements")
    unnamed = readiness.unnamed(record, specs)
    if unnamed:
        raise ProjectError(
            f"review comes after naming: {'; '.join(unnamed)} not yet stated; "
            "`layers --layer <layer> --names '{\"<name>\": [l,t,r,b], ...}'` states every name, each one of that layer's element boxes or null"
        )
    untyped = readiness.untyped(record, specs)
    if untyped:
        raise ProjectError(f"review comes after typography: {'; '.join(untyped)} not yet stated; use `layers --layer <layer> --typography '<JSON>'`")
    undecided = readiness.undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(f"review comes after design choices: {', '.join(undecided)} not yet stated; use `layers --layer <layer> --design '<JSON>'`")
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    if layout_problems:
        raise ProjectError(
            f"review requires current staged text layout: {'; '.join(layout_problems)}; run `example <example> render`, inspect and review again"
        )
    missing = [name for name, target in record["targets"].items() if target["status"] == staging.CAPTURED and not (stage / target.get("file", "")).is_file()]
    if missing:
        record.pop(staging.REVIEWED, None)
        staging.write(stage, record)
        raise ProjectError(f"review requires every captured image file: {', '.join(missing)} missing")
    record[staging.REVIEWED] = staging.now()
    record["warnings_at_review"] = warning.projection(record)["warnings"]
    staging.write(stage, record)
    return {"reviewed": record[staging.REVIEWED], "warnings_at_review": record["warnings_at_review"]}
