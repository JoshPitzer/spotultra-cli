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
    logged = args.logged and args.catalog_project_scope and getattr(args, "project", None)
    if logged:
        session.begin_run(args.project, args.command, argv_used, _iso(started))
    result, outcome = None, "failed"
    try:
        result = args.handler(args)
        stopped = result.get("stopped") if isinstance(result, dict) else None
        outcome = f"stopped: {stopped}" if stopped else "ok"
        print(render(result, args))
        if stopped:
            sys.exit(1)
    except Pause as e:
        outcome = e.key
        print(json.dumps({e.key: e.content}, indent=session.exchange_names()["output"]["json_indent"], default=str) if args.json else e.text)
    except Uncertain as e:
        outcome = session.exchange_texts()["cli"]["error"].format(error=str(e)[: session.exchange_names()["limits"]["outcome_chars"]])
        print(session.exchange_texts()["cli"]["error"].format(error=e), file=sys.stderr)
        sys.exit(session.exchange_names()["exit_codes"]["uncertain"])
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
