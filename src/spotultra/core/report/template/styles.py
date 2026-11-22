from .... import config
from .. import regions
from .. import theme as theming
from . import objects as object_checks
from . import scalars, text_runs

MESSAGES_PATH = ("messages", "core", "report.yaml")
NULL_STRATEGIES = ("asZero", "asNull")
SECTION_KEYS = {"heatmap": ("objects", "low", "high", "nulls"), "chart": ("objects", "container", "low", "high", "nulls"), "logo": ("container", "scaling")}
WORDING = {
    "open_button_label": {"name"},
    "view_button": {"label"},
    "view_button_active": {"label"},
    "open_button": {"name"},
    "back_button": {"name"},
    "back_button_tooltip": {"name"},
    "tooltip_page": {"name"},
    "overflow_view": {"n"},
    "overflow_page": {"name", "n"},
}


def style_key_problems(styles: object) -> list[str]:
    if not isinstance(styles, dict) or any(not isinstance(styles.get(k), dict) for k in ("wording", "text_runs", "heatmap", "chart")):
        return []
    out: list[str] = [f"`{kind}` is not a styles section the writer reads" for kind in styles if kind not in theming.STYLE_KINDS]
    for kind, section in styles.items():
        if kind in ("wording", "text_runs", "container") or not isinstance(section, dict):
            continue
        allowed = SECTION_KEYS.get(kind, ("objects", "container"))
        out += [
            config.data(*MESSAGES_PATH)["template"]["style_key"].format(kind=kind, key=key, keys=config.listed(allowed))
            for key in section
            if key not in allowed
        ]
    out += [f"`wording.{key}` is not a wording the writer uses" for key in styles["wording"] if key not in WORDING]
    out += [f"`text_runs.{key}` is not a text run the writer uses" for key in styles["text_runs"] if key not in text_runs.TEXT_RUNS]
    if isinstance(styles.get("databars"), dict) and not (isinstance(styles["databars"].get("objects"), dict) and styles["databars"]["objects"]):
        out.append("`databars.objects` must hold the column formatting the writer binds per measure")
    for key in text_runs.TEXT_RUNS:
        run = styles["text_runs"].get(key)
        if isinstance(run, dict):
            out += [f"`text_runs.{key}{problem}" for problem in text_runs.text_run_problems(run)]
    for kind in theming.STYLE_KINDS:
        section = styles.get(kind)
        if kind in ("wording", "text_runs") or not isinstance(section, dict):
            continue
        for part in ("objects", "container") if kind != "container" else ("",):
            objects = section.get(part) if part else section
            if objects is not None:
                out += object_checks.object_problems(f"{kind}{'.' + part if part else ''}", objects)
    for section in ("heatmap", "chart"):
        for key in ("low", "high"):
            value = styles[section].get(key)
            if value is not None and not (isinstance(value, str) and (theming.SLOT.match(value) or scalars.colour(value))):
                out.append(f"`{section}.{key}` must be a colour or a slot")
    if isinstance(styles.get("logo"), dict) and styles["logo"].get("scaling") not in regions.SCALINGS:
        out.append(config.data(*MESSAGES_PATH)["template"]["logo_scaling"].format(scalings=config.listed(regions.SCALINGS)))
    for key, allowed in WORDING.items():
        out += [f"`wording.{key}`{p}" for p in object_checks.placeholder_problems(styles["wording"].get(key), allowed, missing=" is missing")]
    out += [f"`text_runs.{key}` must be a mapping of text style" for key in text_runs.TEXT_RUNS if not isinstance(styles["text_runs"].get(key), dict)]
    for section in ("heatmap", "chart"):
        if "low" in styles[section] or "high" in styles[section] or section == "heatmap":
            out += [f"`{section}.{key}` is missing" for key in ("low", "high", "nulls") if not styles[section].get(key)]
            if styles[section].get("nulls") and styles[section]["nulls"] not in NULL_STRATEGIES:
                out.append(config.data(*MESSAGES_PATH)["template"]["nulls"].format(section=section, strategies=config.listed(NULL_STRATEGIES)))
    return out
