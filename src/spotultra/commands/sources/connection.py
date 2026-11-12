import shlex
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from ... import config
from ...core import connection, datasource, library, naming, raw
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...core.discovery import probe as probe_model
from ...core.model import tmdl
from ...core.project import DISCOVERY_DIR, MODEL_FILE, PROBE_DIR, PROFILE_FILE, Project, resolve_source
from ...errors import ProjectError
from ...service import fabric, powerbi
from ..shared import connect, publish
from . import discover as discover_cmd

CONTENTS_FILE = "contents.json"


def run(
    action: str | None,
    connection_id: str | None,
    data_source: str | None,
    fetch=None,
    template: str | None = None,
    workspace: str | None = None,
    params: list[str] | None = None,
    replace: bool = False,
):
    root = catalog_roots.resolve(None, Path.cwd())
    if action is None:
        return listing(root)
    if not connection_id:
        raise ProjectError(f"connection {action} needs the connection id; `spotultra connection` lists stored ones, `spotultra connections` the tenant's")
    if action == "discover":
        return discover(root, connection_id, template, workspace, params or [], replace)
    if action == "probe":
        return probe(root, connection_id, workspace, replace)
    if not data_source:
        raise ProjectError("connection add needs --data-source <id|name|alias>, the data source this connection reaches; `spotultra data-source` lists them")
    home = datasource.locate(root, data_source)
    available = (fetch or fabric.connections)()
    found = [c for c in available if str(c.get("id")) == connection_id]
    if not found:
        known = ", ".join(f"{c.get('displayName') or '?'} ({str(c.get('id'))[:8]}…)" for c in available) or "none"
        raise ProjectError(f"no connection {connection_id} is visible to this sign-in; visible: {known}")
    stored = connection.store(root, found[0], home.name, config.get("tenant", "id"))
    stored["next"] = (
        f"`spotultra connection` lists stored connections; {datasource.record(home)['name']} now has this connection in {catalog_layout.MAPPING_FILE}"
    )
    return stored


def listing(root: Path) -> list[dict]:
    return [
        {**c, "templates": library.templates_for(c.get("type")), "probe": _probe_summary(root, c["connection"]), "profile": profiled(root, c["connection"])}
        for c in connection.listing(root)
    ]


def _probe_summary(root: Path, connection_id: str) -> dict | None:
    path = connection.home(root, connection_id) / connection.RECORD_FILE
    info = (raw.read_json(path).get("probe") if path.is_file() else None) or None
    return {k: info.get(k) for k in ("format", "formats", "template", "datasets")} if info else None


def profiled(root: Path, connection_id: str) -> bool:
    return (connection.home(root, connection_id) / PROFILE_FILE).is_file()


def discover(
    root: Path,
    connection_id: str,
    template: str | None,
    workspace: str | None,
    params: list[str],
    replace: bool,
    log: Callable[[str], None] | None = None,
    runner=None,
    remover=None,
    prober=None,
) -> dict:
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(f"connection {connection_id} is not stored in the catalog; `spotultra connection add <id> --data-source <name>` records it first")
    workspace = workspace or fabric.MY_WORKSPACE
    stored = raw.read_json(folder / connection.RECORD_FILE)
    record = stored.get("connection") or {}
    details = record.get("connectionDetails") or {}
    source_home = root / catalog_layout.DATA_SOURCES_DIR / str(stored.get("data_source"))
    source_name = datasource.record(source_home).get("name") if (source_home / "data-source.json").is_file() else stored.get("data_source")
    say = log or (lambda line: print(line, file=sys.stderr))
    if not template:
        info = stored.get("probe") or probe(root, connection_id, workspace, replace, say, runner=prober)["probe"]
        stored = raw.read_json(folder / connection.RECORD_FILE)
        template = info.get("template")
        if not template:
            raise ProjectError(f"no template chosen: {info.get('reason')}")
        say(f"template {template}: {info.get('reason')}")
    values = library.connection_params(template, details.get("path") or "") if not params else {}
    for item in params:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ProjectError(f"--param {item}: use NAME=VALUE")
        values[key.strip()] = value
    project = Project(
        folder, f"{source_name} {connection_id[:8]}", workspace, {"template": template, "params": values}, record.get("displayName") or connection_id
    )
    result = (runner or discover_cmd.run)(project, say, replace)
    draft = folder / MODEL_FILE
    if draft.is_file():
        (folder / DISCOVERY_DIR).mkdir(parents=True, exist_ok=True)
        shutil.move(str(draft), str(folder / DISCOVERY_DIR / "model.draft.yaml"))
    model_id = result.get("model_id")
    deleted = bool(model_id) and (remover or _remove)(workspace, model_id)
    if deleted:
        say(f"Discovery model {model_id} deleted from the workspace; its definition stays under the connection")
    definition = folder / DISCOVERY_DIR / f"{naming.item('discovery', project.dir, project.name)}.SemanticModel"
    stored["profile"] = {
        "profiled_utc": raw.now(),
        "template": template,
        "params": values,
        "workspace": workspace,
        "model_id": model_id,
        "deleted": deleted,
        "definition": str(definition) if definition.is_dir() else None,
        "tables": result.get("tables"),
    }
    raw.write_json(folder / connection.RECORD_FILE, stored)
    return {
        "connection": connection_id,
        "data_source": source_name,
        "template": template,
        "params": values,
        "workspace": workspace,
        "profile": str(folder / PROFILE_FILE),
        "tables": result.get("tables"),
        "joins": result.get("joins"),
        "deleted": deleted,
        "definition": stored["profile"]["definition"],
        "next": "`spotultra catalog` for the next step; the profile is the schema and values as this connection sees them; run this again to refresh it",
    }


