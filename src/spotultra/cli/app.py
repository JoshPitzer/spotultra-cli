import json
import sys
import time
from datetime import datetime, timezone

from .. import config
from ..commands.setup import capabilities
from ..commands.shared.session import command_run, run_log, vocabulary
from ..errors import Pause, Restart, SpotUltraError, Uncertain
from . import parser, reference
from .render import render


def _handled(args):
    try:
        return args.handler(args)
    except Restart:
        return args.handler(args)


def main(argv: list[str] | None = None) -> None:
    args = parser.build().parse_args(argv)
    if not args.command:
        print(render(capabilities.run(), args))
        return
    args.reference = reference.text
    started, clock = datetime.now(timezone.utc), time.monotonic()
    argv_used = list(sys.argv[1:] if argv is None else argv)
    args.argv = argv_used
    project = getattr(args, vocabulary.dest("project"), None)
    logged = args.logged and args.catalog_project_scope and project
    if logged:
        run_log.begin_run(project, args.command, argv_used, config.stamp(started))
    names = vocabulary.exchange_names()
    outcomes = names["run_log"]["outcomes"]
    as_json = getattr(args, vocabulary.dest("json"))
    result, outcome, closed = None, outcomes["failed"], False
    try:
        result = _handled(args)
        closed = True
        stopped = result.get(names["result"]["stopped"]) if isinstance(result, dict) else None
        outcome = outcomes["stopped"].format(stopped=stopped) if stopped else outcomes["ok"]
        print(render(result, args))
        if stopped:
            sys.exit(1)
    except Pause as e:
        outcome = e.key
        print(json.dumps({e.key: e.content}, indent=names["output"]["json_indent"], default=str) if as_json else e.text)
    except Uncertain as e:
        closed = True
        outcome = vocabulary.exchange_texts()["cli"]["error"].format(error=str(e)[: names["limits"]["outcome_chars"]])
        print(vocabulary.exchange_texts()["cli"]["error"].format(error=e), file=sys.stderr)
        sys.exit(names["exit_codes"]["uncertain"])
    except SpotUltraError as e:
        closed = True
        result = getattr(e, "partial", None)
        outcome = vocabulary.exchange_texts()["cli"]["error"].format(error=str(e)[: names["limits"]["outcome_chars"]])
        if as_json and result is not None:
            print(render(result, args))
        print(vocabulary.exchange_texts()["cli"]["error"].format(error=e), file=sys.stderr)
        sys.exit(names["exit_codes"]["error"])
    finally:
        if closed:
            command_run.finish_runs()
        if logged:
            ended = datetime.now(timezone.utc)
            failure = sys.exc_info()[1]
            partial = result if result is not None else getattr(failure, "partial", None)
            run_log.record_run(project, args.command, argv_used, config.stamp(started), config.stamp(ended), time.monotonic() - clock, outcome, partial)
