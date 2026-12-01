import json
import shlex

from .... import config
from ....core import library
from ....core.kit import names as kit_names
from ....core.kit import request
from ....core.kit import result as kit_result
from ....errors import NeedsUser
from ....exchange import instructions, layout, runs
from . import kit_items, messages


def shortcut(work, workspace: str, lakehouse: str, connection_id: str, target: dict) -> None:
    route, arguments = kit_names.route(), layout.tools()["arguments"]
    place = route["lakehouse"]["shortcut"]
    name = place["name"].format(connection=connection_id)
    ask = runs.Ask(
        "shortcut",
        {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: place["path"], arguments["name"]: name},
        request={layout.tools()["requests"]["shortcut"]["target"]: target},
        own=route["kinds"]["lakehouse"],
        change=instructions.change("shortcut", name=name, path=place["path"], item=lakehouse),
    )
    [made] = work.round([ask])
    made.ok()


def ask_kit(
    work,
    workspace: str,
    lakehouse: str,
    kit_run: str,
    body: dict,
    job: tuple[str, str, str],
    parameters: dict,
    file: str | None = None,
    exclusive: bool = False,
) -> tuple[dict | None, str | None]:
    route, arguments, requests = kit_names.route(), layout.tools()["arguments"], layout.tools()["requests"]
    kinds, (kind, item, own) = route["kinds"], job
    folder = route["payloads"]["request"].format(run_id=kit_run)
    file = file or request.request_file(kit_run)
    given = {route["parameter"]: request.lakehouse_path(workspace, lakehouse, file), **parameters}
    asks = [
        runs.Ask(
            "write_file",
            {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: file},
            request={requests["write_file"]["payload"]: folder},
            payload=(folder, [kit_items.part(route["payloads"]["request_file"], json.dumps(body, sort_keys=True))]),
            own=kinds["lakehouse"],
            change=instructions.change("write", path=file, item=lakehouse),
        ),
        runs.Ask(
            "job",
            {arguments["workspace"]: workspace, arguments["item"]: item, arguments["type"]: layout.item_type(kinds[kind])},
            request={requests["job"]["parameters"]: given, **({requests["job"]["exclusive"]: True} if exclusive else {})},
            own=own,
            change=instructions.change("job", item=item),
        ),
        runs.Ask(
            "read_file",
            {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: request.result_file(kit_run)},
            own=kinds["lakehouse"],
        ),
    ]
    wrote, ran, read = work.round(asks)
    wrote.ok()
    ran.ok()
    adopted = str(ran.value("job")) if ran.value("adopted") else None
    if adopted and read.failure is not None:
        return None, adopted
    return read.ok().answer(*layout.item_place("file")) or {}, adopted


def run_pass(
    work,
    step: str,
    connection_id: str,
    workspace: str,
    items: dict,
    read: str,
    run_settings: dict,
    held: dict,
    refresh: bool = False,
    joins: list[dict] | None = None,
    approved_reads: dict | None = None,
) -> dict:
    route = kit_names.route()
    kinds = route["kinds"]
    lakehouse = items[kinds["lakehouse"]]
    kit_run = request.run_id(connection_id, step)
    body = request.body(
        kit_run, workspace, lakehouse, connection_id, read, run_settings, held, step == route["size_only_pass"], refresh, joins, probe=library.probe()
    )
    if approved_reads is not None:
        body["approved_reads"] = approved_reads
    return ask_kit(work, workspace, lakehouse, kit_run, body, ("notebook", items[kinds["notebook"]], kinds["notebook"]), {})[0]


def _paused(work, workspace: str, text) -> NeedsUser:
    keys, given = layout.texts()["instruction"], work.run.given
    again = instructions.again(given.argv, given.project)
    then = [*again, instructions.option("approved")]
    shown = text(then, [*again, instructions.option("refresh")])
    content = {keys["subject"]: work.run.subject.value, keys["workspace"]: workspace, keys["then"]: then, keys["text"]: shown}
    return NeedsUser(layout.texts()["keys"]["needs_user"], content, shown)


def pause(work, plan: dict, workspace: str, source: str) -> NeedsUser:
    return _paused(work, workspace, lambda then, refresh: _stored(plan, source, then, refresh) if kit_result.stored(plan) else _planned(plan, source, then))


def source_pause(work, plan: dict, workspace: str, source: str, left: int, cap: int) -> NeedsUser:
    if kit_result.stored(plan):
        return pause(work, plan, workspace, source)
    lines, total, kinds, tops, checks, check_bytes = kit_result.source_plan(plan)
    if "protocol_plan" in plan:
        return _paused(
            work,
            workspace,
            lambda then, _: messages.texts()["kit_protocol_plan"].format(
                source=source, lines=config.listed(lines), kinds=config.listed(kinds), then=shlex.join(then), **plan["protocol_plan"]
            ),
        )
    capped = " " + kit_names.messages()["profile"]["check_capped"].format(count=left, cap=cap) if left else ""
    texts = messages.texts()
    estimate = texts["kit_source_unknown_scan"] if total is None else texts["kit_source_known_scan"].format(total=total)
    values = {"lines": config.listed(lines), "estimate": estimate, "kinds": config.listed(kinds), "tops": tops, "checks": checks, "check_bytes": check_bytes}
    return _paused(
        work,
        workspace,
        lambda then, _: messages.texts()["kit_source_plan"].format(source=source, **values, capped=capped, then=shlex.join(then)).strip() + "\n",
    )


def _planned(plan: dict, source: str, then: list[str]) -> str:
    lines, total = kit_result.plan(plan)
    return messages.texts()["kit_plan"].format(source=source, lines=config.listed(lines), total=total, then=shlex.join(then)).strip() + "\n"


def _stored(plan: dict, source: str, then: list[str], refresh: list[str]) -> str:
    texts, record = messages.texts(), kit_result.stored(plan)
    failed, tables = len(kit_result.tables(plan, "failed")), len(kit_result.tables(plan))
    state = texts["kit_stored_partial"].format(status=kit_result.status(plan), failed=failed) if kit_result.partial(plan) else texts["kit_stored_complete"]
    keys, tried = kit_names.route()["result"], kit_result.attempt(plan)
    earlier = texts["kit_stored_attempt"].format(refreshed=tried[keys["refreshed"]], status=tried[keys["status"]]) if tried else ""
    key = keys["table"]
    coverage = [
        texts["kit_stored_sample"].format(item=row[key["item"]], rows=row.get(key["rows_profiled"]), plan=row.get(key["plan_note"]) or "")
        for row in kit_result.tables(plan)
        if row.get(key["sampled"])
    ]
    skipped = kit_result.tables(plan, "skipped")
    if skipped:
        state = texts["kit_stored_gaps"].format(state=state if kit_result.partial(plan) else kit_result.status(plan), count=len(skipped))
        coverage.extend(texts["kit_stored_skipped"].format(item=row[key["item"]], reason=row.get(key["plan_note"]) or "") for row in skipped)
    shown = texts["kit_stored"].format(
        source=source,
        refreshed=record[keys["refreshed"]],
        tables=tables,
        state=state,
        attempt=earlier,
        coverage="\n" + "\n".join(coverage) if coverage else "",
        then=shlex.join(then),
        refresh=shlex.join(refresh),
    )
    return shown.strip() + "\n"
