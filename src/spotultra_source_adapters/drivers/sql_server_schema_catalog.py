INTERFACE = 1
TRANSPORT = "sql_server"
COUNT_KIND = "measured"
METHODS = {"inventory": "SELECT", "row_count": "SELECT"}


def validate(options):
    if options.keys() - {"page_size"} or ("page_size" in options and (type(options["page_size"]) is not int or options["page_size"] <= 0)):
        raise ValueError("Optional page_size must be a positive integer")


def request(options, kind, identity, cursor):
    if kind == "inventory":
        if cursor is not None and (not cursor.isascii() or not cursor.isdecimal()):
            raise ValueError("Invalid schema page cursor")
        after = int(cursor or 0)
        top = f"TOP ({options['page_size']}) " if "page_size" in options else ""
        return {"query": f"SELECT {top}schema_id, name FROM sys.schemas WHERE schema_id > {after} ORDER BY schema_id"}
    name = identity.replace("'", "''")
    return {"query": f"SELECT COUNT_BIG(*) AS table_count FROM sys.tables WHERE schema_id = SCHEMA_ID(N'{name}')"}


def _rows(raw):
    import pyarrow as pa
    import pyarrow.parquet as pq

    file = pq.ParquetFile(pa.BufferReader(raw))
    return file.read().to_pylist()


def inventory(options, raw):
    rows = _rows(raw)
    items = [{"id": row["name"], "fields": {"table_name": "sysname"}, "countable": True} for row in rows]
    return items, str(rows[-1]["schema_id"]) if rows and len(rows) == options.get("page_size") else None


def count(options, raw):
    (row,) = _rows(raw)
    return row["table_count"]
