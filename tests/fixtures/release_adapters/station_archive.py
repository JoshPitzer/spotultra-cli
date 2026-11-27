import csv
import io
import re

INTERFACE = 1
TRANSPORT = "http"
METHODS = {"inventory": "GET", "row_count": "POST"}
COUNT_KIND = "measured"


def validate(options):
    if (
        set(options) - {"network", "page_header"}
        or type(options.get("page_header", False)) is not bool
        or "network" not in options
        or not isinstance(options["network"], str)
        or not re.fullmatch(r"[A-Z]{2,8}", options["network"])
    ):
        raise ValueError("Invalid station network")


def request(options, kind, identity, cursor):
    body = {"network": options["network"]}
    if kind == "inventory":
        if cursor is not None and options.get("page_header"):
            return {"path": "archive/read/stations", "query": body, "headers": {"X-Page-Token": cursor}}
        if cursor is not None:
            body["resume"] = cursor
        return {"path": "archive/read/stations", "query": body}
    return {"path": "archive/read/sample-totals", "body": dict(body, station=identity)}


def inventory(options, raw):
    lines = csv.reader(io.StringIO(raw.decode("utf-8")), delimiter="\t")
    (token,) = next(lines)
    rows = [{"id": key, "fields": {"sample": native}, "countable": "totals" in permissions.split("|")} for key, native, permissions in lines]
    return rows, token or None


def count(options, raw):
    value = raw.decode("ascii").strip()
    if not re.fullmatch("[0-9]+", value):
        raise ValueError("Malformed archive count")
    return int(value)
