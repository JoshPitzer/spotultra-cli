from ....core.report import slots
from . import cutouts, layout, staging, texts
from .figures import design as figure_design


def projection(record: dict) -> dict:
    active, details = [], []
    canvas = record["targets"].get("canvas-content", {})
    cleanup = canvas.get("frame_cleanup", {})
    for uncertainty in cleanup.get("uncertain", []):
        corner = uncertainty["corner"]
        box = canvas["box"]
        width, height = box[2] - box[0], box[3] - box[1]
        reach = min(width, height, max(cleanup.get("corners", {}).get(corner, 0), min(width, height) // 2))
        left = width - reach if corner.endswith("right") else 0
        top = height - reach if corner.startswith("bottom") else 0
        message = f"canvas frame corner {corner} remains unchanged because its boundary could not be separated from content."
        active.append(message)
        details.append(
            {
                "id": f"frame-{corner}",
                "code": "ambiguous-frame-corner",
                "status": "active",
                "message": message,
                "regions": [[left, top, left + reach, top + reach]],
            }
        )
    frame = canvas.get("frame_candidate")
    if frame and not canvas.get("chosen"):
        message = texts.guidance()["frame_candidate"][frame["rejection"]]["message"].format(box=frame["box"])
        active.append(message)
        details.append({"id": "frame-candidate", "code": "ambiguous-frame", "status": "active", "message": message, "regions": [frame["box"]]})
    size = record.get("canvas_size") or canvas.get("size")
    if not size and canvas.get("box"):
        box = canvas["box"]
        size = [box[2] - box[0], box[3] - box[1]]
    background = record["targets"].get("canvas-background", {})
    if not background.get("chosen"):
        for index, span in enumerate(background.get("side_disagreement", []), 1):
            top, bottom = span["rows"]
            message = (
                f"Background rows {top} to {bottom}: the left margin is {span['left']} and the right margin {span['right']}, "
                "so the estimate there is one row colour "
                "where the backing may vary across or hold a side surface. Measure empty gaps in those rows and supply --colour or --surface if they differ."
            )
            active.append(message)
            details.append(
                {
                    "id": f"background-sides-{index}",
                    "code": "ambiguous-background-sides",
                    "status": "active",
                    "source": "current-background-sampling",
                    "message": message,
                    "regions": [[0, top, size[0], bottom]] if size else None,
                }
            )
    for index, uncertainty in enumerate(background.get("sampling_uncertainty", []), 1):
        top, bottom = uncertainty["rows"]
        message = f"Background reconstruction is uncertain in canvas rows {top} to {bottom}: unmasked margin samples were insufficient."
        active.append(message)
        details.append(
            {
                "id": f"background-samples-{index}",
                "code": "ambiguous-background-samples",
                "status": "active",
                "source": "current-background-sampling",
                "message": message,
                "regions": [[0, top, size[0], bottom]] if size else None,
            }
        )
    captures = {spec["layer"]: record["targets"][name] for name, spec in staging.targets().items() if spec["step"] == "layers" and name in record["targets"]}
    for panel_index, panel in enumerate(captures.get("chart-area", {}).get("design") or [], 1):
        if not isinstance(panel, dict) or not panel.get("visual") or slots.appearance_gaps(panel.get("unrepresented", []), "chart"):
            continue
        for gap_index, gap in enumerate(panel.get("unrepresented", []), 1):
            message = f"{panel['visual']}: unrepresented source feature {gap['feature']!r} at {gap['box']}"
            active.append(message)
            details.append(
                {
                    "id": f"visual-{panel_index}-gap-{gap_index}",
                    "code": "unrepresented-chart-feature",
                    "status": "active",
                    "message": message,
                    "regions": [gap["box"]],
                }
            )
    cards = captures.get("figures", {})
    if cards.get("design"):
        for index, card in enumerate(figure_design.coverage(cards), 1):
            if card["unassigned"]:
                message = f"Figure {index} has {len(card['unassigned'])} detected parts without a role. Inspect them with measure --layer figures --crop."
                active.append(message)
                details.append(
                    {"code": "unassigned-figure-parts", "status": "active", "message": message, "regions": [card["box"]], "parts": card["unassigned"]}
                )
            for child in card["unsupported_components"]:
                message = f"Figure {index} includes an unsupported component: {child['reason']}"
                active.append(message)
                details.append({"code": "unsupported-figure-component", "status": "active", "message": message, "regions": [child["box"]]})
    for overlap in cutouts.role_overlaps(captures, (0, 0, *size) if size else None):
        first, second = overlap["roles"]
        message = f"Current captured {first} and {second} regions share {overlap['overlap_pixels']} source pixels in a substantial cross-role overlap."
        active.append(message)
        details.append(
            {
                "id": f"role-{first}-{second}",
                "code": "role-overlap",
                "status": "active",
                "source": "current-capture-geometry",
                "message": message,
                **overlap,
            }
        )
    sizes = texts.guidance()["text_size"]
    for warning in (*layout.fit_warnings(record), *layout.size_warnings(record, sizes)):
        active.append(warning["message"])
        details.append(warning)
    return {"warnings": active, "resolved_warnings": [], "warning_details": details}
