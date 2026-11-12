import re

from ...core.project import Project
from ...errors import ProjectError
from ...service import powerbi
from ..shared import publish, session, target

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def run(project: Project, model: str | None, time: str, timezone: str, days: list[str]) -> dict:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):(?:00|30)", time):
        raise ProjectError("refresh time must use HH:00 or HH:30 in the selected time zone")
    if not timezone.strip() or not days:
        raise ProjectError("refresh schedule needs a time zone and at least one day")
    target.refuse_model_commands(project, "schedule")
    workspace, model_id = publish.deployed(project, model)
    path = f"/groups/{workspace}/datasets/{model_id}/refreshSchedule"
    value = {"enabled": True, "days": list(dict.fromkeys(days)), "times": [time], "localTimeZoneId": timezone, "notifyOption": "NoNotification"}
    powerbi._call("PATCH", path, {"value": value}).ok("configure refresh schedule")
    actual = powerbi._call("GET", path).ok("read configured refresh schedule")
    return {"workspace_id": workspace, "model_id": model_id, "requested": value, "refresh_schedule": actual}


def register(command) -> None:
    c = command("schedule", model=True)
    c.arg("--time", default="06:30")
    c.arg("--timezone", required=True)
    c.arg("--days", nargs="+", default=DAYS[1:6], choices=DAYS)


def invoke(args):
    return run(session.open_project(args.project), args.model, args.time, args.timezone, args.days)
