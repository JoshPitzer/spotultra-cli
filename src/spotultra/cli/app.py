import json
import sys
import time
from datetime import datetime, timezone

from ..commands.setup import capabilities
from ..commands.shared import session
from ..errors import Pause, SpotUltraError, Uncertain
from . import parser, reference
from .render import render


def main(argv: list[str] | None = None) -> None:
    args = parser.build().parse_args(argv)
    if not args.command:
        print(render(capabilities.run(), args))
        return
    args.reference = reference.text
    started, clock = datetime.now(timezone.utc), time.monotonic()
    argv_used = list(sys.argv[1:] if argv is None else argv)
    args.argv = argv_used
    project = getattr(args, session.dest("project"), None)
    logged = args.logged and args.catalog_project_scope and project
    if logged:
        session.begin_run(project, args.command, argv_used, _iso(started))
    names = session.exchange_names()
    outcomes = names["run_log"]["outcomes"]
    as_json = getattr(args, session.dest("json"))
    result, outcome = None, outcomes["failed"]
    try:
        result = args.handler(args)
        stopped = result.get(names["result"]["stopped"]) if isinstance(result, dict) else None
        outcome = outcomes["stopped"].format(stopped=stopped) if stopped else outcomes["ok"]
        print(render(result, args))
        if stopped:
            sys.exit(1)
    except Pause as e:
        outcome = e.key
        print(json.dumps({e.key: e.content}, indent=names["output"]["json_indent"], default=str) if as_json else e.text)
    except Uncertain as e:
        outcome = session.exchange_texts()["cli"]["error"].format(error=str(e)[: names["limits"]["outcome_chars"]])
        print(session.exchange_texts()["cli"]["error"].format(error=e), file=sys.stderr)
        sys.exit(names["exit_codes"]["uncertain"])
    except SpotUltraError as e:
        result = getattr(e, "partial", None)
        outcome = session.exchange_texts()["cli"]["error"].format(error=str(e)[: names["limits"]["outcome_chars"]])
        if as_json and result is not None:
            print(render(result, args))
        print(session.exchange_texts()["cli"]["error"].format(error=e), file=sys.stderr)
        sys.exit(names["exit_codes"]["error"])
    finally:
        if logged:
            ended = datetime.now(timezone.utc)
            failure = sys.exc_info()[1]
            partial = result if result is not None else getattr(failure, "partial", None)
            session.record_run(project, args.command, argv_used, _iso(started), _iso(ended), time.monotonic() - clock, outcome, partial)


def _iso(moment: datetime) -> str:
    times = session.exchange_names()["time_format"]
    return moment.isoformat(timespec=times["timespec"]).replace(times["utc_offset"], times["utc_suffix"])
