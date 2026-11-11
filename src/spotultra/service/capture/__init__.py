from importlib import import_module
from pathlib import Path

from ... import config
from ...errors import ServiceError
from . import document

MODULES = {"macos": "macos"}


def available(os_name: str | None) -> bool:
    return os_name in MODULES


def page(os_name: str | None, token: str, embed_url: str, report: str, page_name: str, size: tuple[int, int], out: Path) -> dict:
    if not available(os_name):
        raise ServiceError(f"page capture is not available on {os_name or 'an unrecorded operating system'}; supported: {', '.join(sorted(MODULES))}")
    if token in document.html(size):
        raise ServiceError("the capture page must not contain the access token")
    engine = import_module(f"{__name__}.{MODULES[os_name]}")
    return engine.page(
        token, embed_url, report, page_name, size, Path(out), float(config.get("capture", "settle_seconds")), float(config.get("capture", "timeout_seconds"))
    )
