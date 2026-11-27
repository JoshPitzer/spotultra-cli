INTERFACE = 1
TRANSPORT = "sftp_files"
METHODS = {"inventory": "READ_FILE", "row_count": "READ_FILE"}
COUNT_KIND = "declared"


def validate(options):
    if options:
        raise ValueError("Archive metadata files take no options")


def request(options, kind, identity, cursor):
    if kind == "inventory":
        return {"folder": "inventory", "leaf": (cursor or "root") + ".bin"}
    return {"folder": "counts", "leaf": identity + ".bin"}


def inventory(options, raw):
    token, keys = raw.decode().split("\0")
    return [{"id": key, "fields": {"entry": "bytes"}, "countable": key[0] != "_"} for key in keys.split("|")], token or None


def count(options, raw):
    if len(raw) != 4:
        raise ValueError("Count file must contain one unsigned 32-bit integer")
    return int.from_bytes(raw, "big")
