import argparse
import json
import sys
import time
from datetime import datetime, timezone

from .errors import SpotUltraError
from .workflows import check, discover, edit, evidence, extract, manage, operate, pipeline, publish, session, ship, verify


def _project(args):
    return session.open_project(args.project)


def _progress(line: str) -> None:
    print(line, file=sys.stderr)


COMMANDS = {
    "guide": lambda a: operate.guide(a.project, a.section, reference()),
    "init": lambda a: operate.init(a.project, a.template, a.param, a.workspace, a.connection, a.name, a.force, a.model, a.model_workspace, a.workflow),
    "workflow": lambda a: operate.workflow(a.project, a.name),
    "sources": lambda a: operate.source(a.name) if a.name else operate.sources(),
    "auth": lambda a: {"login": lambda: session.login(a.device_code), "status": session.status, "logout": session.logout}[a.action](),
    "discover": lambda a: discover.run(_project(a), _progress, a.replace),
    "model": lambda a: publish.build_model(_project(a)) if a.action == "build" else publish.deploy_model(_project(a), not a.no_refresh, a.replace),
    "report": lambda a: publish.build_report(_project(a)) if a.action == "build" else publish.deploy_report(_project(a), a.replace),
    "deploy": lambda a: publish.deploy_all(_project(a), a.replace),
    "connections": lambda a: operate.connections(_project(a), a.model) if a.model else operate.connections(),
    "refresh": lambda a: operate.refresh(_project(a), a.model),
    "inspect": lambda a: manage.inspect(_project(a), a.model, a.full),
    "schedule": lambda a: manage.schedule(_project(a), a.model, a.time, a.timezone, a.days),
    "remove-model": lambda a: manage.remove_model(_project(a), a.model),
    "query": lambda a: operate.query(_project(a), a.dax, a.model),
    "verify": lambda a: verify.run(_project(a), not a.no_report, a.json),
    "check": lambda a: check.run(_project(a)),
    "edit": lambda a: edit.run(_project(a), a.file, a.op, a.json),
    "ship": lambda a: ship.run(_project(a), a.start, a.until, a.refresh, a.rebind, a.force, a.replace, a.out, _progress),
    "evidence": lambda a: evidence.run(_project(a), a.out),
    "plan": lambda a: pipeline.plan(a.project),
    "role": lambda a: pipeline.role(a.name),
    "brief": lambda a: pipeline.brief_check(_project(a)),
    "dictionary": lambda a: pipeline.dictionary(_project(a)),
    "extract": lambda a: extract.run(a.source, a.workspace, a.out, a.keep, a.force, a.parallel, _progress),
    "summarize": lambda a: extract.summaries(a.out),
}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="spotultra", description="Power BI models and reports from compact specs. Start with `spotultra guide`.")
    root.add_argument("--json", action="store_true", help="machine-readable output")
    sub = root.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str, project: bool = True, model: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
        p.add_argument("-p", "--project", default=".", help="project folder with spotultra.yaml (default: .)" if project else argparse.SUPPRESS)
        if model:
            p.add_argument("--model", help="semantic model name or id (default: model.yaml name)")
        return p

    p = command("guide", "print this guide; with a project folder, the guide for its current step; or one section by name")
    p.add_argument("section", nargs="?", choices=list(operate.LEAVES), help="print one section: model, report, review or hardening")
    p = command("workflow", "print the project's workflow and current step; with a name, switch to it (production prints the hardening steps)")
    p.add_argument("name", nargs="?", choices=list(operate.WORKFLOWS), help="prototype: deploy, refresh, stop for review; production: adds checks and schedule")
    p = command("init", "write spotultra.yaml; print table_m and same-named workspace items")
    p.add_argument("--template", help="source template (spotultra sources); omit for a report project")
    p.add_argument("--model", help="report project: name of the deployed semantic model the report binds to")
    p.add_argument("--model-workspace", help="report project: the model's workspace when it differs from --workspace")
    p.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="template parameter; repeat for each")
    p.add_argument("--workspace", required=True, help="workspace name or id")
    p.add_argument("--connection", help="connection name or id, only when several connections match")
    p.add_argument("--name", help="project name: names the Discovery model and the evidence, not the model (default: folder name)")
    p.add_argument("--force", action="store_true", help="overwrite an existing spotultra.yaml")
    p.add_argument(
        "--workflow", choices=list(operate.WORKFLOWS), default=operate.WORKFLOWS[0], help="prototype (default): stop for user review; production: checks too"
    )
    p = command("sources", "list source templates, or print one", project=False)
    p.add_argument("name", nargs="?", help="template to print (its list_m, table_m and freshness_m)")
    p = command("auth", "sign in, show status, sign out", project=False)
    p.add_argument("action", choices=["login", "status", "logout"])
    p.add_argument("--device-code", action="store_true", help="sign in with a device code instead of a browser")
    replace_help = "overwrite a same-named item this project did not deploy"
    p = command("discover", "profile the source into profile.md")
    p.add_argument("--replace", action="store_true", help=replace_help)
    p = command("model", "build TMDL, or deploy, bind and refresh")
    p.add_argument("action", choices=["build", "deploy"])
    p.add_argument("--no-refresh", action="store_true")
    p.add_argument("--replace", action="store_true", help=replace_help)
    p = command("report", "build PBIR, or deploy bound to the model")
    p.add_argument("action", choices=["build", "deploy"])
    p.add_argument("--replace", action="store_true", help=replace_help)
    p = command("deploy", "deploy model and report")
    p.add_argument("--replace", action="store_true", help=replace_help)
    command("connections", "list connections, or how a model's sources match them", model=True)
    command("refresh", "refresh the model and wait", model=True)
    p = command("inspect", "binding, data sources, refresh history, schedule", model=True)
    p.add_argument("--full", action="store_true", help="raw service payloads")
    p = command("schedule", "set the refresh schedule", model=True)
    p.add_argument("--time", default="06:30", help="local refresh time, HH:00 or HH:30 (default: 06:30)")
    p.add_argument("--timezone", required=True, help="Power BI Windows time-zone id the requirement names, e.g. 'W. Europe Standard Time'")
    p.add_argument(
        "--days",
        nargs="+",
        default=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        choices=["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
    )
    p = command("remove-model", "delete the named semantic model")
    p.add_argument("--model", required=True, help="semantic model name or id to delete")
    p = command("query", "run DAX against the model", model=True)
    p.add_argument("dax", help="DAX query, or a table expression (EVALUATE is added)")
    p.add_argument("--max-rows", type=int, default=50)
    command("check", "offline: resolve every reference in the three spec files")
    p = command("edit", "change model.yaml by operations (`edit -h` lists them); renames rewrite every reference")
    p.add_argument("-f", "--file", help="edits.yaml: a list of operations")
    p.add_argument("--op", help="one operation as inline YAML or JSON")
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    p.description = "Operations, applied in order, one mapping each, {operation: arguments}:\n" + "\n".join(f"  {k}: {v}" for k, v in edit.FORMS.items())
    p = command("ship", "check, deploy model, run checks, deploy report, verify, write evidence")
    p.add_argument("--from", dest="start", choices=["model", "report", "verify"], default="model")
    p.add_argument("--until", choices=["model", "report", "verify"], default="verify", help="model = model stage and checks")
    p.add_argument("--refresh", action="store_true", help="refresh even when the model is unchanged")
    p.add_argument("--rebind", action="store_true", help="re-bind connections even when the model is unchanged")
    p.add_argument("--force", action="store_true", help="redeploy model and report even when unchanged")
    p.add_argument("--replace", action="store_true", help=replace_help)
    p.add_argument("-o", "--out", help="evidence folder (default: .spotultra/evidence)")
    p = command("evidence", "rewrite the evidence folder")
    p.add_argument("-o", "--out", help="evidence folder (default: .spotultra/evidence)")
    p = command("verify", "evaluate measures, visuals and checks")
    p.add_argument("--no-report", action="store_true")
    command("plan", "print the role pipeline and this project's handoff files")
    p = command("role", "print a role's instruction", project=False)
    p.add_argument("name", choices=list(pipeline.ROLES), metavar="NAME", help=", ".join(pipeline.ROLES))
    p = command("brief", "`brief check` validates brief/report-brief.yaml against model.yaml")
    p.add_argument("action", choices=["check"], metavar="check", help="validate brief/report-brief.yaml (and brief/model-brief.yaml if present)")
    command("dictionary", "write dictionary.md for report authoring")
    p = command("extract", "publish .pbix files, save each report (PBIR) and semantic model (TMDL), then delete what was published", project=False)
    p.add_argument("source", help=".pbix file, or a folder searched recursively")
    p.add_argument("--workspace", required=True, help="workspace name or id to publish into")
    p.add_argument("-o", "--out", required=True, help="output folder: <out>/<name>/ per .pbix and <out>/mapping.json from each source to its conversion")
    p.add_argument("--keep", action="store_true", help="leave the published report and semantic model in the workspace")
    p.add_argument("--force", action="store_true", help="extract again even when the conversion is current, and replace folders the mapping does not list")
    p.add_argument("--parallel", type=int, default=4, help="files converted at once (default: 4)")
    p = command("summarize", "write <name>/summary.md for every conversion in an extract folder, and index.md", project=False)
    p.add_argument("out", help="the folder extract wrote (holds mapping.json)")
    return root


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, tuple[argparse.ArgumentParser, str]]:
    found = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in found._choices_actions}
    return {name: (command, helps.get(name, "")) for name, command in found.choices.items()}


