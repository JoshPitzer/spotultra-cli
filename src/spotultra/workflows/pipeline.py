from pathlib import Path

from .. import config
from ..core import specyaml
from ..core.project import CHECKS_FILE, MODEL_FILE, PROFILE_FILE, REPORT_FILE, Project
from ..errors import ProjectError, SpecError
from .publish import load_model, model_for_report

BRIEF_DIR = "brief"
MODEL_BRIEF = "model-brief.yaml"
REPORT_BRIEF = "report-brief.yaml"
DICTIONARY_FILE = "dictionary.md"
ROLES = ("orchestrator", "modeler", "tester", "report-builder")

PHASES = [
    {
        "phase": 1,
        "role": "orchestrator",
        "does": "init the project, run discover, provision the modeler, then the tester and the report-builder together, check each done criterion",
        "reads": ["the operator brief (source, workspace, requirement location)", PROFILE_FILE],
        "writes": ["spotultra.yaml", PROFILE_FILE, "evidence/"],
        "done": "every later phase reports done and `spotultra ship` wrote evidence with no failures owned by any role",
    },
    {
        "phase": 2,
        "role": "modeler",
        "does": "read the business requirement, then only the source documents it needs, and write the model, its checks and the report brief",
        "reads": ["the business requirement", "the source documentation", PROFILE_FILE, "`spotultra guide`"],
        "writes": [MODEL_FILE, CHECKS_FILE, f"{BRIEF_DIR}/{REPORT_BRIEF}", DICTIONARY_FILE],
        "done": "`spotultra check` passes with no warnings about row-level calculated columns or the number of checks, `spotultra brief check` passes, "
        "and `spotultra dictionary` is written",
    },
    {
        "phase": 3,
        "role": "tester",
        "does": "ship the model, remediate every failure owned by tester through `spotultra edit` operations, report the rest; runs alongside phase 4",
        "reads": [CHECKS_FILE, DICTIONARY_FILE, "remediation.json"],
        "writes": ["edits to model.yaml through `spotultra edit` only", f"fixes to {CHECKS_FILE}"],
        "done": "`spotultra ship --until model` leaves no failure owned by tester in remediation.json; failures owned by modeler are reported back",
    },
    {
        "phase": 4,
        "role": "report-builder",
        "does": "in its own report project (`init --model`), write report.yaml from the report brief and the dictionary while the tester ships; "
        "ship once the model is shipped; fix visual errors",
        "reads": [f"{BRIEF_DIR}/{REPORT_BRIEF}", DICTIONARY_FILE, "`spotultra guide -p .`"],
        "writes": [REPORT_FILE],
        "done": "`spotultra ship` in the report project reports no visual errors and no failure owned by report-builder",
    },
]

_MODEL_BRIEF_KEYS = {"requirement", "entities", "measures", "code_sets", "dates", "freshness", "control_totals", "decisions", "questions"}
_ENTITY_KEYS = {"source", "grain", "key", "scope", "columns", "notes"}
_MEASURE_KEYS = {"name", "formula", "grain", "date_basis", "unit", "source", "notes"}
_CONTROL_KEYS = {"name", "expect", "where", "expression", "tolerance"}
_DECISION_KEYS = {"about", "decision", "evidence"}
_REPORT_BRIEF_KEYS = {"requirement", "audiences", "pages", "banner", "defaults", "notes"}
_PAGE_KEYS = {"name", "questions", "measures", "dimensions", "filters", "defaults", "notes"}


def plan(project_dir: str | None = None) -> str:
    lines = [
        "# SpotUltra build pipeline",
        "",
        "One agent following `spotultra guide` builds a model and report alone; that is the default. The pipeline below splits the work "
        "across roles when the operator asks for it. It is a production build (`workflow: production`): the modeler writes checks.yaml "
        "before the tester ships; a prototype for user review is one agent's job. Each role reads only what its row lists and reaches "
        "SpotUltra through the CLI. "
        "Print a role's instruction with `spotultra role <name>`.",
        "",
    ]
    lines += ["| phase | role | does | reads | writes | done when |", "|---|---|---|---|---|---|"]
    for p in PHASES:
        lines.append(f"| {p['phase']} | {p['role']} | {p['does']} | {'; '.join(p['reads'])} | {'; '.join(p['writes'])} | {p['done']} |")
    lines += [
        "",
        "Phases 3 and 4 run at the same time: the report-builder works in a report project of its own (`spotultra init --model <name>` next to "
        "the model project), writes and checks report.yaml while the tester ships the model, and ships when the orchestrator says the model is "
        "shipped. The only handoffs are files SpotUltra validates: "
        f"model.yaml and checks.yaml (`check`), {BRIEF_DIR}/{REPORT_BRIEF} (`brief check`), {DICTIONARY_FILE} (`dictionary`) and remediation.json (`ship`).",
        "",
        "Failure ownership (`remediation.json`, written by `ship`): refresh, column and measure errors, checks that could not evaluate, "
        "and wrong values on checks with source documentation or structural go to tester; visual errors go to report-builder; wrong "
        "values on checks with source requirement go to modeler as revision requests. The owner is decided by the failure's kind "
        "and the check's source, never by the agent.",
    ]
    if project_dir:
        lines += ["", "## This project", ""] + [f"- {line}" for line in status(project_dir)]
    return "\n".join(lines) + "\n"


