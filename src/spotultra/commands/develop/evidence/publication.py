import json
from datetime import datetime, timezone
from pathlib import Path

from .... import config, textfiles
from ....core.project import Project
from ....exchange import layout
from ...shared import state
from ...shared.session import run_log
from . import messages, rendering


def write(project: Project, gathered: dict, ship_result: dict | None = None) -> dict:
    names, texts = layout.names(), messages.texts()
    laid = names["evidence"]
    inspected, binding = gathered["inspected"], gathered["binding"]
    folder = project.evidence
    folder.mkdir(parents=True, exist_ok=True)
    verify_name = names["verify"]["file"]
    verify_file = project.work / verify_name
    verified = json.loads(textfiles.read(verify_file)) if verify_file.exists() else None
    files = {laid["inspect"]: inspected, laid["binding"]: binding, names["records"]["file"]: state.read(project)}
    if verified is not None:
        files[verify_name] = verified
    for name, data in files.items():
        textfiles.write(folder / name, json.dumps(data, indent=names["output"]["json_indent"], default=str) + "\n")
    if ship_result is not None:
        files[laid["ship"]] = save_ship(folder, ship_result)
    kept = [texts["kept"].format(file=laid["ship"])] if ship_result is None and (folder / laid["ship"]).exists() else []
    now = datetime.now(timezone.utc)
    started = run_log.current_start()
    elapsed = (now - config.parse(started)).total_seconds() if started else None
    stages = (ship_result or {}).get(names["result"]["stages"])
    runs_logged = run_log.run_log(project, config.stamp(now), elapsed, stages)
    readme = laid["readme"]
    textfiles.write(folder / readme, rendering.readme(project, inspected, binding, verified, runs_logged))
    result = names["result"]
    written = [str(folder / name) for name in sorted([*files, readme])]
    return {result["evidence"]: str(folder), result["files"]: written + kept, result["answer_files"]: gathered.get("answers") or {}}


def save_ship(folder: str | Path, ship_result: dict) -> dict:
    names = layout.names()
    textfiles.write(Path(folder) / names["evidence"]["ship"], json.dumps(ship_result, indent=names["output"]["json_indent"], default=str) + "\n")
    return ship_result
