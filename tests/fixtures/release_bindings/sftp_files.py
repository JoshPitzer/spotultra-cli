import re

INTERFACE = 1
SLOT = "managed_sftp_file"
SINK = "binary"
READS = {"READ_FILE"}


def connection_path(kind):
    if kind != "Sftp":
        raise ValueError("SFTP connection required")
    return None


def copy_source(kind, method, templates):
    connection_path(kind)
    return {
        "type": "BinarySource",
        "storeSettings": {"type": "SftpReadSettings", "recursive": False},
        "formatSettings": {"type": "BinaryReadSettings"},
        "datasetSettings": {
            "annotations": [],
            "type": "Binary",
            "typeProperties": {
                "location": {
                    "type": "SftpLocation",
                    "folderPath": {"value": "@item().folder", "type": "Expression"},
                    "fileName": {"value": "@item().leaf", "type": "Expression"},
                }
            },
        },
    }


def encode(method, target, cursor):
    if set(target) != {"folder", "leaf"} or target["folder"] not in {"inventory", "counts"} or not re.fullmatch(r"[A-Za-z0-9_-]+\.bin", target["leaf"]):
        raise ValueError("Expected a single archive metadata file")
    return target, (target["folder"] + "/" + target["leaf"]).encode()