def _usage(command: argparse.ArgumentParser) -> list[str]:
    words = []
    for action in command._actions:
        if action.dest in ("help", "project", "json"):
            continue
        if not action.option_strings:
            text = "{" + ",".join(action.choices) + "}" if action.choices else action.metavar or action.dest
            words.append({"?": f"[{text}]", "+": f"{text}...", "*": f"[{text}...]"}.get(action.nargs, text))
            continue
        flag = max(action.option_strings, key=len)
        if action.nargs != 0:
            choices = list(action.choices or [])
            flag += " " + ("|".join(choices) if choices and len(choices) <= 4 else (action.metavar or action.dest.upper()))
        words.append(flag if action.required else f"[{flag}]")
    return words


PIPELINE_COMMANDS = {"plan", "role", "brief", "dictionary"}
TOOL_COMMANDS = {"extract", "summarize"}


def reference() -> str:
    lines = [
        "## Command reference (generated from the CLI)",
        "",
        "Every command also takes `--json` (before or after the command name); project commands take `-p <folder>` (default `.`).",
        "",
    ]
    lines += [
        f"- `spotultra {' '.join([name, *_usage(command)])}`: {help_text}"
        for name, (command, help_text) in _subcommands(parser()).items()
        if name not in PIPELINE_COMMANDS | TOOL_COMMANDS
    ]
    lines += ["", f"Pipeline commands ({', '.join(sorted(PIPELINE_COMMANDS))}): see `spotultra plan`."]
    lines += [f"Tools ({', '.join(sorted(TOOL_COMMANDS))}): `spotultra <command> -h`."]
    return "\n".join(lines) + "\n"


