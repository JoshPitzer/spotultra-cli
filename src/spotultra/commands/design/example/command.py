from .... import config, datafiles
from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.catalog import roots as catalog_roots
from ....core.design import constants
from ....errors import ProjectError
from . import canvas, layers, review, ruler, staging, state, texts

CHART_AREA = constants.CHART_AREA_TARGET


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["command"]


def _output() -> dict:
    return config.data(*datafiles.EXAMPLE_OUTPUT)


def _help() -> dict:
    return config.data(*datafiles.HELP_COMMANDS_EXAMPLE)


def _chart_area() -> tuple[str, str]:
    return staging.targets()[CHART_AREA]["layer"], CHART_AREA


def _layers() -> list[str]:
    actions = _records()["actions"]
    return [name for target, spec in staging.targets().items() if spec["step"] == actions["layers"] for name in (spec["layer"], target)]


def _validated(
    action, example, file, box, layer, steps, exclude, add, colour, surfaces, radius, regions, chosen_elements, names, typography, design, palette
) -> tuple:
    records = _records()
    actions, keys = records["actions"], records["result"]
    example_key = config.data(*datafiles.EXCHANGE_LAYOUT)["example_manifest"]["example"]
    if colour is not None and (action != actions["background"] or not example or file or steps):
        raise ProjectError(_messages()["colour"])
    if surfaces and (action != actions["background"] or not example or file or steps):
        raise ProjectError(_messages()["surface"])
    if radius is not None and (action != actions["canvas"] or not example or not box or file or steps):
        raise ProjectError(_messages()["radius"])
    if regions is not None and (action != actions["layers"] or not example or not layer or file or steps):
        raise ProjectError(_messages()["regions"])
    if chosen_elements is not None and (action != actions["layers"] or not example or not layer or file or steps):
        raise ProjectError(_messages()["elements"])
    if names is not None and (action != actions["layers"] or not example or not layer or file or steps):
        raise ProjectError(_messages()["names"])
    if typography is not None and (action != actions["layers"] or not example or not layer or file or steps):
        raise ProjectError(_messages()["typography"])
    if design is not None and (action != actions["layers"] or not example or not layer or file or steps):
        raise ProjectError(_messages()["design"])
    if palette is not None and (action != actions["layers"] or not example or layer not in _chart_area() or file or steps):
        raise ProjectError(_messages()["palette"])
    if action == actions["measure"] and layer and any(value is not None for value in (exclude, add)):
        raise ProjectError(_messages()["measure_layer"])
    return actions, keys, example_key


def _listing(root, keys) -> dict:
    listed = catalog_examples.examples(root)
    if not listed:
        return {keys["examples"]: [], keys["next"]: texts.following("no_examples", "", "")}
    context = visual_vocabulary.read(root)
    states = [state.locked(root, entry, context) for entry in listed]
    shown = _output()["summary"]
    summaries = [{key: value for key, value in item.items() if key in shown} for item in states]
    unfinished = next(
        (
            item
            for item in states
            if item[keys["pending"]]
            or item[keys["unmeasured"]]
            or item[keys["unnamed"]]
            or item[keys["untyped"]]
            or item[keys["undecided"]]
            or not item[keys["reviewed"]]
        ),
        None,
    )
    return {keys["examples"]: summaries, keys["next"]: unfinished[keys["next"]] if unfinished else texts.following("all_staged", "", "")}


