from .... import config, datafiles
from .. import regions
from .. import theme as theming
from . import files as file_checks
from . import rules as rule_checks
from . import slot_content, slot_data, text_runs
from . import styles as style_checks


def template_problems(template: dict, override: dict | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    texts = config.data(*datafiles.MESSAGES_CORE_REPORT)["template"]
    theme, layout = template.get("theme"), template.get("layout")
    if not isinstance(theme, dict):
        return [("theme", config.data(*datafiles.MESSAGES_CORE_REPORT)["regions"]["layout_mapping"])]
    found += [("theme", texts["theme_key"].format(key=key, keys=config.listed(theming.THEME_KEYS))) for key in theme if key not in theming.THEME_KEYS]
    if override:
        found += [
            ("theme", texts["override_key"].format(key=key, keys=config.listed(theming.THEME_KEYS))) for key in override if key not in theming.OVERRIDE_KEYS
        ]
    if not isinstance(layout, dict):
        found.append(("layout", config.data(*datafiles.MESSAGES_CORE_REPORT)["regions"]["layout_mapping"]))
    if found:
        return found
    values = theming.values_of(theme, layout, override)
    found += [("theme", p) for p in file_checks.theme_problems(values)]
    found += [("layout", p) for p in regions.problems(values["layout"])]
    found += [("visuals", p) for p in file_checks.visual_entry_problems(template.get("visuals"))]
    found += [("rules", p) for p in rule_checks.rule_key_problems(template.get("rules"), values)]
    found += [("styles", p) for p in style_checks.style_key_problems(template.get("styles"))]
    found += [("layout", p) for p in slot_data.slicer_problems(values["layout"], template.get("rules"), values)]
    found += [("layout", p) for p in slot_content.figure_problems(values["layout"], values)]
    found += [("layout", p) for p in slot_data.visual_problems(values["layout"], values, template.get("visuals"))]
    found += [("layout", p) for p in slot_content.control_problems(values["layout"], values)]
    found += [("layout", p) for p in slot_content.header_problems(values["layout"], values)]
    for index, slot in enumerate(values["layout"].get("slots") or []):
        nav = slot.get("navigation") if isinstance(slot, dict) else None
        if isinstance(nav, dict) and isinstance(nav.get("label"), dict):
            found.extend(
                ("layout", texts["navigation_typography"].format(index=index, problem=problem))
                for problem in text_runs.text_run_problems(nav["label"].get("typography"), require_typography=True)
            )
    if not any(kind in ("theme", "layout") for kind, _ in found):
        found += [("layout", p) for p in file_checks.background_problems(values)]
        found += file_checks.asset_problems(values, template.get("assets") or {})
        found += [("power-bi-theme", p) for p in theming.problems(template.get("power-bi-theme"), values)]
        found += [("styles", p) for p in theming.style_problems(template.get("styles"), values)]
    return found