def render(result, args) -> str:
    if isinstance(result, str):
        return result
    if args.json:
        return json.dumps(result, indent=1, default=str)
    if args.command == "query":
        return _tabular(result, args.max_rows)
    return "\n".join(_lines(result))


def _tabular(rows: list[dict], limit: int) -> str:
    if not rows:
        return "(no rows)"
    columns = list(rows[0])
    out = ["\t".join(operate.cell(c) for c in columns)] + ["\t".join(operate.cell(r[c]) for c in columns) for r in rows[:limit]]
    return "\n".join(out + ([f"... {len(rows) - limit} more rows"] if len(rows) > limit else []))


def _lines(value, pad: str = "", seconds: bool = False) -> list[str]:
    if isinstance(value, list):
        return [pad + "- " + (", ".join(f"{k}={v}" for k, v in x.items()) if isinstance(x, dict) else str(x)) for x in value]
    out = []
    for k, v in value.items():
        if isinstance(v, (dict, list)) and v:
            out += [f"{pad}{k}:", *_lines(v, pad + "  ", k == "stages")]
        else:
            out.append(f"{pad}{k}: {v:.1f}" if seconds and isinstance(v, float) else f"{pad}{k}: {v}")
    return out


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    started, clock = datetime.now(timezone.utc), time.monotonic()
    argv_used = list(sys.argv[1:] if argv is None else argv)
    logged = getattr(args, "project", None) and args.command != "guide"
    if logged:
        session.begin_run(args.project, args.command, argv_used, _iso(started))
    result, outcome = None, "failed"
    try:
        result = COMMANDS[args.command](args)
        stopped = result.get("stopped") if isinstance(result, dict) else None
        outcome = f"stopped: {stopped}" if stopped else "ok"
        print(render(result, args))
        if stopped:
            sys.exit(1)
    except SpotUltraError as e:
        result = getattr(e, "partial", None)
        outcome = f"error: {str(e)[:200]}"
        if args.json and result is not None:
            print(render(result, args))
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
    finally:
        if logged:
            ended = datetime.now(timezone.utc)
            failure = sys.exc_info()[1]
            partial = result if result is not None else getattr(failure, "partial", None)
            session.record_run(args.project, args.command, argv_used, _iso(started), _iso(ended), time.monotonic() - clock, outcome, partial)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
