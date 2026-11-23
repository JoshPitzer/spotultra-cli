from .... import config
from .. import regions
from .. import theme as theming
from . import objects as object_checks
from . import scalars, text_runs

MESSAGES_PATH = ("messages", "core", "report.yaml")
SCHEMA_PATH = ("report", "theme.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
NULL_STRATEGIES = tuple(config.data(*PBIR_PATH)["gradient_values"]["null_strategies"])
SECTION_KEYS = {kind: tuple(keys) for kind, keys in config.data(*SCHEMA_PATH)["section_keys"].items()}
WORDING = {key: set(names) for key, names in config.data(*SCHEMA_PATH)["wording"].items()}


def style_key_problems(styles: object) -> list[str]:
    if not isinstance(styles, dict) or any(not isinstance(styles.get(k), dict) for k in ("wording", "text_runs", "heatmap", "chart")):
        return []
    texts, member = config.data(*MESSAGES_PATH)["template"], config.data(*PBIR_VALUES_PATH)["styled"]["member"]
    missing_key = config.data(*MESSAGES_PATH)["regions"]["key_missing"]
    out: list[str] = [texts["style_section"].format(kind=kind) for kind in styles if kind not in theming.STYLE_KINDS]
    for kind, section in styles.items():
        if kind in ("wording", "text_runs", "container") or not isinstance(section, dict):
            continue
        allowed = SECTION_KEYS.get(kind, ("objects", "container"))
        out += [texts["style_key"].format(kind=kind, key=key, keys=config.listed(allowed)) for key in section if key not in allowed]
    out += [texts["style_wording"].format(key=key) for key in styles["wording"] if key not in WORDING]
    out += [texts["style_text_run"].format(key=key) for key in styles["text_runs"] if key not in text_runs.TEXT_RUNS]
    if isinstance(styles.get("databars"), dict) and not (isinstance(styles["databars"].get("objects"), dict) and styles["databars"]["objects"]):
        out.append(texts["style_databars"])
    for key in text_runs.TEXT_RUNS:
        run = styles["text_runs"].get(key)
        if isinstance(run, dict):
            out += [texts["style_run_problem"].format(key=key, problem=problem) for problem in text_runs.text_run_problems(run)]
    for kind in theming.STYLE_KINDS:
        section = styles.get(kind)
        if kind in ("wording", "text_runs") or not isinstance(section, dict):
            continue
        for part in ("objects", "container") if kind != "container" else ("",):
            objects = section.get(part) if part else section
            if objects is not None:
                out += object_checks.object_problems(member.format(where=kind, key=part) if part else kind, objects)
    for section in ("heatmap", "chart"):
        for key in ("low", "high"):
            value = styles[section].get(key)
            if value is not None and not (isinstance(value, str) and (theming.SLOT.match(value) or scalars.colour(value))):
                out.append(texts["style_colour"].format(section=section, key=key))
    if isinstance(styles.get("logo"), dict) and styles["logo"].get("scaling") not in regions.SCALINGS:
        out.append(texts["logo_scaling"].format(scalings=config.listed(regions.SCALINGS)))
    for key, allowed in WORDING.items():
        out += [
            texts["style_wording_problem"].format(key=key, problem=p)
            for p in object_checks.placeholder_problems(styles["wording"].get(key), allowed, missing=texts["missing"])
        ]
    out += [texts["style_run_mapping"].format(key=key) for key in text_runs.TEXT_RUNS if not isinstance(styles["text_runs"].get(key), dict)]
    for section in ("heatmap", "chart"):
        if "low" in styles[section] or "high" in styles[section] or section == "heatmap":
            out += [missing_key.format(where=section, key=key) for key in ("low", "high", "nulls") if not styles[section].get(key)]
            if styles[section].get("nulls") and styles[section]["nulls"] not in NULL_STRATEGIES:
                out.append(texts["nulls"].format(section=section, strategies=config.listed(NULL_STRATEGIES)))
    return out
