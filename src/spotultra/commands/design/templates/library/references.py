from copy import deepcopy

from ..... import config
from .....errors import ProjectError
from .catalog import Catalog

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def report(spec: dict, catalog: Catalog) -> dict:
    if not isinstance(spec, dict) or not isinstance(spec.get("pages"), list) or not spec["pages"]:
        raise ProjectError("preview composition needs a nonempty pages list")
    result = deepcopy(spec)
    if "banner" in result:
        result["banner"] = _report_hook(result["banner"], "banner", catalog)
    result["pages"] = [_report_page(page, catalog) for page in result["pages"]]
    return result


def _report_hook(value, name: str, catalog: Catalog):
    if type(value) is not bool:
        raise ProjectError(f"preview {name} is true or false; its fixed measure belongs in catalog report_defaults")
    if not value:
        return None
    fixed = catalog.report_defaults.get(name)
    if not isinstance(fixed, str):
        raise ProjectError(f"the prebound catalog has no fixed {name} measure")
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
                raise ProjectError(f"preview {section} must be a list of catalog references")
            result[section] = [_report_reference(value, section, catalog) for value in result[section]]
    if "tooltip" in result:
        result["tooltip"] = _report_page(result["tooltip"], catalog)
    if "views" in result:
        if not isinstance(result["views"], list):
            raise ProjectError("preview views must be a list")
        result["views"] = [_report_page(view, catalog) for view in result["views"]]
    return result


def _report_reference(value, section: str, catalog: Catalog):
    if section == "visuals" and isinstance(value, dict) and "text" in value and not (set(value) - {"text", "body", "width"}):
        return deepcopy(value)
    if not isinstance(value, dict) or not isinstance(value.get("catalog"), str):
        raise ProjectError(f"preview {section} entries must select a fixed catalog reference")
    entry = catalog.describe(value["catalog"])
    expected = {"visuals", "components"} if section == "visuals" else {"figures" if section == "strip" else section}
    if entry["section"] not in expected:
        raise ProjectError(f"preview {section} cannot use a catalog entry from {entry['section']}")
    allowed = {"catalog", "width"} if entry["section"] == "components" else {"catalog"}
    if entry["section"] == "visuals":
        allowed |= {"title", "subtitle", "width", "labels", "heatmap", "databars"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ProjectError(f"preview catalog reference cannot override {unknown[0]}; model bindings stay in the catalog")
    if entry["section"] == "components":
        return {"catalog_component": entry["id"], **({"width": value["width"]} if "width" in value else {})}
    if entry["section"] == "visuals":
        result = catalog._adapt(entry, entry["id"])
        if "title" in value:
            result[entry["id"]] = value["title"]
        result.update({key: deepcopy(item) for key, item in value.items() if key not in ("catalog", "title")})
        return result
    result = deepcopy(entry["definition"])
    if section == "strip" and not isinstance(result, str):
        raise ProjectError("preview strip references must select simple catalog figures without context or trends")
    return result