def _remove(workspace: str, model_id: str) -> bool:
    powerbi.delete_model(fabric.workspace_id(workspace), model_id)
    return True


def probe(root: Path, connection_id: str, workspace: str | None, replace: bool = False, log: Callable[[str], None] | None = None, runner=None) -> dict:
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(f"connection {connection_id} is not stored in the catalog; `spotultra connection add <id> --data-source <name>` records it first")
    workspace = workspace or fabric.MY_WORKSPACE
    stored = raw.read_json(folder / connection.RECORD_FILE)
    record = stored.get("connection") or {}
    details = record.get("connectionDetails") or {}
    connection_type = details.get("type")
    template_name = next(
        (name for name, t in library.sources().items() if ((t.get("connection") or {}).get("type") or "").lower() == (connection_type or "").lower()), None
    )
    if template_name is None:
        raise ProjectError(
            f"no source template binds to connection type {connection_type!r}, so the probe has no connector call to use; "
            f"add a template under data/library/sources with `connection: {{type: {connection_type}, ...}}`"
        )
    source_home = root / catalog_layout.DATA_SOURCES_DIR / str(stored.get("data_source"))
    source_name = datasource.record(source_home).get("name") if (source_home / "data-source.json").is_file() else stored.get("data_source")
    values = library.connection_params(template_name, details.get("path") or "")
    project = Project(
        folder, f"{source_name} {connection_id[:8]}", workspace, {"template": template_name, "params": values}, record.get("displayName") or connection_id
    )
    say = log or (lambda line: print(line, file=sys.stderr))
    rows = (runner or _run_probe)(
        project, probe_model.model(naming.item("probe", project.dir, project.name), resolve_source(project)["expressions"]), replace, say
    )
    summary = probe_model.summarize(rows)
    chosen, reason = probe_model.choose_template(connection_type, summary)
    say(f"probe: {summary['entries']} entries, formats {summary['formats'] or 'none recognised'}; {reason}")
    (folder / PROBE_DIR).mkdir(parents=True, exist_ok=True)
    raw.write_json(
        folder / PROBE_DIR / CONTENTS_FILE,
        {"probed_utc": raw.now(), "workspace": workspace, "connection_type": connection_type, **summary, "template": chosen, "reason": reason, "rows": rows},
    )
    stored["probe"] = {
        "probed_utc": raw.now(),
        "workspace": workspace,
        "entries": summary["entries"],
        "formats": summary["formats"],
        "format": summary["format"],
        "datasets": len(summary["datasets"]),
        "template": chosen,
        "reason": reason,
        "contents": str(folder / PROBE_DIR / CONTENTS_FILE),
    }
    raw.write_json(folder / connection.RECORD_FILE, stored)
    return {
        "connection": connection_id,
        "data_source": source_name,
        "probe": stored["probe"],
        "datasets": [{"name": d["name"], "format": d["format"]} for d in summary["datasets"]],
        "workspace": workspace,
        "next": f"`{shlex.join(['spotultra', 'connection', 'discover', connection_id, '--workspace', workspace])}` profiles it"
        + (f" with template {chosen}" if chosen else "; pass --template, see reason"),
    }


def _run_probe(project: Project, model, replace: bool, say: Callable[[str], None]) -> list[dict]:
    workspace_id = fabric.workspace_id(project.workspace)
    folder = tmdl.write(model, project.path(PROBE_DIR))
    item = publish.deploy_folder(workspace_id, folder, project, replace)
    for bound in connect.bind(workspace_id, item["id"], project.connection):
        say(f"connection: {bound['path']} -> {bound['connection']}")
    discover_cmd.refresh(workspace_id, item["id"])
    rows = powerbi.execute_dax(workspace_id, item["id"], f"EVALUATE '{probe_model.settings()['table']}'")
    powerbi.delete_model(workspace_id, item["id"])
    say(f"probe model {item['id']} deleted; {len(rows)} entries listed")
    return rows


def register(command) -> None:
    c = command("connection", project=False)
    c.arg("action", nargs="?", choices=["add", "probe", "discover"])
    c.arg("id", nargs="?")
    c.arg("--data-source")
    c.arg("--template")
    c.arg("--workspace")
    c.arg("--param", action="append", default=[], metavar="NAME=VALUE")
    c.replace()


def invoke(args):
    return run(args.action, args.id, args.data_source, template=args.template, workspace=args.workspace, params=args.param, replace=args.replace)
