from pathlib import Path

from .... import config
from ....core import visual_vocabulary
from ....errors import ProjectError
from . import readiness, staging, transaction, warning

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["review"]


def run(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    transaction.require(stage)
    record = staging.manifest(stage)
    specs = staging.targets()
    pending = [name for name, target in record["targets"].items() if target["status"] == staging.PENDING]
    if pending:
        raise ProjectError(_messages()["pending"].format(layers=config.listed(pending)))
    unmeasured = [
        name
        for name, spec in specs.items()
        if spec.get("slot") and record["targets"][name]["status"] == staging.CAPTURED and not record["targets"][name].get("elements")
    ]
    if unmeasured:
        raise ProjectError(_messages()["unmeasured"].format(layers=config.listed(unmeasured)))
    unnamed = readiness.unnamed(record, specs)
    if unnamed:
        raise ProjectError(_messages()["unnamed"].format(layers=config.listed(unnamed)))
    untyped = readiness.untyped(record, specs)
    if untyped:
        raise ProjectError(_messages()["untyped"].format(layers=config.listed(untyped)))
    undecided = readiness.undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(_messages()["undecided"].format(layers=config.listed(undecided)))
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    if layout_problems:
        raise ProjectError(_messages()["text_layout"].format(problems=config.listed(layout_problems)))
    missing = [name for name, target in record["targets"].items() if target["status"] == staging.CAPTURED and not (stage / target.get("file", "")).is_file()]
    if missing:
        record.pop(staging.REVIEWED, None)
        staging.write(stage, record)
        raise ProjectError(_messages()["missing"].format(files=config.listed(missing)))
    record[staging.REVIEWED] = staging.now()
    record["warnings_at_review"] = warning.projection(record)["warnings"]
    staging.write(stage, record)
    return {"reviewed": record[staging.REVIEWED], "warnings_at_review": record["warnings_at_review"]}
