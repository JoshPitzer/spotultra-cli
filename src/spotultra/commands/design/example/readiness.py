import hashlib
from pathlib import Path

from .... import config
from ....core import visual_vocabulary
from ....core.report.template import text_runs as template_text_runs
from ....errors import ProjectError
from . import choices, layout, navigation, staging
from .controls import checks as control_checks
from .figures import checks as figure_checks
from .headers import checks as header_checks
from .headers import styles as header_styles
from .slicers import checks as slicer_checks
from .visuals import checks as visual_checks

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["readiness"]


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def unnamed(record: dict, specs: dict) -> list[str]:
    records = _records()
    targets, keys = records["stage"]["targets"], records["target"]
    out = []
    for name, spec in specs.items():
        entry = record[targets][name]
        missing = [label for label in spec.get("names", []) if label not in entry.get(keys["names"], {})]
        if entry[keys["status"]] == staging.CAPTURED and missing:
            out.append(_messages()["missing"].format(layer=spec["layer"], names=", ".join(missing)))
    return out


def untyped(record: dict, specs: dict) -> list[str]:
    records = _records()
    targets, keys = records["stage"]["targets"], records["target"]
    out = []
    for name, spec in specs.items():
        entry = record[targets][name]
        missing = [
            label
            for label in spec.get("text_runs", {})
            if entry.get(keys["names"], {}).get(label) is not None
            and template_text_runs.text_run_problems(entry.get(keys["typography"], {}).get(label), require_typography=True)
        ]
        if entry[keys["status"]] == staging.CAPTURED and missing:
            out.append(_messages()["missing"].format(layer=spec["layer"], names=", ".join(missing)))
    return out


def undecided(record: dict, specs: dict, context: visual_vocabulary.DesignCatalog, stage: Path) -> list[str]:
    records = _records()
    targets, keys, designs = records["stage"]["targets"], records["target"], records["designs"]
    modes, registry, authoring = context.modes, context.registry, context.authoring
    missing = []
    for name, spec in specs.items():
        entry = record[targets][name]
        if entry[keys["status"]] != staging.CAPTURED or not spec.get("design"):
            continue
        try:
            choices.validate(entry, spec["design"], entry.get(keys["design"]), modes, registry, authoring)
            if spec["design"] == designs["navigation"] and navigation.review_problems(stage, entry):
                missing.append(spec["layer"])
            if spec["design"] == designs["header"] and (header_checks.problems(entry) or header_asset_problems(stage, entry)):
                missing.append(spec["layer"])
            if spec["design"] == designs["figure"] and figure_checks.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == designs["control"] and control_checks.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == designs["slicer"] and slicer_checks.problems(entry, modes):
                missing.append(spec["layer"])
            if spec["design"] == designs["visual"] and visual_checks.problems(entry, registry, authoring):
                missing.append(spec["layer"])
        except ProjectError:
            missing.append(spec["layer"])
    return missing


def header_asset_problems(stage: Path, entry: dict) -> list[str]:
    messages = _messages()
    expected = set(header_styles.asset_names(entry))
    held = entry.get(_records()["target"]["header_assets"], {})
    if not isinstance(held, dict) or set(held) != expected:
        return [messages["header_assets"]]
    problems = []
    for name, digest in held.items():
        path = staging.staged_asset(stage, name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(messages["header_asset"].format(name=name))
    return problems


def text_layout_problems(stage: Path, record: dict, specs: dict) -> list[str]:
    records = _records()
    problems = layout.problems(record, specs)
    held = record.get(records["stage"]["text_layout"])
    if isinstance(held, dict) and held.get(records["text_layout"]["file"]) == layout.OVERLAY_FILE and not (stage / layout.OVERLAY_FILE).is_file():
        problems.append(_messages()["text_layout_image"])
    return problems