def _refined(result, current, entry, example_key, keys) -> dict:
    return {
        keys["example"]: entry[example_key],
        keys["stage"]: current[keys["stage"]],
        **result,
        **{name: current[name] for name in _output()["refined"]},
        **({keys["font_stacks"]: current[keys["font_stacks"]]} if current.get(keys["font_stacks"]) else {}),
        **(
            {keys["control_icons"]: current[keys["control_icons"]], keys["control_bindings"]: current[keys["control_bindings"]]}
            if current.get(keys["control_icons"])
            else {}
        ),
        keys["next"]: texts.following(
            "refined_pending"
            if current[keys["pending"]]
            else "unmeasured"
            if current[keys["unmeasured"]]
            else "unnamed"
            if current[keys["unnamed"]]
            else "untyped"
            if current[keys["untyped"]]
            else "undecided"
            if current[keys["undecided"]]
            else "refined_warnings"
            if current[keys["warnings"]]
            else "refined_review",
            entry[example_key],
            current[keys["stage"]],
            current[keys["pending"]],
            unnamed=current[keys["unnamed"]],
            untyped=current[keys["untyped"]],
            undecided=current[keys["undecided"]],
        ),
    }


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
    actions, keys, example_key = _validated(
        action, example, file, box, layer, steps, exclude, add, colour, surfaces, radius, regions, chosen_elements, names, typography, design, palette
    )
    if steps is not None:
        return texts.steps(steps)
    root = catalog_roots.catalog_root()
    if file:
        added = catalog_examples.add_example(root, file)
        return {**({keys["already_stored"]: True} if added.get("already_stored") else {}), **state.state(root, added[example_key])}
    if example is None:
        return _listing(root, keys)
    entry = staging.entry(root, example)
    with staging.lock(root, entry[example_key]):
        if action is None:
            return state.current(root, entry, visual_vocabulary.read(root))
        stage = catalog_examples.example_stage(root, entry[example_key])
        stage.mkdir(parents=True, exist_ok=True)
        raw = catalog_examples.example_raw(root, entry)
        if action == actions["measure"]:
            return ruler.run(raw, stage, box, crop, raw_image, row, column, layer, profile)
        context = visual_vocabulary.read(root)
        if action == actions["review"]:
            result = review.run(stage, context)
        elif action == actions["render"]:
            result = layers.render(stage, context)
        elif action == actions["canvas"]:
            result = canvas.capture(raw, stage, box, radius)
        elif action == actions["background"]:
            result = canvas.background(stage, context, colour, surfaces)
        else:
            result = layers.run(stage, context, layer, box, exclude, add, regions, chosen_elements, names, typography, design, palette)
        current = state.current(root, entry, context)
        if action == actions["layers"] and (
            any((layer, box, exclude, add)) or any(value is not None for value in (regions, chosen_elements, names, typography, design, palette))
        ):
            return _refined(result, current, entry, example_key, keys)
        return {**result, **current}


def register(command) -> None:
    c = command("example", project=False)
    found = _help()
    options, metavars = found["options"], found["metavars"]

    def flag(name: str, **kwargs) -> None:
        c.arg(options[name], dest=name, **kwargs)

    c.arg(options["example"], nargs="?")
    c.arg(options["action"], nargs="?", choices=list(staging.ACTIONS))
    flag("file")
    flag("box", metavar=metavars["box"])
    flag("regions", metavar=metavars["regions"])
    flag("elements", metavar=metavars["elements"])
    flag("names", metavar=metavars["names"])
    flag("typography", metavar=metavars["typography"])
    flag("design", metavar=metavars["design"])
    flag("palette", metavar=metavars["palette"])
    flag("layer", choices=_layers(), metavar=metavars["layer"])
    flag("add", metavar=metavars["add"])
    flag("exclude", metavar=metavars["exclude"])
    flag("crop", action="store_true")
    flag("raw", action="store_true")
    flag("colour", metavar=metavars["colour"])
    flag("surface", action="append", metavar=metavars["surface"])
    flag("radius", type=int, metavar=metavars["radius"])
    flag("row", type=int, metavar=metavars["row"])
    flag("column", type=int, metavar=metavars["column"])
    flag("profile", choices=tuple(_records()["profile_axes"].values()))
    flag("steps", nargs="?", const=found["defaults"]["steps"], metavar=metavars["steps"])
    flag("full", action="store_true")


def invoke(args):
    options = _help()["options"]
    result = run(
        getattr(args, options["example"]),
        getattr(args, options["action"]),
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
    return result if args.full else texts.brief(result, getattr(args, options["action"]), args.layer)
