from pathlib import Path

from .... import config
from ....core import visual_vocabulary
from ....errors import ProjectError
from . import readiness, staging, transaction, warning

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["review"]


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def run(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    records = _records()
    stage_keys, keys, result = records["stage"], records["target"], records["result"]
    targets = stage_keys["targets"]
    transaction.require(stage)
    record = staging.manifest(stage)
    specs = staging.targets()
    pending = [name for name, target in record[targets].items() if target[keys["status"]] == staging.PENDING]
    if pending:
        raise ProjectError(_messages()["pending"].format(layers=config.listed(pending)))
    unmeasured = [
        name
        for name, spec in specs.items()
        if spec.get("slot") and record[targets][name][keys["status"]] == staging.CAPTURED and not record[targets][name].get(keys["elements"])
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
    missing = [
        name for name, target in record[targets].items() if target[keys["status"]] == staging.CAPTURED and not (stage / target.get(keys["file"], "")).is_file()
    ]
    if missing:
        record.pop(staging.REVIEWED, None)
        staging.write(stage, record)
        raise ProjectError(_messages()["missing"].format(files=config.listed(missing)))
    record[staging.REVIEWED] = staging.now()
    record[stage_keys["warnings_at_review"]] = warning.projection(record)[stage_keys["warnings"]]
    staging.write(stage, record)
    return {result["reviewed"]: record[staging.REVIEWED], result["warnings_at_review"]: record[stage_keys["warnings_at_review"]]}
