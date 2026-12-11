from spotultra import profiling_resources

INTERFACE = 1
SLOT = "managed_sql"
SINK = "parquet"
READS = {"SELECT"}
CONNECTOR_KINDS = ("SQL", "AzureSqlDatabase")


def _validate_connector(kind):
    if kind not in CONNECTOR_KINDS:
        raise ValueError("The managed SQL Server read requires a SQL or AzureSqlDatabase connection")


def connection_path(kind):
    _validate_connector(kind)
    return profiling_resources.connection_path(kind)


def copy_source(kind, method, templates):
    _validate_connector(kind)
    slot = profiling_resources.copy_template(kind)
    del slot["datasetSettings"]["externalReferences"]
    return slot


def encode(method, target, cursor):
    if not isinstance(target, dict) or set(target) != {"query"} or not isinstance(target["query"], str) or not target["query"].strip():
        raise ValueError("Invalid release adapter SQL read")
    return target, target["query"].encode()
