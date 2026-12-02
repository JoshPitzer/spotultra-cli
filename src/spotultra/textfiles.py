from pathlib import Path

READ_ENCODING = "utf-8-sig"
WRITE_ENCODING = "utf-8"
NEWLINE = "\n"
APPEND = "a"


def read(path: Path) -> str:
    return Path(path).read_text(encoding=READ_ENCODING)


def write(path: Path, text: str) -> None:
    Path(path).write_text(text, encoding=WRITE_ENCODING, newline=NEWLINE)


def append(path: Path, text: str) -> None:
    with Path(path).open(APPEND, encoding=WRITE_ENCODING, newline=NEWLINE) as stream:
        stream.write(text)


def encode(text: str) -> bytes:
    return text.encode(WRITE_ENCODING)


def copy(source: Path, target: Path) -> None:
    Path(target).write_bytes(Path(source).read_bytes())


def console(*streams) -> None:
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding=WRITE_ENCODING, errors=stream.errors)
