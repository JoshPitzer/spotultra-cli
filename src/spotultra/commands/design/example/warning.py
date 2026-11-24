from .... import config, datafiles
from ....core.design import constants
from ....core.report import slots
from . import cutouts, layout, staging, texts
from .figures import design as figure_design

CHART_AREA_TARGET = constants.CHART_AREA_TARGET
FIGURES_TARGET = constants.FIGURES_TARGET


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["warning"]


def projection(record: dict) -> dict:
    records, messages = _records(), _messages()
    held, keys, detail = records["stage"], records["target"], records["warning"]
    codes, ids, statuses, sources = records["warning_codes"], records["warning_ids"], records["warning_statuses"], records["warning_sources"]
    cleanup_keys, sides = records["frame_cleanup"], config.data(*datafiles.DESIGN_FRAMING)["sides"]
    candidate_keys = config.data(*datafiles.DESIGN_FRAMING)["diagnostics"]
    active, details = [], []
    canvas = record[held["targets"]].get(constants.CANVAS_TARGET, {})
    _frame_warnings(canvas, keys, cleanup_keys, sides, candidate_keys, records, messages, detail, ids, codes, statuses, active, details)
    size = record.get(held["canvas_size"]) or canvas.get(keys["size"])
    if not size and canvas.get(keys["box"]):
        box = canvas[keys["box"]]
        size = [box[2] - box[0], box[3] - box[1]]
    background = record[held["targets"]].get(constants.BACKGROUND_TARGET, {})
    _background_warnings(background, keys, records, size, messages, detail, ids, codes, statuses, sources, active, details)
    specs = staging.targets()
    captures = {
        spec["layer"]: record[held["targets"]][name]
        for name, spec in specs.items()
        if spec["step"] == records["actions"]["layers"] and name in record[held["targets"]]
    }
    _chart_gap_warnings(captures, specs, keys, records, messages, detail, ids, codes, statuses, active, details)
    _figure_warnings(captures, specs, keys, records, messages, detail, codes, statuses, active, details)
    _overlap_warnings(captures, size, messages, detail, ids, codes, statuses, sources, active, details)
    sizes = texts.guidance()["text_size"]
    for warning in (*layout.fit_warnings(record), *layout.size_warnings(record, sizes)):
        active.append(warning[detail["message"]])
        details.append(warning)
    return {held["warnings"]: active, held["resolved_warnings"]: [], held["warning_details"]: details}


