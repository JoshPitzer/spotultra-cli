from pathlib import Path

from ....core.catalog import inventory as catalog_inventory
from ....core.catalog import layout as catalog_layout
from ....exchange import layout


def plan(found: dict) -> tuple[str, dict]:
    names = layout.names()
    report_keys, listing = names["catalog_report"], names["requirement_listing"]
    if not found.get(report_keys["catalog"]):
        return "no_catalog", {}
    if not found.get(report_keys["requirements"]):
        return "no_requirement", {}
    for r in found[report_keys["requirements"]]:
        context = {"requirement": r[listing["requirement"]], "title": r.get(listing["name"]) or r[listing["requirement"]]}
        chosen = _source_step(r, report_keys, listing, context) or _project_step(found, r, report_keys, listing, context)
        if chosen:
            return chosen
    return "built", {}


def _source_step(r, report_keys, listing, context) -> tuple[str, dict] | None:
    if not r.get(listing["documents"]):
        return "no_raw", context
    if not r[report_keys["data_sources"]]:
        return "no_data_source", context
    needing = [d for d in r[report_keys["data_sources"]] if not d[report_keys["no_connection"]]]
    unconnected = [d[report_keys["name"]] for d in needing if not d[report_keys["connections"]]]
    if unconnected:
        return "no_connection", {**context, "data_source": ", ".join(unconnected)}
    unprofiled = [d for d in needing if not any(c[report_keys["profile"]] for c in d[report_keys["connections"]])]
    if unprofiled:
        return "no_profile", {
            **context,
            "data_source": unprofiled[0][report_keys["name"]],
            "connections": ", ".join(c[report_keys["connection"]] for c in unprofiled[0][report_keys["connections"]]),
        }
    undocumented = [d[report_keys["name"]] for d in r[report_keys["data_sources"]] if not d[report_keys["documents"]]]
    if undocumented:
        return "no_source_documentation", {**context, "undocumented": ", ".join(undocumented)}


def _project_step(found, r, report_keys, listing, context) -> tuple[str, dict] | None:
    projects = r[report_keys["projects"]]
    models, reports = projects[catalog_layout.SEMANTIC_MODELS_DIR], projects[catalog_layout.INTERACTIVE_REPORTS_DIR]
    if not models:
        return "no_project", {
            **context,
            "next_project": {
                report_keys["requirement"]: r[listing["requirement"]],
                report_keys["name"]: context["title"],
                report_keys["kind"]: catalog_layout.SEMANTIC_MODELS_DIR,
            },
        }
    unbuilt = [p for p in models if not p[report_keys["built"]]]
    if unbuilt:
        return "build", {**context, "project": unbuilt[0][report_keys["folder"]], "evidence": unbuilt[0][report_keys["evidence"]]}
    if not reports:
        model, workspace, label = catalog_inventory.deployed_model(Path(found[report_keys["catalog"]]), models[0][report_keys["project"]])
        proposal = {
            report_keys["requirement"]: r[listing["requirement"]],
            report_keys["name"]: context["title"],
            report_keys["kind"]: catalog_layout.INTERACTIVE_REPORTS_DIR,
            report_keys["model"]: model,
            report_keys["workspace"]: workspace,
            report_keys["model_name"]: label,
        }
        words = layout.texts()["catalog_placeholders"]
        return "no_report_project", {
            **context,
            "model": model or words["model"],
            "workspace": workspace or words["workspace"],
            "model_name": label or words["model_name"],
            "next_project": proposal,
        }
    unbuilt = [p for p in reports if not p[report_keys["built"]]]
    if unbuilt:
        return "build", {**context, "project": unbuilt[0][report_keys["folder"]], "evidence": unbuilt[0][report_keys["evidence"]]}