def status(project_dir: str) -> list[str]:
    root = Path(project_dir)
    out = []
    for label, rel in (
        ("model", MODEL_FILE),
        ("checks", CHECKS_FILE),
        ("report brief", f"{BRIEF_DIR}/{REPORT_BRIEF}"),
        ("dictionary", DICTIONARY_FILE),
        ("report", REPORT_FILE),
    ):
        out.append(f"{label}: {'present' if (root / rel).exists() else 'missing'} ({rel})")
    return out


def role(name: str) -> str:
    if name not in ROLES:
        raise ProjectError(f"unknown role '{name}'; roles: {', '.join(ROLES)}")
    path = config.data_root() / "roles" / f"{name}.md"
    if not path.exists():
        raise ProjectError(f"role instruction missing: {path}")
    return path.read_text()


def brief_check(project: Project) -> dict:
    errors: list[str] = []
    model_path, report_path = project.path(BRIEF_DIR) / MODEL_BRIEF, project.path(BRIEF_DIR) / REPORT_BRIEF
    report = _mapping(report_path, errors)
    model = _mapping(model_path, errors) if model_path.exists() else None
    result: dict = {}
    if model is not None:
        errors += _model_brief(model, model_path)
        result["model_brief"] = {
            "entities": len(model.get("entities") or {}),
            "measures": len(model.get("measures") or []),
            "control_totals": len(model.get("control_totals") or []),
            "decisions": len(model.get("decisions") or []),
            "questions": len(model.get("questions") or []),
        }
    if report is not None:
        known = _known_measures(project, model)
        errors += _report_brief(report, report_path, known)
        result["report_brief"] = {"pages": len(report.get("pages") or []), "measures_checked_against": known[0]}
    if errors:
        raise SpecError("\n".join(dict.fromkeys(errors)))
    return result


def _known_measures(project: Project, model_brief: dict | None) -> tuple[str, set[str]]:
    if project.path(MODEL_FILE).exists():
        try:
            model, _ = load_model(project)
            return MODEL_FILE, set(model.measures())
        except SpecError:
            pass
    if model_brief:
        return MODEL_BRIEF, {specyaml.raw(m, "name") for m in model_brief.get("measures") or [] if isinstance(m, dict) and "name" in m}
    return "nothing", set()


def dictionary(project: Project) -> dict:
    model, found = model_for_report(project)
    formats = found is None
    lines = [
        f"# Model dictionary: {model.name}",
        "",
        "Visible tables, columns and measures with their descriptions, for report authoring. Hidden objects and expressions are omitted.",
        "",
    ]
    for t in model.tables:
        if t.hidden and not any(not m.hidden for m in t.measures):
            continue
        visible = [c for c in t.columns if not c.hidden]
        if not t.hidden and visible:
            lines += [f"## {t.name}" + (f": {t.desc}" if t.desc else ""), "", "| column | type | description |", "|---|---|---|"]
            lines += [f"| {c.name} | {c.type} | {c.desc or ''} |" for c in visible] + [""]
    measures = [(t.name, m) for t in model.tables for m in t.measures if not m.hidden]
    if measures and formats:
        lines += ["## Measures", "", "| measure | format | folder | description |", "|---|---|---|---|"]
        lines += [f"| {m.name} | {m.format or ''} | {m.folder or ''} | {m.desc or ''} |" for _, m in measures] + [""]
    elif measures:
        lines += ["## Measures", "", "| measure | folder | description |", "|---|---|---|"]
        lines += [f"| {m.name} | {m.folder or ''} | {m.desc or ''} |" for _, m in measures] + [""]
    if model.relationships:
        lines += ["## Relationships", ""]
        lines += [f"- {r.from_table}[{r.from_column}] -> {r.to_table}[{r.to_column}]" + ("" if r.active else " (inactive)") for r in model.relationships] + [""]
    text = "\n".join(lines)
    project.path(DICTIONARY_FILE).write_text(text)
    return {
        "dictionary": str(project.path(DICTIONARY_FILE)),
        "tables": sum(1 for t in model.tables if not t.hidden and any(not c.hidden for c in t.columns)),
        "measures": len(measures),
        "chars": len(text),
    }


