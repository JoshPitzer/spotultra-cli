import hashlib
from pathlib import Path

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


def unnamed(record: dict, specs: dict) -> list[str]:
    out = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        missing = [label for label in spec.get("names", []) if label not in entry.get("names", {})]
        if entry["status"] == staging.CAPTURED and missing:
            out.append(f"{spec['layer']} ({', '.join(missing)})")
    return out


def untyped(record: dict, specs: dict) -> list[str]:
    out = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        missing = [
            label
            for label in spec.get("text_runs", {})
            if entry.get("names", {}).get(label) is not None
            and template_text_runs.text_run_problems(entry.get("typography", {}).get(label), require_typography=True)
        ]
        if entry["status"] == staging.CAPTURED and missing:
            out.append(f"{spec['layer']} ({', '.join(missing)})")
    return out


def undecided(record: dict, specs: dict, context: visual_vocabulary.DesignCatalog, stage: Path) -> list[str]:
    modes, registry, authoring = context.modes, context.registry, context.authoring
    missing = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        if entry["status"] != staging.CAPTURED or not spec.get("design"):
            continue
        try:
            choices.validate(entry, spec["design"], entry.get("design"), modes, registry, authoring)
            if spec["design"] == "navigation" and navigation.review_problems(stage, entry):
                missing.append(spec["layer"])
            if spec["design"] == "header" and (header_checks.problems(entry) or header_asset_problems(stage, entry)):
                missing.append(spec["layer"])
            if spec["design"] == "figure" and figure_checks.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == "control" and control_checks.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == "slicer" and slicer_checks.problems(entry, modes):
                missing.append(spec["layer"])
            if spec["design"] == "visual" and visual_checks.problems(entry, registry, authoring):
                missing.append(spec["layer"])
        except ProjectError:
            missing.append(spec["layer"])
    return missing


def header_asset_problems(stage: Path, entry: dict) -> list[str]:
    expected = set(header_styles.asset_names(entry))
    held = entry.get("header_assets", {})
    if not isinstance(held, dict) or set(held) != expected:
        return ["header image assets are missing or stale"]
    problems = []
    for name, digest in held.items():
        path = staging.staged_asset(stage, name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"header image asset {name} is missing or stale")
    return problems


def text_layout_problems(stage: Path, record: dict, specs: dict) -> list[str]:
    problems = layout.problems(record, specs)
    held = record.get("text_layout")
    if isinstance(held, dict) and held.get("file") == layout.OVERLAY_FILE and not (stage / layout.OVERLAY_FILE).is_file():
        problems.append("the staged text layout image is missing")
    return problems
