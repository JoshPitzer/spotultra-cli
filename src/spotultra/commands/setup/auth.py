import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ... import config
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...errors import AuthError, ConfigError, SpotUltraError
from ...service import auth
from ..shared import session


def login(device_code: bool = False) -> dict:
    return auth.login(device_code)


def status() -> dict:
    return auth.status()


def logout() -> dict:
    return auth.logout()


def tenant(value: str | None = None) -> dict:
    root = catalog_roots.resolve(None, Path.cwd(), remember=False)
    previous = catalog_roots.read(root).get("tenant_id")
    selected = session.catalog_tenant(root) if value is None else _tenant_id(value)
    if value is not None and previous != selected:
        catalog_roots.set_tenant(root, selected)
    problem = None
    with config.scope({"tenant": {"id": selected}}):
        try:
            signed = auth.status()
        except AuthError as error:
            problem = str(error)
            signed = {"provider": "azcli", "tenant_id": selected, "user": None, "signed_in": False}
    return {
        "catalog": str(root),
        "scaffold": str(root / catalog_layout.SCAFFOLD_FILE),
        "changed": previous != selected,
        "tenant_id": selected,
        "previous_tenant_id": previous,
        "auth": signed,
        "tenant_required": selected is None,
        "sign_in_required": selected is not None and not signed.get("signed_in"),
        **({"auth_problem": problem} if problem else {}),
    }


def _tenant_id(value: str) -> str:
    candidate = str(value).strip()
    parsed = urlparse(candidate)
    if parsed.scheme or parsed.netloc:
        portal = urlparse(config.get("cloud", "powerbi_portal"))
        if parsed.scheme != portal.scheme or parsed.netloc.lower() != portal.netloc.lower() or parsed.username or parsed.password:
            raise ConfigError("tenant must be a tenant ID or a URL from the configured Power BI portal")
        values = parse_qs(parsed.query).get("ctid", [])
        if len(values) != 1:
            raise ConfigError("the Power BI URL must contain exactly one ctid tenant ID")
        candidate = values[0]
    try:
        return str(uuid.UUID(candidate))
    except ValueError:
        raise ConfigError("tenant must be a valid tenant ID or a Power BI URL containing its ctid") from None


def _selects_tenant(args) -> bool:
    return args.action == "tenant" and args.tenant_id is not None


def register(command) -> None:
    c = command("auth", project=False, unscoped=_selects_tenant)
    c.arg("action", choices=["login", "status", "logout", "tenant"])
    c.arg("tenant_id", nargs="?", metavar="TENANT_ID")
    c.arg("--device-code", action="store_true")


def invoke(args):
    if args.action == "tenant":
        return tenant(args.tenant_id)
    if args.tenant_id is not None:
        raise SpotUltraError("a tenant ID is accepted with `auth tenant`; choose the tenant before signing in")
    return {"login": lambda: login(args.device_code), "status": status, "logout": logout}[args.action]()
