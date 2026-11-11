import argparse
import json
import sys
import time
from datetime import datetime, timezone

from . import help
from .commands import (
    capabilities,
    catalog,
    check,
    connection,
    datasource,
    dictionary,
    discover,
    edit,
    evidence,
    example,
    extract,
    manage,
    operate,
    preview_compare,
    publish,
    report_template,
    requirement,
    session,
    ship,
    verify,
    visual_catalog,
)
from .errors import SpotUltraError


def _project(args):
    return session.open_project(args.project)


def _progress(line: str) -> None:
    print(line, file=sys.stderr)


def _auth(args):
    if args.action == "tenant":
        return session.tenant(args.tenant_id)
    if args.tenant_id is not None:
        raise SpotUltraError("a tenant ID is accepted with `auth tenant`; choose the tenant before signing in")
    return {"login": lambda: session.login(args.device_code), "status": session.status, "logout": session.logout}[args.action]()


def _example(args):
    result = example.run(
        args.example,
        args.action,
        args.file,
        args.box,
        args.layer,
        args.steps,
        args.exclude,
        args.crop,
        args.raw,
        args.row,
        args.column,
        args.add,
        args.colour,
        args.surface,
        args.radius,
        args.regions,
        args.profile,
        args.elements,
        args.names,
        args.typography,
        args.design,
        args.palette,
    )
    return result if args.full else example.brief(result, args.action, args.layer)


def _report_template(args):
    if args.action == "compare":
        if any((args.name, args.source, args.default, args.value, args.file, args.workspace, args.replace, args.remove)):
            raise SpotUltraError("report-template compare accepts a template and optional --screenshot, --example, --canvas-box, --page or --slot")
        return preview_compare.run(args.report_template, args.screenshot, args.example, args.canvas_box, args.page, args.slot)
    if any((args.screenshot, args.canvas_box, args.page, args.slot)):
        raise SpotUltraError("--screenshot, --canvas-box, --page and --slot require report-template compare")
    return report_template.run(
        args.action,
        args.report_template,
        args.name,
        args.source,
        args.default,
        args.value,
        args.file,
        args.workspace,
        args.replace,
        args.remove,
        args.example,
        args.logo,
    )


