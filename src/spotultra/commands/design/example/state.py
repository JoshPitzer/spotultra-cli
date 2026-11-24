from pathlib import Path

import yaml

from .... import config, datafiles
from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.report import controls as report_controls
from ....core.report.template import options as template_options
from . import choices, palette, readiness, staging, texts, transaction, warning
from .visuals import design as visual_design


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _example(entry: dict) -> str:
    return entry[config.data(*datafiles.EXCHANGE_LAYOUT)["example_manifest"]["example"]]


def state(root: Path, example: str) -> dict:
    return locked(root, staging.entry(root, example), visual_vocabulary.read(root))


def locked(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    with staging.lock(root, _example(entry)):
        return current(root, entry, context)


def current(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    records = _records()
    held, keys, result, designs = records["stage"], records["target"], records["result"], records["designs"]
    example = _example(entry)
    stage = catalog_examples.example_stage(root, example)
    record = staging.manifest(stage)
    specs = staging.targets()
    status, by_step, pending, unmeasured, unnamed, untyped, undecided, layout_problems = _readiness(record, specs, context, stage, held, keys)
    guidance = yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_DESIGN)).read_text())
    designs_chosen = {
        spec["layer"]: {
            records["design_choice"]["recorded"]: record[held["targets"]][name].get(keys["design"]),
            **_design_suggestion(record[held["targets"]][name], spec["design"], context.modes, guidance, context.registry, context.authoring),
        }
        for name, spec in specs.items()
        if spec.get("design") and record[held["targets"]][name][keys["status"]] == staging.CAPTURED
    }
    warning_state = warning.projection(record)
    key = _next_key(unmeasured, unnamed, untyped, undecided, layout_problems, record, warning_state, held, by_step, pending, records)
    generation = transaction.pending(stage)
    font_stacks = context.fonts if untyped or any(spec.get("design") in designs.values() and spec.get("layer") in undecided for spec in specs.values()) else {}
    kinds = records["visual_kind"]
    return {
        **_target_lists(entry, result, stage, status, pending, unmeasured, unnamed, untyped, undecided, designs_chosen),
        **_shown_parts(
            result, record, held, layout_problems, context, kinds, specs, font_stacks, generation, unmeasured, unnamed, untyped, undecided, warning_state
        ),
        result["next"]: texts.following(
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


def _readiness(record: dict, specs: dict, context: visual_vocabulary.DesignCatalog, stage: Path, held: dict, keys: dict) -> tuple:
    status = {name: target[keys["status"]] for name, target in record[held["targets"]].items()}
    by_step = {step: [n for n, t in specs.items() if t["step"] == step] for step in staging.ACTIONS}
    pending = [n for n, s in status.items() if s == staging.PENDING]
    unmeasured = [
        name
        for name, spec in specs.items()
        if spec.get("slot") and status[name] == staging.CAPTURED and not record[held["targets"]][name].get(keys["elements"])
    ]
    unnamed = readiness.unnamed(record, specs)
    untyped = readiness.untyped(record, specs)
    undecided = readiness.undecided(record, specs, context, stage)
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    return status, by_step, pending, unmeasured, unnamed, untyped, undecided, layout_problems


def _next_key(unmeasured, unnamed, untyped, undecided, layout_problems, record, warning_state, held, by_step, pending, records) -> str:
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
        if warning_state[held["warnings"]]
        else "review"
    )
    for step, names in by_step.items():
        if any(n in pending for n in names):
            key = "unconfirmed" if step == records["actions"]["layers"] and record.get(held["layers_run"]) else f"no_{step}"
            break
    return key


def _target_lists(entry, result, stage, status, pending, unmeasured, unnamed, untyped, undecided, designs_chosen) -> dict:
    return {
        **entry,
        result["stage"]: str(stage),
        result["targets"]: status,
        result["captured"]: [n for n, s in status.items() if s == staging.CAPTURED],
        result["absent"]: [n for n, s in status.items() if s == staging.ABSENT],
        result["pending"]: pending,
        result["unmeasured"]: unmeasured,
        result["unnamed"]: unnamed,
        result["untyped"]: untyped,
        result["undecided"]: undecided,
        result["design_choices"]: designs_chosen,
    }


def _shown_parts(
    result, record, held, layout_problems, context, kinds, specs, font_stacks, generation, unmeasured, unnamed, untyped, undecided, warning_state
) -> dict:
    return {
        result["control_icons"]: list(report_controls.ICON_SHAPES),
        result["control_bindings"]: list(report_controls.BINDING_TYPES),
        result["text_layout"]: record.get(held["text_layout"]),
        result["text_layout_problems"]: layout_problems,
        result["slicer_modes"]: list(context.modes),
        result["visual_kinds"]: {
            name: {kinds["kind"]: visual["style"], kinds["visual"]: visual["visual"], kinds["options"]: sorted(template_options.visual_options(visual))}
            for name, visual in context.vocabulary.items()
        },
        result["palette"]: palette.chosen(record, specs),
        **({result["font_stacks"]: font_stacks} if font_stacks else {}),
        result["reviewed"]: None if generation or unmeasured or unnamed or untyped or undecided or layout_problems else record.get(staging.REVIEWED),
        **({result["generation_incomplete"]: generation} if generation else {}),
        **warning_state,
    }


def _design_suggestion(entry: dict, kind: str, modes: dict, guidance: dict, registry: dict, authoring: dict) -> dict:
    records = _records()
    designs, choice = records["designs"], records["design_choice"]
    panel_visual = records["visual_panel"]["visual"]
    suggested = choices.suggest(entry, kind, modes, registry)
    if kind == designs["visual"]:
        chosen = {
            panel[panel_visual]
            for panel in entry.get(records["target"]["design"]) or []
            if isinstance(panel, dict) and isinstance(panel.get(panel_visual), str) and panel[panel_visual] in registry
        }
        suggested[choice["observations"]] = {
            name: visual_design.observations(authoring.get(registry[name]["visual"], {}), guidance["chart_evidence"]) for name in sorted(chosen)
        }
    if kind == designs["navigation"] and suggested[choice["item_design"]][records["navigation_design"]["items"]]:
        suggested[choice["state_samples"]] = suggested[choice["value"]]
        suggested[choice["value"]] = suggested.pop(choice["item_design"])
    return {**suggested, choice["uncertainties"]: [guidance[key] for key in suggested[choice["uncertainties"]]]}
