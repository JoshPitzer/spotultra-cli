import hashlib
import importlib.util
import re
from functools import cache
from pathlib import Path


@cache
def _member(root, folder, adapter_id, expected_digest=None):
    if not isinstance(adapter_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", adapter_id):
        raise ValueError("Invalid release adapter ID")
    root = root / folder
    path = root / (adapter_id + ".py")
    if not path.is_file() or path.resolve().parent != root:
        raise ValueError(f"Release adapter {adapter_id!r} is unavailable on this host")
    source = path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("Installed release adapter digest differs from the planned release")
    spec = importlib.util.spec_from_file_location(f"{__package__}.{folder}.{adapter_id}", path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module, digest


def binding(binding_id, expected_digest=None):
    module, digest = _member(Path(__file__).resolve().parent, "bindings", binding_id, expected_digest)
    reads = getattr(module, "READS", None)
    if (
        getattr(module, "INTERFACE", None) != 1
        or getattr(module, "SINK", None) not in ("binary", "parquet")
        or not isinstance(reads, (set, frozenset))
        or not reads
        or not all(isinstance(read, str) and read for read in reads)
        or not isinstance(getattr(module, "SLOT", None), str)
        or not module.SLOT
    ):
        raise ValueError("Invalid managed read binding")
    for member in ("connection_path", "copy_source", "encode"):
        if not callable(getattr(module, member, None)):
            raise ValueError(f"Managed binding lacks {member}")
    return module, digest


@cache
def installed(adapter_id, expected_digest=None, expected_binding_digest=None):
    module, digest = _member(Path(__file__).resolve().parent, "drivers", adapter_id, expected_digest)
    if getattr(module, "INTERFACE", None) != 1:
        raise ValueError(f"Release adapter {adapter_id!r} must declare INTERFACE = 1")
    binding_id = getattr(module, "TRANSPORT", None)
    if not isinstance(binding_id, str):
        raise ValueError(f"Release adapter {adapter_id!r} must name an installed binding in TRANSPORT")
    transport, _ = binding(binding_id, expected_binding_digest)
    methods = getattr(module, "METHODS", None)
    if not isinstance(methods, dict) or set(methods) != {"inventory", "row_count"}:
        raise ValueError(f"Release adapter {adapter_id!r} must declare METHODS for inventory and row_count")
    for phase, method in methods.items():
        if not isinstance(method, str) or method not in transport.READS:
            choices = ", ".join(sorted(transport.READS))
            raise ValueError(f"Release adapter {adapter_id!r} METHODS[{phase!r}] must name one of the {binding_id!r} binding reads: {choices}")
    for member in ("validate", "request", "inventory", "count"):
        if not callable(getattr(module, member, None)):
            raise ValueError(f"Release adapter {adapter_id!r} lacks {member}")
    return module, digest


def identity(module, digest):
    transport, transport_digest = binding(module.TRANSPORT)
    return {
        "interface": module.INTERFACE,
        "member": f"spotultra_source_adapters/drivers/{Path(module.__file__).name}",
        "sha256": digest,
        "runtime_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "transport": module.TRANSPORT,
        "binding_member": f"spotultra_source_adapters/bindings/{Path(transport.__file__).name}",
        "binding_sha256": transport_digest,
    }


def read_request(adapter, options, kind, identity, cursor, max_bytes):
    target = adapter.request(options, kind, identity, cursor)
    transport, _ = binding(adapter.TRANSPORT)
    method = adapter.METHODS[kind]
    fields, wire = transport.encode(method, target, cursor)
    if not isinstance(wire, bytes):
        raise ValueError("Invalid managed binding request")
    if max_bytes is not None and len(wire) > max_bytes:
        raise ValueError(f"Adapter request requires {len(wire)} bytes; configured byte limit is {max_bytes}")
    if (
        not isinstance(fields, dict)
        or set(fields) & {"file", "name", "binding_phase"}
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in fields.items())
    ):
        raise ValueError("Invalid managed binding fields")
    return dict(fields, binding_phase=kind)


def registration(adapter, connector, entry, sink):
    transport, _ = binding(adapter.TRANSPORT)
    if entry.get("slot") != {"transport": transport.SLOT} or sink != transport.SINK or entry.get("path") != transport.connection_path(connector):
        raise ValueError("Connection registration disagrees with the installed read binding")
