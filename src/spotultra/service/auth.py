import json
import math
import os
import subprocess
import threading
import time
from pathlib import Path

from .. import config
from ..errors import AuthError, ConfigError

_memory: dict[tuple[str, ...], tuple[str, float]] = {}
_lock = threading.Lock()


def resource(name: str) -> str:
    return config.get("resources", name)


def _profile_path() -> Path:
    home = Path(os.environ.get("AZURE_CONFIG_DIR") or config.get("auth", "azure_home")).expanduser()
    filename = config.get("auth", "azure_profile")
    if Path(filename).name != filename or filename in (".", ".."):
        raise AuthError("auth.azure_profile must name the Azure CLI public account metadata file")
    return home / filename


def _accounts() -> list[dict]:
    path = _profile_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as error:
        raise AuthError(f"could not read Azure CLI account metadata {path}: {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("subscriptions", []), list):
        raise AuthError(f"{path}: Azure CLI account metadata must contain a subscriptions list")
    cloud = config.get("cloud", "azure_name")
    return [
        account
        for account in data.get("subscriptions", [])
        if isinstance(account, dict) and account.get("environmentName") == cloud and isinstance(account.get("tenantId"), str) and account["tenantId"].strip()
    ]


def _default_account(accounts: list[dict]) -> dict | None:
    selected = [account for account in accounts if account.get("isDefault") is True]
    identities = {(account["tenantId"].lower(), (_user(account).get("name") or "").lower()) for account in selected}
    if len(identities) > 1:
        raise AuthError("Azure CLI account metadata contains multiple default accounts for the configured cloud")
    return selected[0] if selected else None


def _user(account: dict | None) -> dict:
    value = (account or {}).get("user")
    if not isinstance(value, dict) or (value.get("name") is not None and not isinstance(value["name"], str)):
        return {}
    return value


def default_tenant() -> str | None:
    account = _default_account(_accounts())
    return account["tenantId"].strip() if account else None


def _tenant() -> str | None:
    selected = config.section("tenant")
    if "id" in selected:
        value = selected["id"]
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise AuthError("the selected catalog tenant must be a tenant ID")
        return value.strip()
    try:
        return config.get("tenant", "id")
    except ConfigError:
        return default_tenant()


def _required_tenant() -> str:
    tenant = _tenant()
    if not tenant:
        raise AuthError("no tenant is selected; set the catalog tenant before signing in or publishing")
    return tenant


def _selected_account(accounts: list[dict], tenant: str) -> dict | None:
    selected = [account for account in accounts if account["tenantId"].lower() == tenant.lower()]
    default = _default_account(accounts)
    if default:
        if default["tenantId"].lower() == tenant.lower():
            return default
        user = (_user(default).get("name") or "").lower()
        selected = [account for account in selected if (_user(account).get("name") or "").lower() == user]
    return selected[0] if selected else None


def status() -> dict:
    tenant = _tenant()
    if not tenant:
        return {"provider": "azcli", "tenant_id": None, "user": None, "signed_in": False}
    account = _selected_account(_accounts(), tenant)
    user = _user(account).get("name")
    return {
        "provider": "azcli",
        "tenant_id": tenant,
        "user": user,
        "signed_in": bool(user),
        "account_type": _user(account).get("type"),
        "cloud": config.get("cloud", "azure_name"),
    }


def _run(arguments: list[str], capture: bool = True):
    try:
        return subprocess.run([config.get("auth", "azure_cli"), *arguments], check=True, capture_output=capture, text=True)
    except FileNotFoundError:
        raise AuthError("Azure CLI is required for sign-in and was not found") from None
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or "").strip()[:800]
        raise AuthError(f"Azure CLI authentication failed{': ' + detail if detail else ''}") from None
    except OSError as error:
        raise AuthError(f"Azure CLI could not start: {error}") from None


def _json(arguments: list[str]) -> dict:
    result = _run(arguments)
    try:
        data = json.loads(result.stdout)
    except (TypeError, ValueError):
        raise AuthError("Azure CLI returned unreadable authentication output") from None
    if not isinstance(data, dict):
        raise AuthError("Azure CLI returned unexpected authentication output")
    return data


def _device_code(force: bool) -> bool:
    chosen = config.get("auth", "device_code").lower()
    if chosen not in ("true", "false"):
        raise AuthError("auth.device_code must be true or false")
    return force or chosen == "true"


def login(device_code: bool = False) -> dict:
    tenant = _required_tenant()
    reused = True
    try:
        token(resource("powerbi"))
    except AuthError:
        reused = False
        arguments = ["login", "--tenant", tenant, "--allow-no-subscriptions", "--skip-subscription-discovery", "--output", "none"]
        if _device_code(device_code):
            arguments.append("--use-device-code")
        _run(arguments, capture=False)
        _memory.clear()
        token(resource("powerbi"))
    signed = status()
    if not signed["user"]:
        account = _default_account(_accounts())
        signed["user"] = _user(account).get("name")
        signed["account_type"] = _user(account).get("type")
    return {
        **signed,
        "signed_in": True,
        "reused_cached_sign_in": reused,
        "resources": {name: _probe(name) for name in config.section("resources")},
    }


def logout() -> dict:
    signed = status()
    user = signed.get("user")
    if not user:
        return {"signed_out": False, "tenant_id": signed["tenant_id"]}
    _run(["logout", "--username", user, "--output", "none"], capture=False)
    _memory.clear()
    return {"signed_out": True, "tenant_id": signed["tenant_id"], "user": user}


def token(audience: str) -> str:
    with _lock:
        return _token(audience)


def _token(audience: str) -> str:
    tenant = _required_tenant()
    signed = status()
    identity = (tenant.lower(), config.get("cloud", "azure_name"), str(signed.get("user") or ""), audience)
    cached = _memory.get(identity)
    if cached and cached[1] > time.time() + 120:
        return cached[0]
    data = _json(["account", "get-access-token", "--resource", audience, "--tenant", tenant, "--output", "json"])
    if not isinstance(data.get("tenant"), str) or data["tenant"].lower() != tenant.lower():
        raise AuthError("Azure CLI returned a token for a different or unidentified tenant")
    access = data.get("accessToken")
    if not isinstance(access, str) or not access:
        raise AuthError("Azure CLI did not return an access token for the selected tenant")
    try:
        expires = float(data.get("expires_on", 0))
    except (TypeError, ValueError):
        expires = 0
    if not math.isfinite(expires):
        expires = 0
    _memory[identity] = (access, expires)
    return access


def _probe(name: str) -> str:
    try:
        token(resource(name))
        return "ok"
    except AuthError as error:
        return str(error)[:160]
