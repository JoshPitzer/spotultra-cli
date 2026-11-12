from pathlib import Path

import yaml

from .... import config
from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.report import controls as report_controls
from ....core.report.template import options as template_options
from . import choices, palette, readiness, staging, texts, transaction, warning
from .visuals import design as visual_design


def state(root: Path, example: str) -> dict:
    return locked(root, staging.entry(root, example), visual_vocabulary.read(root))


def locked(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    with staging.lock(root, entry["example"]):
        return current(root, entry, context)


def current(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    example = entry["example"]
    stage = catalog_examples.example_stage(root, example)
    record = staging.manifest(stage)
    specs = staging.targets()
    status = {name: target["status"] for name, target in record["targets"].items()}
    by_step = {step: [n for n, t in specs.items() if t["step"] == step] for step in staging.ACTIONS}
    pending = [n for n, s in status.items() if s == staging.PENDING]
    unmeasured = [name for name, spec in specs.items() if spec.get("slot") and status[name] == staging.CAPTURED and not record["targets"][name].get("elements")]
    unnamed = readiness.unnamed(record, specs)
    untyped = readiness.untyped(record, specs)
    undecided = readiness.undecided(record, specs, context, stage)
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    guidance = yaml.safe_load((config.data_root() / texts.TEXT_DIR / texts.DESIGN_FILE).read_text())
    designs = {
        spec["layer"]: {
            "recorded": record["targets"][name].get("design"),
            **_design_suggestion(record["targets"][name], spec["design"], context.modes, guidance, context.registry, context.authoring),
        }
        for name, spec in specs.items()
        if spec.get("design") and record["targets"][name]["status"] == staging.CAPTURED
    }
    warning_state = warning.projection(record)
    key = (
        "unmeasured"
        if unmeasured
        else "unnamed"
        if unnamed
        else "untyped"
        if untyped
        else "undecided"
        if undecided
        else "text_layout"
        if layout_problems
        else "staged"
        if record.get(staging.REVIEWED)
        else "review_warnings"
        if warning_state["warnings"]
        else "review"
    )
    for step, names in by_step.items():
        if any(n in pending for n in names):
            key = "unconfirmed" if step == "layers" and record.get("layers_run") else f"no_{step}"
            break
    generation = transaction.pending(stage)
    font_stacks = (
        context.fonts
        if untyped
        or any(
            spec.get("design") in ("header", "figure", "slicer", "visual", "control", "navigation") and spec.get("layer") in undecided
            for spec in specs.values()
        )
        else {}
    )
    return {
        **entry,
        "stage": str(stage),
        "targets": status,
        "captured": [n for n, s in status.items() if s == staging.CAPTURED],
        "absent": [n for n, s in status.items() if s == staging.ABSENT],
        "pending": pending,
        "unmeasured": unmeasured,
        "unnamed": unnamed,
        "untyped": untyped,
        "undecided": undecided,
        "design_choices": designs,
        "control_icons": list(report_controls.ICON_SHAPES),
        "control_bindings": list(report_controls.BINDING_TYPES),
        "text_layout": record.get("text_layout"),
        "text_layout_problems": layout_problems,
        "slicer_modes": list(context.modes),
        "visual_kinds": {
            name: {"kind": visual["style"], "visual": visual["visual"], "options": sorted(template_options.visual_options(visual))}
            for name, visual in context.vocabulary.items()
        },
        "palette": palette.chosen(record, specs),
        **({"font_stacks": font_stacks} if font_stacks else {}),
        "reviewed": None if generation or unmeasured or unnamed or untyped or undecided or layout_problems else record.get(staging.REVIEWED),
        **({"generation_incomplete": generation} if generation else {}),
        **warning_state,
        "next": texts.following(
            "incomplete_generation" if generation else key,
            example,
            str(stage),
            pending,
            transaction.retry(generation) if generation else "",
            unnamed,
            untyped,
            undecided,
        ),
    }


def _design_suggestion(entry: dict, kind: str, modes: dict, guidance: dict, registry: dict, authoring: dict) -> dict:
    suggested = choices.suggest(entry, kind, modes, registry)
    if kind == "visual":
        chosen = {
            panel["visual"]
            for panel in entry.get("design") or []
            if isinstance(panel, dict) and isinstance(panel.get("visual"), str) and panel["visual"] in registry
        }
        suggested["observations"] = {
            name: visual_design.observations(authoring.get(registry[name]["visual"], {}), guidance["chart_evidence"]) for name in sorted(chosen)
        }
    if kind == "navigation" and suggested["item_design"]["items"]:
        suggested["state_samples"] = suggested["value"]
        suggested["value"] = suggested.pop("item_design")
    return {**suggested, "uncertainties": [guidance[key] for key in suggested["uncertainties"]]}
