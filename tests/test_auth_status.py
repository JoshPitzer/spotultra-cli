import json
import socket
import subprocess
from pathlib import Path

import pytest

from spotultra import config
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.errors import AuthError
from spotultra.service import auth

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def offline_home(tmp_path, monkeypatch):
    home = tmp_path / "azure"
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(home))
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", FIRST)
    monkeypatch.setenv("SPOTULTRA_CLOUD_AZURE_NAME", "ExampleCloud")

    def forbidden(*args, **kwargs):
        pytest.fail("status must not acquire tokens, use the network or run a process")

    monkeypatch.setattr(auth, "token", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "check_output", forbidden)
    return home


def _account(tenant=FIRST, user="selected@example.test", default=True, cloud="ExampleCloud"):
    return {
        "id": "subscription",
        "tenantId": tenant,
        "isDefault": default,
        "environmentName": cloud,
        "user": {"name": user, "type": "user"},
    }


def _profile(home, accounts):
    home.mkdir(parents=True, exist_ok=True)
    path = home / config.get("auth", "azure_profile")
    path.write_text(json.dumps({"subscriptions": accounts}), encoding="utf-8-sig")
    return path


def _snapshot(home):
    return {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in home.iterdir()}


def test_status_without_metadata_is_offline_and_does_not_create_azure_home(offline_home):
    result = auth.status()
    assert result["provider"] == "azcli" and result["tenant_id"] == FIRST
    assert result["user"] is None and not result["signed_in"]
    assert not offline_home.exists()


def test_status_reads_only_public_account_metadata_without_any_writes(offline_home, monkeypatch):
    path = _profile(offline_home, [_account()])
    private = offline_home / "credentials.bin"
    private.write_bytes(b"never read")
    original = Path.read_text
    seen = []

    def read_text(target, *args, **kwargs):
        if target.parent == offline_home:
            seen.append(target)
            assert target == path
        return original(target, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    before = _snapshot(offline_home)
    result = auth.status()
    assert result["user"] == "selected@example.test" and result["signed_in"]
    assert result["account_type"] == "user" and result["cloud"] == "ExampleCloud"
    assert seen == [path]
    assert _snapshot(offline_home) == before


def test_status_accepts_bom_encoded_azure_cli_metadata(offline_home):
    path = _profile(offline_home, [_account()])
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert auth.status()["signed_in"]


def test_other_tenant_metadata_does_not_establish_a_target_sign_in(offline_home):
    _profile(offline_home, [_account(tenant=SECOND)])
    result = auth.status()
    assert result["tenant_id"] == FIRST and result["user"] is None and not result["signed_in"]


def test_target_tenant_uses_the_current_default_account_identity(offline_home):
    _profile(offline_home, [_account(SECOND, default=True), _account(FIRST, default=False)])
    assert auth.status()["user"] == "selected@example.test"


def test_target_tenant_does_not_guess_another_cached_user(offline_home):
    _profile(offline_home, [_account(SECOND, user="active@example.test"), _account(FIRST, user="another@example.test", default=False)])
    assert auth.status()["user"] is None


def test_default_account_wins_among_same_tenant_subscriptions(offline_home):
    _profile(offline_home, [_account(user="another@example.test", default=False), _account()])
    assert auth.status()["user"] == "selected@example.test"


def test_configured_cloud_does_not_mix_metadata_from_another_cloud(offline_home):
    _profile(offline_home, [_account(user="foreign@example.test", cloud="ForeignCloud"), _account()])
    assert auth.status()["user"] == "selected@example.test"


def test_default_tenant_comes_from_public_metadata_without_sign_in(offline_home):
    _profile(offline_home, [_account(tenant=SECOND)])
    assert auth.default_tenant() == SECOND


def test_default_tenant_is_unset_without_a_default_account(offline_home):
    _profile(offline_home, [_account(default=False)])
    assert auth.default_tenant() is None


def test_no_catalog_can_use_the_cached_default_tenant(offline_home, monkeypatch):
    _profile(offline_home, [_account(tenant=SECOND)])
    monkeypatch.delenv("SPOTULTRA_TENANT_ID")
    assert auth.status()["tenant_id"] == SECOND
    assert auth.status()["user"] == "selected@example.test"


def test_catalog_null_tenant_does_not_fall_back_to_cached_default(offline_home, monkeypatch):
    path = _profile(offline_home, [_account(tenant=SECOND)])
    path.write_text("not needed while no catalog tenant is selected")
    with config.scope({"tenant": {"id": None}}):
        assert auth.status() == {"provider": "azcli", "tenant_id": None, "user": None, "signed_in": False}


def test_multiple_default_identities_are_an_actionable_metadata_error(offline_home):
    _profile(offline_home, [_account(), _account(tenant=SECOND)])
    with pytest.raises(AuthError, match="multiple default accounts"):
        auth.status()


@pytest.mark.parametrize("contents", ["{", "[]", '{"subscriptions": {}}'])
def test_malformed_public_metadata_reports_a_normal_catalog_sign_in_problem(offline_home, contents):
    path = _profile(offline_home, [])
    path.write_text(contents)
    with pytest.raises(AuthError, match="metadata"):
        auth.status()
    state = catalog_cmd.state()
    assert state["signed_in"] is None and "metadata" in state["sign_in_problem"]


@pytest.mark.parametrize("user", [None, "wrong", {"name": None}, {"name": 2}])
def test_missing_or_malformed_user_metadata_is_not_a_signed_in_user(offline_home, user):
    account = _account()
    account["user"] = user
    _profile(offline_home, [account])
    assert auth.status()["user"] is None and not auth.status()["signed_in"]


def test_azure_config_directory_overrides_the_configured_home(offline_home, monkeypatch, tmp_path):
    other = tmp_path / "other"
    _profile(other, [_account(user="other@example.test")])
    _profile(offline_home, [_account()])
    monkeypatch.setenv("SPOTULTRA_AUTH_AZURE_HOME", str(other))
    assert auth.status()["user"] == "selected@example.test"


def test_local_profile_filename_cannot_escape_the_azure_directory(offline_home, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_AZURE_PROFILE", "../outside.json")
    with pytest.raises(AuthError, match="public account metadata file"):
        auth.status()
