import hashlib
import json
import socket
import subprocess
import sys
from types import SimpleNamespace

import msal
import msal_extensions
import pytest
import requests
from msal_extensions.persistence import PersistenceNotFound

from spotultra.commands import catalog as catalog_cmd
from spotultra.errors import AuthError
from spotultra.service import auth


@pytest.fixture
def offline_home(tmp_path, monkeypatch):
    home = tmp_path / "auth"
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(home))
    monkeypatch.setenv("SPOTULTRA_AUTH_PROVIDER", "msal")
    monkeypatch.setenv("SPOTULTRA_CLOUD_AUTHORITY_HOST", "https://login.identity.test")
    monkeypatch.delenv("AZUREPS_HOST_ENVIRONMENT", raising=False)

    def forbidden(*args, **kwargs):
        pytest.fail("status must not construct an authentication client, use the network or run a process")

    monkeypatch.setattr(msal, "PublicClientApplication", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(requests.Session, "request", forbidden)
    monkeypatch.setattr(subprocess, "check_output", forbidden)
    return home


def _account(username, environment="login.identity.test", authority_type="MSSTS", home_account_id="home"):
    return {
        "home_account_id": home_account_id,
        "environment": environment,
        "username": username,
        "authority_type": authority_type,
        "local_account_id": home_account_id,
        "realm": "tenant",
    }


def _cached(home, monkeypatch, usernames, accounts=None):
    home.mkdir()
    (home / "account.json").write_text(json.dumps({"username": "Selected@Example.test"}))
    path = home / "token_cache.bin"
    path.write_bytes(b"encrypted cache")
    entries = accounts if accounts is not None else [_account(name, home_account_id=f"home-{index}") for index, name in enumerate(usernames)]
    serialized = json.dumps({"Account": {str(index): account for index, account in enumerate(entries)}})

    class Persistence:
        def load(self):
            return serialized

    def persistence(location):
        assert location == str(path)
        return Persistence()

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", persistence)


def test_status_without_an_account_is_offline_and_does_not_create_auth_home(offline_home):
    assert auth.status()["user"] is None
    assert not offline_home.exists()


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_status_reads_the_selected_cached_account_without_a_client_or_writes(offline_home, monkeypatch, platform):
    _cached(offline_home, monkeypatch, ["another@example.test", "selected@example.test"])
    monkeypatch.setattr(sys, "platform", platform)
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in offline_home.iterdir()}
    result = auth.status()
    assert result["provider"] == "msal" and result["user"] == "selected@example.test"
    assert result["client_id"] and result["tenant_id"]
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in offline_home.iterdir()} == before


@pytest.mark.parametrize("present", ["account.json", "token_cache.bin"])
def test_status_does_not_create_or_load_a_missing_sign_in_component(offline_home, monkeypatch, present):
    offline_home.mkdir()
    (offline_home / present).write_text(json.dumps({"username": "selected@example.test"}))

    def forbidden(*args, **kwargs):
        pytest.fail("an incomplete sign-in must not open encrypted persistence")

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", forbidden)
    assert auth.status()["user"] is None
    assert [path.name for path in offline_home.iterdir()] == [present]


def test_a_stale_account_marker_does_not_report_another_cached_user_as_signed_in(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, ["another@example.test"])
    assert auth.status()["user"] is None


def test_missing_encrypted_cache_content_is_reported_as_signed_out(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])

    class Missing:
        def load(self):
            raise PersistenceNotFound()

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", lambda location: Missing())
    assert auth.status()["user"] is None


def test_unreadable_cached_status_is_a_normal_catalog_sign_in_problem(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])

    class Unreadable:
        def load(self):
            raise OSError("cache cannot be decrypted")

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", lambda location: Unreadable())
    with pytest.raises(AuthError, match="cached sign-in"):
        auth.status()
    state = catalog_cmd.state()
    assert state["signed_in"] is None and "cached sign-in" in state["sign_in_problem"]


@pytest.mark.parametrize("contents", ["{", '{"username": null}'])
def test_malformed_account_markers_report_a_cached_sign_in_problem(offline_home, monkeypatch, contents):
    _cached(offline_home, monkeypatch, [])
    (offline_home / "account.json").write_text(contents)
    with pytest.raises(AuthError, match="cached sign-in"):
        auth.status()


def test_malformed_encrypted_cache_reports_a_cached_sign_in_problem(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])

    class Malformed:
        def load(self):
            return "{"

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", lambda location: Malformed())
    with pytest.raises(AuthError, match="cached sign-in"):
        auth.status()