def _mapping(path: Path, errors: list[str]) -> dict | None:
    if not path.exists():
        errors.append(f"{path}: missing")
        return None
    data = specyaml.load(path)
    if not isinstance(data, dict):
        errors.append(f"{path}: a mapping")
        return None
    return data


def _model_brief(b: dict, path: Path) -> list[str]:
    out = [f"{path}: unknown key {k}; keys: {sorted(_MODEL_BRIEF_KEYS)}" for k in set(b) - _MODEL_BRIEF_KEYS]
    if not specyaml.raw(b, "requirement"):
        out.append(f"{path}: requirement: a one-line name of the business requirement")
    entities = b.get("entities")
    if not isinstance(entities, dict) or not entities:
        out.append(f"{path}: entities: a mapping of entity name to {{source, grain, key, scope, columns}}")
    else:
        for name, e in entities.items():
            if not isinstance(e, dict):
                out.append(f"{path}: entity {name}: a mapping")
                continue
            out += [f"{path}: entity {name}: unknown key {k}" for k in set(e) - _ENTITY_KEYS]
            for k in ("source", "grain", "key"):
                if k not in e:
                    out.append(f"{path}: entity {name}: needs {k}")
    measures = b.get("measures")
    if not isinstance(measures, list) or not measures:
        out.append(f"{path}: measures: a list of {{name, formula, grain, date_basis, unit, source}}")
    else:
        for i, m in enumerate(measures):
            if not isinstance(m, dict) or "name" not in m:
                out.append(f"{path}: measure {i + 1}: needs a name")
                continue
            out += [f"{path}: measure {m['name']}: unknown key {k}" for k in set(m) - _MEASURE_KEYS]
            for k in ("formula", "grain", "source"):
                if k not in m:
                    out.append(f"{path}: measure {m['name']}: needs {k}")
            if "source" in m and specyaml.raw(m, "source") not in ("requirement", "documentation"):
                out.append(f"{path}: measure {m['name']}: source is requirement or documentation")
    for i, c in enumerate(b.get("control_totals") or []):
        if not isinstance(c, dict) or not {"name", "expect", "where"} <= set(c):
            out.append(f"{path}: control total {i + 1}: needs name, expect and where (the document that states it)")
        elif set(c) - _CONTROL_KEYS:
            out.append(f"{path}: control total {c['name']}: unknown key {sorted(set(c) - _CONTROL_KEYS)}")
    for i, d in enumerate(b.get("decisions") or []):
        if not isinstance(d, dict) or not {"about", "decision"} <= set(d):
            out.append(f"{path}: decision {i + 1}: needs about and decision (and evidence)")
    if "freshness" in b and not isinstance(b["freshness"], (dict, str)):
        out.append(f"{path}: freshness: the as-of rule, as text or {{as_of, evidence}}")
    return out


def _report_brief(b: dict, path: Path, known: tuple[str, set[str]]) -> list[str]:
    out = [f"{path}: unknown key {k}; keys: {sorted(_REPORT_BRIEF_KEYS)}" for k in set(b) - _REPORT_BRIEF_KEYS]
    pages = b.get("pages")
    if not isinstance(pages, list) or not pages:
        out.append(f"{path}: pages: a list of {{name, questions, measures, dimensions, filters}}")
        return out
    label, names = known
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or "name" not in p:
            out.append(f"{path}: page {i + 1}: needs a name")
            continue
        out += [f"{path}: page {p['name']}: unknown key {k}" for k in set(p) - _PAGE_KEYS]
        for k in ("questions", "measures"):
            if not p.get(k):
                out.append(f"{path}: page {p['name']}: needs {k}")
        if names:
            for m in p.get("measures") or []:
                if str(m) not in names:
                    out.append(f"{path}: page {p['name']}: measure '{m}' is not in {label}")
    return out