COMMANDS = {
    "about": lambda a: operate.about(),
    "capabilities": lambda a: capabilities.run(a.name, a.choice),
    "guide": lambda a: operate.guide(a.project, a.section, reference()),
    "catalog": lambda a: catalog.run(a.action, a.path, a.chosen_by_user, a.force, a.json, tenant_id=a.tenant_id),
    "requirement": lambda a: requirement.run(a.action, a.id, a.file, a.text),
    "data-source": lambda a: datasource.run(a.action, a.data_source, a.name, a.kind, a.alias, a.about, a.file, a.text),
    "connection": lambda a: connection.run(a.action, a.id, a.data_source, template=a.template, workspace=a.workspace, params=a.param, replace=a.replace),
    "example": _example,
    "visual-catalog": lambda a: (
        report_template.catalog_preview(a.id, a.workspace) if a.action == "preview" and a.slot is None else visual_catalog.run(a.action, a.id, a.slot)
    ),
    "report-template": _report_template,
    "init": lambda a: operate.init(
        a.project, a.template, a.param, a.workspace, a.connection, a.name, a.force, a.model, a.model_workspace, a.workflow, a.requirement, a.report_template
    ),
    "workflow": lambda a: operate.workflow(a.project, a.name),
    "sources": lambda a: operate.source(a.name) if a.name else operate.sources(),
    "auth": _auth,
    "discover": lambda a: discover.run(_project(a), _progress, a.replace),
    "model": lambda a: publish.build_model(_project(a)) if a.action == "build" else publish.deploy_model(_project(a), not a.no_refresh, a.replace),
    "report": lambda a: publish.build_report(_project(a)) if a.action == "build" else publish.deploy_report(_project(a), a.replace),
    "deploy": lambda a: publish.deploy_all(_project(a), a.replace),
    "connections": lambda a: operate.connections(_project(a), a.model) if a.model else operate.connections(name=a.name, kind=a.type, details=a.details),
    "refresh": lambda a: operate.refresh(_project(a), a.model),
    "inspect": lambda a: manage.inspect(_project(a), a.model, a.full),
    "schedule": lambda a: manage.schedule(_project(a), a.model, a.time, a.timezone, a.days),
    "remove-model": lambda a: manage.remove_model(_project(a), a.model),
    "query": lambda a: operate.query(_project(a), a.dax, a.model),
    "verify": lambda a: verify.run(_project(a), not a.no_report, a.json),
    "check": lambda a: check.run(_project(a)),
    "edit": lambda a: edit.run(_project(a), a.file, a.op, a.json),
    "ship": lambda a: ship.run(_project(a), a.start, a.until, a.refresh, a.rebind, a.force, a.replace, _progress),
    "evidence": lambda a: evidence.run(_project(a)),
    "dictionary": lambda a: dictionary.run(_project(a)),
    "extract": lambda a: extract.run(a.source, a.workspace, a.out, a.keep, a.force, a.parallel, _progress),
    "summarize": lambda a: extract.summaries(a.out),
}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="spotultra", description=help.root().get("description"))
    root.add_argument("--json", action="store_true", help=help.option("json"))
    sub = root.add_subparsers(dest="command")

    def command(name: str, project: bool = True, model: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help.command(name).get("help"))
        p.set_defaults(catalog_project_scope=project)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=help.option("json"))
        p.add_argument("-p", "--project", default=".", help=help.option("project") if project else argparse.SUPPRESS)
        if model:
            p.add_argument("--model", help=help.option("model"))
        return p

    def arg(p: argparse.ArgumentParser, *flags: str, **kwargs) -> None:
        key = kwargs.pop("key", None) or max(flags, key=len)
        p.add_argument(*flags, help=help.argument(p.prog.split()[-1], key), **kwargs)

    def replace(p: argparse.ArgumentParser) -> None:
        p.add_argument("--replace", action="store_true", help=help.option("replace"))

    command("about", project=False)
    p = command("capabilities", project=False)
    arg(p, "name", nargs="?")
    arg(p, "choice", nargs="?")
    p = command("guide")
    arg(p, "section", nargs="?", choices=list(operate.LEAVES))
    p = command("workflow")
    arg(p, "name", nargs="?", choices=list(operate.WORKFLOWS))
    p = command("catalog", project=False)
    arg(p, "action", nargs="?", choices=["init", "status"])
    arg(p, "path", nargs="?")
    arg(p, "--chosen-by-user", metavar="LOCATION")
    arg(p, "--force", action="store_true")
    arg(p, "--tenant", dest="tenant_id", metavar="TENANT_ID")
    p = command("requirement", project=False)
    arg(p, "action", nargs="?", choices=["new", "add", "check"])
    arg(p, "id", nargs="?")
    arg(p, "--file")
    arg(p, "--text")
    p = command("data-source", project=False)
    arg(p, "action", nargs="?", choices=["new", "add", "check"])
    arg(p, "data_source", nargs="?", metavar="data-source", key="data-source")
    arg(p, "--name")
    arg(p, "--kind", choices=list(datasource.KINDS))
    arg(p, "--alias", action="append")
    arg(p, "--about")
    arg(p, "--file")
    arg(p, "--text")
    p = command("connection", project=False)
    arg(p, "action", nargs="?", choices=["add", "probe", "discover"])
    arg(p, "id", nargs="?")
    arg(p, "--data-source")
    arg(p, "--template")
    arg(p, "--workspace")
    arg(p, "--param", action="append", default=[], metavar="NAME=VALUE")
    replace(p)
    p = command("visual-catalog", project=False)
    arg(p, "action", nargs="?", choices=[*visual_catalog.ACTIONS, "preview"])
    arg(p, "--id")
    arg(p, "--slot")
    arg(p, "--workspace")
    p = command("report-template", project=False)
    arg(p, "action", nargs="?", choices=[*report_template.ACTIONS, "compare"])
    arg(p, "report_template", nargs="?", metavar="report-template", key="report-template")
    arg(p, "--name")
    arg(p, "--from", dest="source")
    arg(p, "--example", metavar="ID")
    arg(p, "--screenshot", metavar="IMAGE")
    arg(p, "--canvas-box", metavar="L,T,R,B")
    arg(p, "--page", metavar="PAGE")
    arg(p, "--slot", metavar="ROLE[:N]")
    arg(p, "--default", action="store_true")
    arg(p, "--value", action="append", default=[], metavar="FILE.PATH=VALUE")
    arg(p, "-f", "--file")
    arg(p, "--remove", metavar="NAME")
    arg(p, "--logo", metavar="NAME")
    arg(p, "--workspace")
    replace(p)
    p = command("example", project=False)
    arg(p, "example", nargs="?")
    arg(p, "action", nargs="?", choices=list(example.ACTIONS))
    arg(p, "--file")
    arg(p, "--box", metavar="L,T,R,B")
    arg(p, "--regions", metavar="JSON")
    arg(p, "--elements", metavar="JSON")
    arg(p, "--names", metavar="JSON")
    arg(p, "--typography", metavar="JSON")
    arg(p, "--design", metavar="JSON")
    arg(p, "--palette", metavar="JSON")
    layers = ("header", "navigation", "figures", "slicers", "chart-area", "controls")
    arg(p, "--layer", choices=[n for name in layers for n in (name, f"canvas-{name}")], metavar="NAME")
    arg(p, "--add", metavar="L,T,R,B")
    arg(p, "--exclude", metavar="L,T,R,B")
    arg(p, "--crop", action="store_true")
    arg(p, "--raw", action="store_true")
    arg(p, "--colour", metavar="#RRGGBB")
    arg(p, "--surface", action="append", metavar="JSON")
    arg(p, "--radius", type=int, metavar="PIXELS")
    arg(p, "--row", type=int, metavar="Y")
    arg(p, "--column", type=int, metavar="X")
    arg(p, "--profile", choices=("rows", "columns"))
    arg(p, "--steps", action="store_true")
    arg(p, "--full", action="store_true")
    p = command("init")
    p.set_defaults(project=None)
    arg(p, "--requirement", metavar="ID")
    arg(p, "--template")
    arg(p, "--model")
    arg(p, "--model-workspace")
    arg(p, "--param", action="append", default=[], metavar="NAME=VALUE")
    arg(p, "--workspace", default="My Workspace")
    arg(p, "--connection")
    arg(p, "--name")
    arg(p, "--force", action="store_true")
    arg(p, "--workflow", choices=list(operate.WORKFLOWS), default=operate.WORKFLOWS[0])
    arg(p, "--report-template", metavar="ID|NAME")
    p = command("sources", project=False)
    arg(p, "name", nargs="?")
    p = command("auth", project=False)
    arg(p, "action", choices=["login", "status", "logout", "tenant"])
    arg(p, "tenant_id", nargs="?", metavar="TENANT_ID")
    arg(p, "--device-code", action="store_true")
    p = command("discover")
    replace(p)
    p = command("model")
    arg(p, "action", choices=["build", "deploy"])
    arg(p, "--no-refresh", action="store_true")
    replace(p)
    p = command("report")
    arg(p, "action", choices=["build", "deploy"])
    replace(p)
    p = command("deploy")
    replace(p)
    p = command("connections", model=True)
    arg(p, "--name")
    arg(p, "--type")
    arg(p, "--details")
    command("refresh", model=True)
    p = command("inspect", model=True)
    arg(p, "--full", action="store_true")
    p = command("schedule", model=True)
    arg(p, "--time", default="06:30")
    arg(p, "--timezone", required=True)
    arg(
        p,
        "--days",
        nargs="+",
        default=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        choices=["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
    )
    p = command("remove-model")
    arg(p, "--model", required=True)
    p = command("query", model=True)
    arg(p, "dax")
    arg(p, "--max-rows", type=int, default=50)
    command("check")
    p = command("edit")
    arg(p, "-f", "--file")
    arg(p, "--op")
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    p.description = help.command("edit").get("description", "") + "\n" + "\n".join(f"  {k}: {v}" for k, v in edit.FORMS.items())
    p = command("ship")
    arg(p, "--from", dest="start", choices=["model", "report", "verify"], default="model")
    arg(p, "--until", choices=["model", "report", "verify"], default="verify")
    arg(p, "--refresh", action="store_true")
    arg(p, "--rebind", action="store_true")
    arg(p, "--force", action="store_true")
    replace(p)
    command("evidence")
    p = command("verify")
    arg(p, "--no-report", action="store_true")
    command("dictionary")
    p = command("extract", project=False)
    arg(p, "source")
    arg(p, "--workspace", required=True)
    arg(p, "-o", "--out", required=True)
    arg(p, "--keep", action="store_true")
    arg(p, "--force", action="store_true")
    arg(p, "--parallel", type=int, default=4)
    p = command("summarize", project=False)
    arg(p, "out")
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


def grouped(group: str) -> set[str]:
    return {name for name in help.commands() if help.group(name) == group}


TOOL_COMMANDS = grouped("tool")
CATALOG_COMMANDS = grouped("catalog")


def reference() -> str:
    texts = help.root().get("reference") or {}
    lines = [f"## {texts.get('title', '')}", "", texts.get("intro", ""), ""]
    lines += [
        f"- `spotultra {' '.join([name, *_usage(command)])}`: {help_text}"
        for name, (command, help_text) in _subcommands(parser()).items()
        if name not in TOOL_COMMANDS | CATALOG_COMMANDS
    ]
    lines += ["", texts.get("tools", "").format(names=", ".join(sorted(TOOL_COMMANDS)))]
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
    root = parser()
    args = root.parse_args(argv)
    if not args.command:
        if args.json:
            print(render({"help": root.format_help()}, args))
        else:
            root.print_help()
        return
    started, clock = datetime.now(timezone.utc), time.monotonic()
    argv_used = list(sys.argv[1:] if argv is None else argv)
    logged = args.catalog_project_scope and getattr(args, "project", None) and args.command != "guide"
    if logged:
        session.begin_run(args.project, args.command, argv_used, _iso(started))
    result, outcome = None, "failed"
    try:
        if (args.command == "auth" and args.action == "tenant" and args.tenant_id is not None) or (args.command == "example" and args.steps):
            result = COMMANDS[args.command](args)
        else:
            selected_project = args.project if args.catalog_project_scope or args.project != "." else None
            with session.catalog_context(selected_project):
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
