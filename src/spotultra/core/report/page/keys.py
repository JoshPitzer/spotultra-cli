REPORT_KEYS = {"name", "banner", "pages"}
PAGE_KEYS = {
    "name",
    "subtitle",
    "headline",
    "filters",
    "slicers",
    "figures",
    "strip",
    "visuals",
    "views",
    "open",
    "tooltip",
    "drillthrough",
    "hidden",
    "controls",
    "headers",
}
FIGURE_KEYS = ("figures", "strip")
TOOLTIP_KEYS = {"figures", "visuals"}
VIEW_KEYS = {"name", "visuals"}
GONE = {
    "rows": "list `slicers`, `figures`, `strip` and `visuals` on the page; the template arranges them",
    "cards": "the page key is `figures`",
    "height": "the template sizes rows",
    "theme": "the template owns the look; a project's `theme:` override lives in spotultra.yaml",
    "size": "the template's canvas sets the page size",
}


def gone(key: str) -> str:
    return f"; {GONE[key]}" if key in GONE else ""


def unknown(container: dict, allowed: set[str]) -> list[str]:
    return [str(key) for key in container if key not in allowed]
