from .... import config, datafiles


def _keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["page"]


def _named(group: str) -> list[str]:
    given = _keys()
    return [given[name] for name in given[group]]


REPORT_KEYS = set(_named("report_keys"))
PAGE_KEYS = set(_named("page_keys"))
FIGURE_KEYS = tuple(_named("figure_keys"))
TOOLTIP_KEYS = set(_named("tooltip_keys"))
VIEW_KEYS = set(_named("view_keys"))
GONE = {key: _texts()["retired"][name] for name, key in _keys()["retired"].items()}


def gone(key: str) -> str:
    return _texts()["gone"].format(reason=GONE[key]) if key in GONE else ""


def unknown(container: dict, allowed: set[str]) -> list[str]:
    return [str(key) for key in container if key not in allowed]
