import json
from pathlib import Path

from ... import config
from ...core.project import Project
from ...exchange import layout

MESSAGES = ("messages", "develop.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES)


def build(result: dict) -> dict:
    names, texts = layout.names(), _texts()["remediation"]
    keys, shown, checked, members = names["remediation"], names["result"], names["verify"], names["members"]
    codes = keys["codes"]
    failures = []
    model = result.get(shown["model"]) or {}
    refresh = model.get(shown["refresh"]) or {}
    if refresh and refresh.get(members["refresh_status"]) not in (None, *members["refresh_succeeded"]):
        error = refresh.get(members["refresh_error"]) or refresh.get(members["refresh_status"], "")
        failures.append(_failure(codes["refresh"], model.get(shown["model"], ""), error))
    checks = result.get(shown["checks"]) or {}
    for ref, error in (checks.get(checked["column_errors"]) or {}).items():
        failures.append(_failure(codes["column"], ref, error))
    for ref, error in (checks.get(checked["measure_errors"]) or {}).items():
        failures.append(_failure(codes["measure"], ref, error))
    for c in checks.get(checked["failed"]) or []:
        detail = c.get(checked["detail"]) or texts["expected"].format(got=c.get(checked["got"]), expect=c.get(checked["expect"]))
        if c.get(checked["status"]) == checked["error_status"]:
            failures.append({**_failure(codes["check_error"], c[checked["name"]], detail), keys["source"]: c.get(checked["source"])})
        else:
            failures.append({**_failure(codes["check"], c[checked["name"]], detail), keys["source"]: c.get(checked["source"])})
    verify = result.get(shown["verify"]) or {}
    visuals = verify.get(checked["visuals"]) or {}
    for entry in visuals.get(checked["errors"]) or []:
        failures.append(
            _failure(
                codes["visual"],
                entry if isinstance(entry, str) else entry.get(checked["visual"], ""),
                "" if isinstance(entry, str) else entry.get(checked["detail"], ""),
            )
        )
    return {keys["failures"]: failures, keys["kinds"]: {codes[k]: text for k, text in texts["kinds"].items()}}


def save(project: Project, folder: str | Path | None, summary: dict) -> Path:
    names = layout.names()
    name = names["remediation"]["file"]
    targets = [project.work / name] + ([Path(folder) / name] if folder else [])
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(summary, indent=names["output"]["json_indent"], default=str) + "\n")
    return targets[-1]


def _failure(kind: str, ref: str, detail: str) -> dict:
    names = layout.names()
    keys = names["remediation"]
    space = _texts()["evidence"]["space"]
    return {keys["kind"]: kind, keys["ref"]: ref, keys["detail"]: space.join(str(detail).split())[: int(names["limits"]["error_chars"])]}
