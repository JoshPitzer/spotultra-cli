import json
from pathlib import Path

from ..core.project import WORK_DIR, Project

REMEDIATION_FILE = "remediation.json"
KINDS = {
    "refresh": "the model did not refresh: a Power Query or data source error",
    "column": "a calculated column failed to evaluate",
    "measure": "a measure failed to evaluate",
    "visual": "a visual's query failed",
    "check": "a check evaluated to a value other than expected",
    "check-error": "a check could not be evaluated: its DAX or a measure it uses failed",
}


def build(result: dict) -> dict:
    failures = []
    model = result.get("model") or {}
    refresh = model.get("refresh") or {}
    if refresh and refresh.get("status") not in (None, "Completed"):
        failures.append(_failure("refresh", "tester", model.get("model", ""), refresh.get("error") or refresh.get("status", "")))
    checks = result.get("checks") or {}
    for ref, error in (checks.get("column_errors") or {}).items():
        failures.append(_failure("column", "tester", ref, error))
    for ref, error in (checks.get("measure_errors") or {}).items():
        failures.append(_failure("measure", "tester", ref, error))
    for c in checks.get("failed") or []:
        detail = c.get("detail") or f"got {c.get('got')!r}, expected {c.get('expect')!r}"
        if c.get("status") == "error":
            failures.append({**_failure("check-error", "tester", c["name"], detail), "source": c.get("source")})
        else:
            failures.append({**_failure("check", c.get("owner") or "modeler", c["name"], detail), "source": c.get("source")})
    verify = result.get("verify") or {}
    visuals = verify.get("visuals") or {}
    for entry in visuals.get("errors") or []:
        failures.append(
            _failure(
                "visual",
                "report-builder",
                entry if isinstance(entry, str) else entry.get("visual", ""),
                "" if isinstance(entry, str) else entry.get("detail", ""),
            )
        )
    owned: dict[str, int] = {}
    for f in failures:
        owned[f["owner"]] = owned.get(f["owner"], 0) + 1
    return {
        "failures": failures,
        "owned": owned,
        "kinds": KINDS,
        "rule": "owner follows the kind of failure; a wrong check value is routed by the check's source, a check that cannot evaluate is an engine failure",
    }


def save(project: Project, folder: str | Path | None, summary: dict) -> Path:
    targets = [project.path(WORK_DIR) / REMEDIATION_FILE] + ([Path(folder) / REMEDIATION_FILE] if folder else [])
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    return targets[-1]


def _failure(kind: str, owner: str, ref: str, detail: str) -> dict:
    return {"kind": kind, "owner": owner, "ref": ref, "detail": " ".join(str(detail).split())[:300]}
