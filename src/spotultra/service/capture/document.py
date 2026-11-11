import json
from urllib.parse import urlsplit

from ... import config
from ...errors import ServiceError

CHANNEL = "spotultra"


def html(size: tuple[int, int]) -> str:
    home = config.data_root() / "capture"
    page = (home / "page.html").read_text()
    return page.replace("{{width}}", str(int(size[0]))).replace("{{height}}", str(int(size[1]))).replace("{{library}}", (home / "powerbi.min.js").read_text())


def start(token: str, embed_url: str, report: str, page: str) -> str:
    return f"capture({json.dumps(token)},{json.dumps({'embedUrl': embed_url, 'report': report, 'page': page})})"


def embed_host(embed_url: str) -> str:
    parts = urlsplit(embed_url)
    if parts.scheme != "https" or not parts.hostname:
        raise ServiceError("the deployed report has no secure embed address")
    return parts.hostname.lower()


def frame_allowed(scheme: str, host: str, allowed_host: str) -> bool:
    if scheme.lower() == "about":
        return True
    return scheme.lower() == "https" and host.lower() == allowed_host