def test_azcli_status_does_not_query_the_provider_or_create_auth_home(offline_home, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_PROVIDER", "azcli")
    assert auth.status() == {"provider": "azcli"}
    assert not offline_home.exists()


def test_linux_status_loads_the_existing_secret_without_the_builder_trial_write(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])
    monkeypatch.setattr(sys, "platform", "linux")
    loaded = []

    class Agent:
        def __init__(self, schema_name, attributes):
            assert schema_name == hashlib.sha256(str(offline_home / "token_cache.bin").encode("utf-8")).hexdigest()
            assert attributes == {}

        def load(self):
            loaded.append(True)
            return json.dumps({"Account": {"selected": _account("selected@example.test")}})

    def forbidden(*args, **kwargs):
        pytest.fail("status must not run the Linux encrypted-persistence trial write")

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", forbidden)
    monkeypatch.setitem(sys.modules, "msal_extensions.libsecret", SimpleNamespace(LibSecretAgent=Agent))
    assert auth.status()["user"] == "selected@example.test"
    assert loaded == [True]


@pytest.mark.parametrize("authority_type", ["MSSTS", "ADFS"])
def test_status_accepts_only_supported_cached_account_types(offline_home, monkeypatch, authority_type):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", authority_type=authority_type)])
    assert auth.status()["user"] == "selected@example.test"


@pytest.mark.parametrize("authority_type", ["UNSUPPORTED", "CLOUDSHELL", None])
def test_status_rejects_unsupported_cached_account_types(offline_home, monkeypatch, authority_type):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", authority_type=authority_type)])
    assert auth.status()["user"] is None


def test_status_accepts_cloud_shell_accounts_only_in_cloud_shell(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", authority_type="CLOUDSHELL")])
    monkeypatch.setenv("AZUREPS_HOST_ENVIRONMENT", "cloud-shell/test")
    assert auth.status()["user"] == "selected@example.test"


def test_status_rejects_the_selected_username_from_an_unrelated_cloud(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", environment="foreign.identity.test")])
    assert auth.status()["user"] is None


@pytest.mark.parametrize("configured, cached", [("login.identity.test", "legacy.identity.test"), ("legacy.identity.test", "login.identity.test")])
def test_status_accepts_explicit_aliases_of_the_configured_authority(offline_home, monkeypatch, configured, cached):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", environment=cached)])
    monkeypatch.setenv("SPOTULTRA_CLOUD_AUTHORITY_HOST", f"https://{configured}")
    monkeypatch.setattr(auth.config, "section", lambda section: {"authority_aliases": {"login.identity.test": ["legacy.identity.test"]}})
    assert auth.status()["user"] == "selected@example.test"


def test_overriding_authority_does_not_inherit_an_unrelated_alias_group(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", environment="legacy.identity.test")])
    monkeypatch.setenv("SPOTULTRA_CLOUD_AUTHORITY_HOST", "https://foreign.identity.test")
    monkeypatch.setattr(auth.config, "section", lambda section: {"authority_aliases": {"login.identity.test": ["legacy.identity.test"]}})
    assert auth.status()["user"] is None


def test_shipped_public_authority_accepts_its_legacy_cache_alias_offline(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [], accounts=[_account("selected@example.test", environment="login.windows.net")])
    monkeypatch.delenv("SPOTULTRA_CLOUD_AUTHORITY_HOST")
    assert auth.status()["user"] == "selected@example.test"


def test_status_does_not_fall_back_to_aliases_when_the_authority_has_accounts(offline_home, monkeypatch):
    accounts = [
        _account("another@example.test"),
        _account("selected@example.test", environment="legacy.identity.test"),
    ]
    _cached(offline_home, monkeypatch, [], accounts=accounts)
    monkeypatch.setattr(auth.config, "section", lambda section: {"authority_aliases": {"login.identity.test": ["legacy.identity.test"]}})
    assert auth.status()["user"] is None


def test_status_retries_a_partial_cache_read_without_writing_or_locking(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])
    payloads = iter(["{", json.dumps({"Account": {"selected": _account("selected@example.test")}})])
    sleeps = []

    class Persistence:
        def load(self):
            return next(payloads)

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", lambda location: Persistence())
    monkeypatch.setattr(auth.time, "sleep", sleeps.append)
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in offline_home.iterdir()}
    assert auth.status()["user"] == "selected@example.test"
    assert sleeps == [0.5]
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in offline_home.iterdir()} == before


def test_status_bounds_failed_cache_read_retries(offline_home, monkeypatch):
    _cached(offline_home, monkeypatch, [])
    reads, sleeps = [], []

    class Persistence:
        def load(self):
            reads.append(True)
            return "{"

    monkeypatch.setattr(msal_extensions, "build_encrypted_persistence", lambda location: Persistence())
    monkeypatch.setattr(auth.time, "sleep", sleeps.append)
    with pytest.raises(AuthError, match="cached sign-in"):
        auth.status()
    assert len(reads) == 3 and sleeps == [0.5, 0.5]
