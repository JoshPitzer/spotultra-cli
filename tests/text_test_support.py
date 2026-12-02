from pathlib import Path

ENCODING = "utf-8"


def read_utf8(path: Path) -> str:
    return Path(path).read_text(encoding=ENCODING)
