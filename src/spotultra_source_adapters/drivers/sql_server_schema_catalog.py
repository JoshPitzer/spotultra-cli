INTERFACE = 1
TRANSPORT = "sql_server"
COUNT_KIND = "measured"
METHODS = {"inventory": "SELECT", "row_count": "SELECT"}


def validate(options):
    if options:
        raise ValueError("This SQL Server catalog adapter accepts an empty options object")


def request(options, kind, identity, cursor):
    if kind == "inventory":
        if cursor is not None and (not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 10):
            raise ValueError("Invalid schema page cursor")
        after = int(cursor or 0)
        return {"query": f"SELECT TOP (64) schema_id, name FROM sys.schemas WHERE schema_id > {after} ORDER BY schema_id"}
    name = identity.replace("'", "''")
    return {"query": f"SELECT COUNT_BIG(*) AS table_count FROM sys.tables WHERE schema_id = SCHEMA_ID(N'{name}')"}


def _rows(raw):
    import pyarrow as pa
    import pyarrow.parquet as pq

    file = pq.ParquetFile(pa.BufferReader(raw))
    if file.metadata.num_rows > 64:
        raise ValueError("Unexpected number of schema catalog observations")
    return file.read().to_pylist()


def inventory(options, raw):
    rows = _rows(raw)
    items = [{"id": row["name"], "fields": {"table_name": "sysname"}, "countable": True} for row in rows]
    return items, str(rows[-1]["schema_id"]) if len(rows) == 64 else None


def count(options, raw):
    (row,) = _rows(raw)
    return row["table_count"]
