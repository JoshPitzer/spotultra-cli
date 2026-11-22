from .... import config
from ....errors import SpotUltraError
from . import preview_compare, report_template

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["command"]


def register(command) -> None:
    c = command("report-template", project=False, exchange=True)
    c.arg("action", nargs="?", choices=[*report_template.ACTIONS, "compare"])
    c.arg("report_template", nargs="?", metavar="report-template", key="report-template")
    c.arg("--name")
    c.arg("--from", dest="source")
    c.arg("--example", metavar="ID")
    c.arg("--screenshot", metavar="IMAGE")
    c.arg("--canvas-box", metavar="L,T,R,B")
    c.arg("--page", metavar="PAGE")
    c.arg("--slot", metavar="ROLE[:N]")
    c.arg("--default", action="store_true")
    c.arg("--value", action="append", default=[], metavar="FILE.PATH=VALUE")
    c.arg("-f", "--file")
    c.arg("--remove", metavar="NAME")
    c.arg("--logo", metavar="NAME")
    c.arg("--workspace")
    c.replace(flag=True)


def invoke(args):
    if args.action == "compare":
        if any((args.name, args.source, args.default, args.value, args.file, args.workspace, args.replace, args.remove)):
            raise SpotUltraError(_messages()["compare_options"])
        return preview_compare.run(args.report_template, args.screenshot, args.example, args.canvas_box, args.page, args.slot)
    if any((args.screenshot, args.canvas_box, args.page, args.slot)):
        raise SpotUltraError(_messages()["compare_only"])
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
        args,
    )
