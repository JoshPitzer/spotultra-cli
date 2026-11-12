from pathlib import Path

from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.catalog import roots as catalog_roots
from ....errors import ProjectError
from . import canvas, layers, review, ruler, staging, state, texts


def run(
    example: str | None,
    action: str | None,
    file: str | None,
    box: str | None,
    layer: str | None,
    steps: str | None = None,
    exclude: str | None = None,
    crop: bool = False,
    raw_image: bool = False,
    row: int | None = None,
    column: int | None = None,
    add: str | None = None,
    colour: str | None = None,
    surfaces: list[str] | None = None,
    radius: int | None = None,
    regions: str | None = None,
    profile: str | None = None,
    chosen_elements: str | None = None,
    names: str | None = None,
    typography: str | None = None,
    design: str | None = None,
    palette: str | None = None,
):
    if colour is not None and (action != "background" or not example or file or steps):
        raise ProjectError("--colour requires `example <example> background`")
    if surfaces and (action != "background" or not example or file or steps):
        raise ProjectError("--surface requires `example <example> background`")
    if radius is not None and (action != "canvas" or not example or not box or file or steps):
        raise ProjectError("--radius requires `example <example> canvas --box left,top,right,bottom`")
    if regions is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--regions requires `example <example> layers --layer <name>`")
    if chosen_elements is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--elements requires `example <example> layers --layer <name>`")
    if names is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--names requires `example <example> layers --layer <name>`")
    if typography is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--typography requires `example <example> layers --layer <name>`")
    if design is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--design requires `example <example> layers --layer header|navigation|slicers|figures|chart-area|controls`")
    if palette is not None and (action != "layers" or not example or layer not in ("chart-area", "canvas-chart-area") or file or steps):
        raise ProjectError("--palette requires `example <example> layers --layer chart-area`")
    if action == "measure" and layer and any(value is not None for value in (exclude, add)):
        raise ProjectError("measure --layer cannot combine with layer edits")
    if steps is not None:
        return texts.steps(steps)
    root = catalog_roots.resolve(None, Path.cwd())
    if file:
        added = catalog_examples.add_example(root, file)
        return {**({"already_stored": True} if added.get("already_stored") else {}), **state.state(root, added["example"])}
    if example is None:
        listed = catalog_examples.examples(root)
        if not listed:
            return {"examples": [], "next": texts.following("no_examples", "", "")}
        context = visual_vocabulary.read(root)
        states = [state.locked(root, entry, context) for entry in listed]
        summaries = [
            {
                key: value
                for key, value in item.items()
                if key in ("example", "extension", "shared_utc", "stage", "pending", "unmeasured", "unnamed", "untyped", "undecided", "absent", "reviewed")
            }
            for item in states
        ]
        unfinished = next(
            (
                item
                for item in states
                if item["pending"] or item["unmeasured"] or item["unnamed"] or item["untyped"] or item["undecided"] or not item["reviewed"]
            ),
            None,
        )
        return {"examples": summaries, "next": unfinished["next"] if unfinished else texts.following("all_staged", "", "")}
    entry = staging.entry(root, example)
    with staging.lock(root, entry["example"]):
        if action is None:
            return state.current(root, entry, visual_vocabulary.read(root))
        stage = catalog_examples.example_stage(root, entry["example"])
        stage.mkdir(parents=True, exist_ok=True)
        raw = catalog_examples.example_raw(root, entry)
        if action == "measure":
            return ruler.run(raw, stage, box, crop, raw_image, row, column, layer, profile)
        context = visual_vocabulary.read(root)
        if action == "review":
            result = review.run(stage, context)
        elif action == "render":
            result = layers.render(stage, context)
        elif action == "canvas":
            result = canvas.capture(raw, stage, box, radius)
        elif action == "background":
            result = canvas.background(stage, context, colour, surfaces)
        else:
            result = layers.run(stage, context, layer, box, exclude, add, regions, chosen_elements, names, typography, design, palette)
        current = state.current(root, entry, context)
        if action == "layers" and (
            any((layer, box, exclude, add)) or any(value is not None for value in (regions, chosen_elements, names, typography, design, palette))
        ):
            return {
                "example": entry["example"],
                "stage": current["stage"],
                **result,
                **{
                    name: current[name]
                    for name in (
                        "pending",
                        "unmeasured",
                        "unnamed",
                        "untyped",
                        "undecided",
                        "design_choices",
                        "text_layout",
                        "text_layout_problems",
                        "palette",
                        "slicer_modes",
                        "visual_kinds",
                        "absent",
                        "reviewed",
                        "warnings",
                        "resolved_warnings",
                    )
                },
                **({"font_stacks": current["font_stacks"]} if current.get("font_stacks") else {}),
                **({"control_icons": current["control_icons"], "control_bindings": current["control_bindings"]} if current.get("control_icons") else {}),
                "next": texts.following(
                    "refined_pending"
                    if current["pending"]
                    else "unmeasured"
                    if current["unmeasured"]
                    else "unnamed"
                    if current["unnamed"]
                    else "untyped"
                    if current["untyped"]
                    else "undecided"
                    if current["undecided"]
                    else "refined_warnings"
                    if current["warnings"]
                    else "refined_review",
                    entry["example"],
                    current["stage"],
                    current["pending"],
                    unnamed=current["unnamed"],
                    untyped=current["untyped"],
                    undecided=current["undecided"],
                ),
            }
        return {**result, **current}


def _walkthrough(args) -> bool:
    return args.steps is not None


def register(command) -> None:
    c = command("example", project=False, unscoped=_walkthrough)
    c.arg("example", nargs="?")
    c.arg("action", nargs="?", choices=list(staging.ACTIONS))
    c.arg("--file")
    c.arg("--box", metavar="L,T,R,B")
    c.arg("--regions", metavar="JSON")
    c.arg("--elements", metavar="JSON")
    c.arg("--names", metavar="JSON")
    c.arg("--typography", metavar="JSON")
    c.arg("--design", metavar="JSON")
    c.arg("--palette", metavar="JSON")
    named = ("header", "navigation", "figures", "slicers", "chart-area", "controls")
    c.arg("--layer", choices=[n for name in named for n in (name, f"canvas-{name}")], metavar="NAME")
    c.arg("--add", metavar="L,T,R,B")
    c.arg("--exclude", metavar="L,T,R,B")
    c.arg("--crop", action="store_true")
    c.arg("--raw", action="store_true")
    c.arg("--colour", metavar="#RRGGBB")
    c.arg("--surface", action="append", metavar="JSON")
    c.arg("--radius", type=int, metavar="PIXELS")
    c.arg("--row", type=int, metavar="Y")
    c.arg("--column", type=int, metavar="X")
    c.arg("--profile", choices=("rows", "columns"))
    c.arg("--steps", nargs="?", const="overview", metavar="TOPIC")
    c.arg("--full", action="store_true")


def invoke(args):
    result = run(
        args.example,
        args.action,
        args.file,
        args.box,
        args.layer,
        args.steps,
        args.exclude,
        args.crop,
        args.raw,
        args.row,
        args.column,
        args.add,
        args.colour,
        args.surface,
        args.radius,
        args.regions,
        args.profile,
        args.elements,
        args.names,
        args.typography,
        args.design,
        args.palette,
    )
    return result if args.full else texts.brief(result, args.action, args.layer)
