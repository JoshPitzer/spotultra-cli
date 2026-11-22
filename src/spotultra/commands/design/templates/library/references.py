from copy import deepcopy

from ..... import config
from .....errors import ProjectError
from .....exchange import layout
from .catalog import Catalog

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def report(spec: dict, catalog: Catalog) -> dict:
    if not isinstance(spec, dict) or not isinstance(spec.get("pages"), list) or not spec["pages"]:
        raise ProjectError(_messages()["no_pages"])
    result = deepcopy(spec)
    if "banner" in result:
        result["banner"] = _report_hook(result["banner"], "banner", catalog)
    result["pages"] = [_report_page(page, catalog) for page in result["pages"]]
    return result


def _report_hook(value, name: str, catalog: Catalog):
    if type(value) is not bool:
        raise ProjectError(_messages()["hook_flag"].format(name=name))
    if not value:
        return None
    fixed = catalog.report_defaults.get(name)
    if not isinstance(fixed, str):
        raise ProjectError(_messages()["hook_missing"].format(name=name))
    return fixed


def _report_page(page: dict, catalog: Catalog) -> dict:
    if not isinstance(page, dict):
        raise ProjectError(_messages()["preview_mappings"])
    result = deepcopy(page)
    if "headline" in result:
        result["headline"] = _report_hook(result["headline"], "headline", catalog)
    for section in ("visuals", "figures", "strip", "slicers"):
        if section in result:
            if not isinstance(result[section], list):
                raise ProjectError(_messages()["section_list"].format(section=section))
            result[section] = [_report_reference(value, section, catalog) for value in result[section]]
    if "tooltip" in result:
        result["tooltip"] = _report_page(result["tooltip"], catalog)
    if "views" in result:
        if not isinstance(result["views"], list):
            raise ProjectError(_messages()["views_list"])
        result["views"] = [_report_page(view, catalog) for view in result["views"]]
    return result


def _report_reference(value, section: str, catalog: Catalog):
    if section == "visuals" and isinstance(value, dict) and "text" in value and not (set(value) - {"text", "body", "width"}):
        return deepcopy(value)
    texts, section_key = _messages(), layout.names()["template_library"]["entry"]["section"]
    if not isinstance(value, dict) or not isinstance(value.get("catalog"), str):
        raise ProjectError(texts["reference_fixed"].format(section=section))
    entry = catalog.describe(value["catalog"])
    expected = {"visuals", "components"} if section == "visuals" else {"figures" if section == "strip" else section}
    if entry[section_key] not in expected:
        raise ProjectError(texts["reference_section"].format(section=section, source=entry[section_key]))
    allowed = {"catalog", "width"} if entry[section_key] == "components" else {"catalog"}
    if entry[section_key] == "visuals":
        allowed |= {"title", "subtitle", "width", "labels", "heatmap", "databars"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ProjectError(texts["reference_override"].format(key=unknown[0]))
    if entry[section_key] == "components":
        return {"catalog_component": entry["id"], **({"width": value["width"]} if "width" in value else {})}
    if entry[section_key] == "visuals":
        result = catalog._adapt(entry, entry["id"])
        if "title" in value:
            result[entry["id"]] = value["title"]
        result.update({key: deepcopy(item) for key, item in value.items() if key not in ("catalog", "title")})
        return result
    result = deepcopy(entry["definition"])
    if section == "strip" and not isinstance(result, str):
        raise ProjectError(texts["strip_simple"])
    return result