def _frame_warnings(canvas, keys, cleanup_keys, sides, candidate_keys, records, messages, detail, ids, codes, statuses, active, details) -> None:
    cleanup = canvas.get(keys["frame_cleanup"], {})
    for uncertainty in cleanup.get(cleanup_keys["uncertain"], []):
        corner = uncertainty[records["cleanup_uncertain"]["corner"]]
        box = canvas[keys["box"]]
        width, height = box[2] - box[0], box[3] - box[1]
        reach = min(width, height, max(cleanup.get(cleanup_keys["corners"], {}).get(corner, 0), min(width, height) // 2))
        left = width - reach if corner.endswith(sides["right"]) else 0
        top = height - reach if corner.startswith(sides["bottom"]) else 0
        message = messages["frame_corner"].format(corner=corner)
        active.append(message)
        details.append(
            {
                detail["id"]: ids["frame_corner"].format(corner=corner),
                detail["code"]: codes["ambiguous_frame_corner"],
                detail["status"]: statuses["active"],
                detail["message"]: message,
                detail["regions"]: [[left, top, left + reach, top + reach]],
            }
        )
    frame = canvas.get(keys["frame_candidate"])
    if frame and not canvas.get(keys["chosen"]):
        message = texts.guidance()["frame_candidate"][frame[candidate_keys["rejection"]]]["message"].format(box=frame[candidate_keys["box"]])
        active.append(message)
        details.append(
            {
                detail["id"]: ids["frame_candidate"],
                detail["code"]: codes["ambiguous_frame"],
                detail["status"]: statuses["active"],
                detail["message"]: message,
                detail["regions"]: [frame[candidate_keys["box"]]],
            }
        )


def _background_warnings(background, keys, records, size, messages, detail, ids, codes, statuses, sources, active, details) -> None:
    if not background.get(keys["chosen"]):
        span_keys = records["side_disagreement"]
        for index, span in enumerate(background.get(keys["side_disagreement"], []), 1):
            top, bottom = span[span_keys["rows"]]
            message = messages["background_sides"].format(top=top, bottom=bottom, left=span[span_keys["left"]], right=span[span_keys["right"]])
            active.append(message)
            details.append(
                {
                    detail["id"]: ids["background_sides"].format(index=index),
                    detail["code"]: codes["ambiguous_background_sides"],
                    detail["status"]: statuses["active"],
                    detail["source"]: sources["background_sampling"],
                    detail["message"]: message,
                    detail["regions"]: [[0, top, size[0], bottom]] if size else None,
                }
            )
    for index, uncertainty in enumerate(background.get(keys["sampling_uncertainty"], []), 1):
        top, bottom = uncertainty[records["sampling_uncertainty"]["rows"]]
        message = messages["background_samples"].format(top=top, bottom=bottom)
        active.append(message)
        details.append(
            {
                detail["id"]: ids["background_samples"].format(index=index),
                detail["code"]: codes["ambiguous_background_samples"],
                detail["status"]: statuses["active"],
                detail["source"]: sources["background_sampling"],
                detail["message"]: message,
                detail["regions"]: [[0, top, size[0], bottom]] if size else None,
            }
        )


def _chart_gap_warnings(captures, specs, keys, records, messages, detail, ids, codes, statuses, active, details) -> None:
    panel_keys, gap_keys = records["visual_panel"], records["unrepresented"]
    for panel_index, panel in enumerate(captures.get(specs[CHART_AREA_TARGET]["layer"], {}).get(keys["design"]) or [], 1):
        if not isinstance(panel, dict) or not panel.get(panel_keys["visual"]) or slots.appearance_gaps(panel.get(panel_keys["unrepresented"], []), "chart"):
            continue
        for gap_index, gap in enumerate(panel.get(panel_keys["unrepresented"], []), 1):
            message = messages["unrepresented"].format(visual=panel[panel_keys["visual"]], feature=gap[gap_keys["feature"]], box=gap[gap_keys["box"]])
            active.append(message)
            details.append(
                {
                    detail["id"]: ids["visual_gap"].format(panel=panel_index, gap=gap_index),
                    detail["code"]: codes["unrepresented_chart_feature"],
                    detail["status"]: statuses["active"],
                    detail["message"]: message,
                    detail["regions"]: [gap[gap_keys["box"]]],
                }
            )


def _figure_warnings(captures, specs, keys, records, messages, detail, codes, statuses, active, details) -> None:
    cards = captures.get(specs[FIGURES_TARGET]["layer"], {})
    if cards.get(keys["design"]):
        card_keys, component_keys, card_box = records["figure_card"], records["figure_component"], records["element"]["box"]
        for index, card in enumerate(figure_design.coverage(cards), 1):
            if card[card_keys["unassigned"]]:
                message = messages["unassigned_parts"].format(index=index, count=len(card[card_keys["unassigned"]]))
                active.append(message)
                details.append(
                    {
                        detail["code"]: codes["unassigned_figure_parts"],
                        detail["status"]: statuses["active"],
                        detail["message"]: message,
                        detail["regions"]: [card[card_box]],
                        detail["parts"]: card[card_keys["unassigned"]],
                    }
                )
            for child in card[card_keys["unsupported_components"]]:
                message = messages["unsupported_component"].format(index=index, reason=child[component_keys["reason"]])
                active.append(message)
                details.append(
                    {
                        detail["code"]: codes["unsupported_figure_component"],
                        detail["status"]: statuses["active"],
                        detail["message"]: message,
                        detail["regions"]: [child[component_keys["box"]]],
                    }
                )


def _overlap_warnings(captures, size, messages, detail, ids, codes, statuses, sources, active, details) -> None:
    for overlap in cutouts.role_overlaps(captures, (0, 0, *size) if size else None):
        first, second = overlap[detail["roles"]]
        message = messages["role_overlap"].format(first=first, second=second, pixels=overlap[detail["overlap_pixels"]])
        active.append(message)
        details.append(
            {
                detail["id"]: ids["role_overlap"].format(first=first, second=second),
                detail["code"]: codes["role_overlap"],
                detail["status"]: statuses["active"],
                detail["source"]: sources["capture_geometry"],
                detail["message"]: message,
                **overlap,
            }
        )
