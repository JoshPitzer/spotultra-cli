import json
from importlib.resources import files

INTERFACE = 1
SLOT = "managed_sql"
SINK = "parquet"
READS = {"SELECT"}


def sql_binding(kind: str) -> dict:
    if kind not in ("SQL", "AzureSqlDatabase"):
        raise ValueError("The managed SQL Server read requires a SQL or AzureSqlDatabase connection")
    path = files("spotultra").joinpath("data", "profiling", "shipped", "manifest.json")
    return json.loads(path.read_bytes())["connectors"][kind]


def connection_path(kind):
    return sql_binding(kind)["path"]


def copy_source(kind, method, templates):
    slot = sql_binding(kind)["slot"]
    del slot["datasetSettings"]["externalReferences"]
    return slot


def encode(method, target, cursor):
    if not isinstance(target, dict) or set(target) != {"query"} or not isinstance(target["query"], str) or not target["query"].strip():
        raise ValueError("Invalid release adapter SQL read")
    return target, target["query"].encode()
