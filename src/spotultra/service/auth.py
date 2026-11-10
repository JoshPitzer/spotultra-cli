import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import msal

from .. import config
from ..errors import AuthError

_memory: dict[str, tuple[str, float]] = {}
_lock = threading.Lock()


def resource(name: str) -> str:
    return config.get("resources", name)


def _home() -> Path:
    return Path(config.get("auth", "home")).expanduser()


def _provider() -> str:
    return config.get("auth", "provider")


def _app() -> msal.PublicClientApplication:
    from msal_extensions import PersistedTokenCache, build_encrypted_persistence

    home = _home()
    home.mkdir(parents=True, exist_ok=True)
    cache = PersistedTokenCache(build_encrypted_persistence(str(home / "token_cache.bin")))
    authority = f"{config.get('cloud', 'authority_host')}/{config.get('registration', 'tenant_id')}"
    return msal.PublicClientApplication(config.get("registration", "client_id"), authority=authority, token_cache=cache)


def _account(app: msal.PublicClientApplication) -> dict | None:
    marker = _home() / "account.json"
    if not marker.exists():
        return None
    user = json.loads(marker.read_text())["username"].lower()
    return next((a for a in app.get_accounts() if a["username"].lower() == user), None)


def login(device_code: bool = False) -> dict:
    app = _app()
    scopes = [f"{resource('powerbi')}/.default"]
    if device_code:
        flow = app.initiate_device_flow(scopes=scopes)
        if "user_code" not in flow:
            raise AuthError(flow.get("error_description", "device code sign-in could not start"))
        print(flow["message"], flush=True)
        result = app.acquire_token_by_device_flow(flow)
    else:
        result = app.acquire_token_interactive(scopes=scopes, prompt="select_account")
    if "access_token" not in result:
        raise AuthError(result.get("error_description", "sign-in failed"))
    user = result["id_token_claims"].get("preferred_username")
    (_home() / "account.json").write_text(json.dumps({"username": user}))
    _memory.clear()
    return {"user": user, "resources": {name: _probe(name) for name in config.section("resources")}}


def status() -> dict:
    if _provider() == "azcli":
        return {"provider": "azcli"}
    account = _cached_account()
    return {
        "provider": "msal",
        "client_id": config.get("registration", "client_id"),
        "tenant_id": config.get("registration", "tenant_id"),
        "user": account["username"] if account else None,
    }


def _cached_account() -> dict | None:
    from msal_extensions.persistence import PersistenceNotFound

    marker = _home() / "account.json"
    path = _home() / "token_cache.bin"
    if not marker.is_file() or not path.is_file():
        return None
    try:
        user = json.loads(marker.read_text())["username"].lower()
        for attempt in range(3):
            try:
                cache = msal.SerializableTokenCache()
                cache.deserialize(_cached_tokens(path))
                break
            except PersistenceNotFound:
                return None
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(0.5)
        types = [msal.TokenCache.AuthorityType.ADFS, msal.TokenCache.AuthorityType.MSSTS]
        if os.environ.get("AZUREPS_HOST_ENVIRONMENT", "").startswith("cloud-shell"):
            types.append("CLOUDSHELL")
        for environment in _cached_environments():
            accounts = {
                account.get("home_account_id"): account
                for account in cache.search(msal.TokenCache.CredentialType.ACCOUNT, query={"environment": environment})
                if account.get("authority_type") in types
            }
            if accounts:
                return next((account for account in accounts.values() if account.get("username", "").lower() == user), None)
        return None
    except PersistenceNotFound:
        return None
    except Exception as e:
        raise AuthError(f"could not read cached sign-in: {e}") from None


def _cached_environments() -> list[str]:
    host = urlparse(config.get("cloud", "authority_host")).hostname
    if not host:
        raise AuthError("cloud.authority_host has no hostname")
    for canonical, aliases in (config.section("cloud").get("authority_aliases") or {}).items():
        group = [canonical.lower(), *(alias.lower() for alias in aliases)]
        if host in group:
            return [host, *(alias for alias in group if alias != host)]
    return [host]


def _cached_tokens(path: Path) -> str | None:
    if sys.platform.startswith("linux"):
        from msal_extensions.libsecret import LibSecretAgent

        return LibSecretAgent(hashlib.sha256(str(path).encode("utf-8")).hexdigest(), {}).load()
    from msal_extensions import build_encrypted_persistence

    return build_encrypted_persistence(str(path)).load()


def logout() -> dict:
    app = _app()
    account = _account(app)
    if account:
        app.remove_account(account)
    (_home() / "account.json").unlink(missing_ok=True)
    _memory.clear()
    return {"signed_out": bool(account)}


def token(audience: str) -> str:
    with _lock:
        return _token(audience)


def _token(audience: str) -> str:
    cached = _memory.get(audience)
    if cached and cached[1] > time.time() + 120:
        return cached[0]
    if _provider() == "azcli":
        data = json.loads(subprocess.check_output(["az", "account", "get-access-token", "--resource", audience, "-o", "json"]))
        _memory[audience] = (data["accessToken"], float(data.get("expires_on", time.time() + 3000)))
        return data["accessToken"]
    app = _app()
    account = _account(app)
    if not account:
        raise AuthError("not signed in: run `spotultra auth login`")
    result = app.acquire_token_silent([f"{audience}/.default"], account=account) or {}
    if "access_token" not in result:
        detail = result.get("error_description", "")[:160]
        raise AuthError(f"no token for {audience} (sign-in or consent needed: {detail}); run `spotultra auth login`")
    _memory[audience] = (result["access_token"], time.time() + int(result.get("expires_in", 3000)))
    return result["access_token"]


def _probe(name: str) -> str:
    try:
        token(resource(name))
        return "ok"
    except AuthError as e:
        return str(e)[:160]
