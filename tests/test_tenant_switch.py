import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotultra import config
from spotultra.commands.setup import auth as auth_cmd
from spotultra.commands.shared import session
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import AuthError, ConfigError, ProjectError
from spotultra.service import auth

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def isolated_azure(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(tmp_path / "azure"))
    monkeypatch.delenv("SPOTULTRA_TENANT_ID", raising=False)
    auth._memory.clear()
    yield
    auth._memory.clear()


def _scaffold(root, value=FIRST):
    path = root / catalog_layout.SCAFFOLD_FILE
    data = json.loads(path.read_text())
    data["tenant_id"] = value
    data["retained"] = {"anything": [1, 2, 3]}
    path.write_text(json.dumps(data, indent=1) + "\n")
    return path


def _bytes(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _azure_profile(monkeypatch, accounts=None):
    home = Path(auth._profile_path()).parent
    home.mkdir(parents=True, exist_ok=True)
    rows = (
        accounts
        if accounts is not None
        else [
            {
                "tenantId": FIRST,
                "isDefault": True,
                "environmentName": config.get("cloud", "azure_name"),
                "user": {"name": "selected@example.test", "type": "user"},
            }
        ]
    )
    path = home / config.get("auth", "azure_profile")
    path.write_text(json.dumps({"subscriptions": rows}))
    return path


def _token_result(tenant):
    return {"tenant": tenant, "accessToken": f"token-{tenant}", "expires_on": str(int(time.time()) + 3600)}


def test_catalog_tenant_switch_updates_only_scaffold_and_keeps_other_fields(catalog_root, monkeypatch):
    path = _scaffold(catalog_root)
    before = _bytes(catalog_root)
    source = config.data_root() / "config/settings.yaml"
    shipped = source.read_bytes()
    monkeypatch.setattr(auth, "_run", lambda *args, **kwargs: pytest.fail("changing tenant must remain offline"))
    result = auth_cmd.tenant(SECOND.upper())
    after = _bytes(catalog_root)
    assert result["tenant_id"] == SECOND and result["previous_tenant_id"] == FIRST and result["changed"]
    assert result["scaffold"] == str(path) and result["auth"]["tenant_id"] == SECOND
    assert json.loads(path.read_text())["retained"] == {"anything": [1, 2, 3]}
    assert {name for name in before if before[name] != after[name]} == {catalog_layout.SCAFFOLD_FILE}
    assert {name for name in after if name not in before} <= {".scaffold.lock"}
    assert source.read_bytes() == shipped
    assert not (Path(config.get("auth", "home")) / "settings.yaml").exists()
    assert not (Path(config.get("auth", "home")) / "preferences.yaml").exists()


def test_same_tenant_is_idempotent_and_inspection_writes_nothing(catalog_root):
    path = _scaffold(catalog_root)
    before = _bytes(catalog_root)
    timestamp = path.stat().st_mtime_ns
    assert not auth_cmd.tenant(FIRST)["changed"]
    assert auth_cmd.tenant()["tenant_id"] == FIRST
    assert _bytes(catalog_root) == before and path.stat().st_mtime_ns == timestamp


def test_tenant_change_reports_successful_setting_when_account_metadata_is_unreadable(catalog_root, monkeypatch):
    path = _scaffold(catalog_root)

    def unreadable():
        raise AuthError("Azure CLI metadata cannot be read")

    monkeypatch.setattr(auth, "status", unreadable)
    result = auth_cmd.tenant(SECOND)
    assert result["tenant_id"] == SECOND and result["changed"] and result["sign_in_required"]
    assert result["auth_problem"] == "Azure CLI metadata cannot be read"
    assert json.loads(path.read_text())["tenant_id"] == SECOND


def test_power_bi_url_stores_only_the_canonical_tenant_id(catalog_root):
    path = _scaffold(catalog_root)
    url = f"{config.get('cloud', 'powerbi_portal')}/groups/me/list?ctid={SECOND.upper()}&experience=power-bi"
    assert auth_cmd.tenant(url)["tenant_id"] == SECOND
    assert json.loads(path.read_text())["tenant_id"] == SECOND and url not in path.read_text()


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not-a-tenant",
        "https://foreign.example/path?ctid=" + SECOND,
        "https://app.powerbi.com/groups/me/list?ctid=bad",
        "https://app.powerbi.com/groups/me/list",
        "https://app.powerbi.com/groups/me/list?ctid=" + FIRST + "&ctid=" + SECOND,
    ],
)
def test_invalid_tenant_input_is_refused_before_any_catalog_mutation(catalog_root, value):
    _scaffold(catalog_root)
    before = _bytes(catalog_root)
    with pytest.raises(ConfigError, match=r"tenant|ctid"):
        auth_cmd.tenant(value)
    assert _bytes(catalog_root) == before


def test_tenant_scope_uses_catalog_and_restores_bootstrap_after_nested_switch(catalog_root, monkeypatch):
    _scaffold(catalog_root)
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "environment-bootstrap")
    with session.catalog_context():
        assert config.get("tenant", "id") == FIRST
        result = auth_cmd.tenant(SECOND)
        assert result["auth"]["tenant_id"] == SECOND
        assert config.get("tenant", "id") == FIRST
    assert config.get("tenant", "id") == "environment-bootstrap"
    with session.catalog_context():
        assert config.get("tenant", "id") == SECOND


def test_catalog_context_reads_the_explicit_project_catalog(project_dir, monkeypatch):
    root = catalog_roots.root_of(project_dir)
    _scaffold(root)
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    with session.catalog_context(project_dir):
        assert config.get("tenant", "id") == FIRST


def test_missing_catalog_allows_local_bootstrap_context_without_a_personal_tenant():
    with session.catalog_context():
        assert auth.status()["tenant_id"] is None
    with pytest.raises(ProjectError, match="catalog"):
        auth_cmd.tenant(SECOND)


def test_no_catalog_can_use_azure_clis_cached_default(monkeypatch):
    _azure_profile(monkeypatch)
    with session.catalog_context():
        assert config.get("tenant", "id") == FIRST


def test_explicit_bad_catalog_is_not_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_CATALOG", str(tmp_path / "missing"))
    with pytest.raises(ProjectError, match="not a SpotUltra catalog"):
        session.catalog_context()


def test_null_catalog_tenant_is_local_and_does_not_fall_back_to_a_cached_tenant(catalog_root, monkeypatch):
    _scaffold(catalog_root, None)
    _azure_profile(monkeypatch)
    with session.catalog_context():
        assert auth.status() == {"provider": "azcli", "tenant_id": None, "user": None, "signed_in": False}
        with pytest.raises(AuthError, match="no tenant is selected"):
            auth.token("resource")
    result = auth_cmd.tenant()
    assert result["tenant_id"] is None and result["tenant_required"] and not result["sign_in_required"]
    assert auth_cmd.tenant(SECOND)["tenant_id"] == SECOND


@pytest.mark.parametrize("tenant", ["", {}, []])
def test_malformed_catalog_tenant_is_not_ignored_and_can_be_repaired(catalog_root, tenant):
    path = _scaffold(catalog_root, tenant)
    with pytest.raises(ProjectError, match="tenant_id"):
        session.catalog_context()
    assert auth_cmd.tenant(SECOND)["tenant_id"] == SECOND
    assert json.loads(path.read_text())["tenant_id"] == SECOND


def test_generic_config_scopes_are_nested_isolated_and_restored_on_error():
    baseline = config.section("tenant")
    with config.scope({"tenant": {"id": FIRST}}):
        assert config.get("tenant", "id") == FIRST and config.section("tenant")["id"] == FIRST
        with pytest.raises(RuntimeError), config.scope({"tenant": {"id": SECOND}}):
            assert config.get("tenant", "id") == SECOND
            raise RuntimeError("leave nested scope")
        assert config.get("tenant", "id") == FIRST
    assert config.section("tenant") == baseline


@pytest.mark.parametrize("values", [None, [], {"tenant": "wrong"}])
def test_invalid_scoped_settings_are_refused(values):
    with pytest.raises(ConfigError, match="scoped settings"), config.scope(values):
        pytest.fail("invalid scope must not be entered")


def test_tokens_are_scoped_by_tenant_and_cloud_and_never_change_azure_default(monkeypatch):
    _azure_profile(
        monkeypatch,
        [
            {"tenantId": FIRST, "isDefault": True, "environmentName": config.get("cloud", "azure_name"), "user": {"name": "selected@example.test"}},
            {"tenantId": SECOND, "isDefault": False, "environmentName": config.get("cloud", "azure_name"), "user": {"name": "selected@example.test"}},
        ],
    )
    calls = []

    def execute(args, **kwargs):
        calls.append(args)
        selected = args[args.index("--tenant") + 1]
        return SimpleNamespace(stdout=json.dumps(_token_result(selected)))

    monkeypatch.setattr(auth.subprocess, "run", execute)
    for tenant in (FIRST, SECOND, FIRST):
        with config.scope({"tenant": {"id": tenant}}):
            assert auth.token("resource") == f"token-{tenant}"
    assert len(calls) == 2
    assert all(args[1:3] == ["account", "get-access-token"] for args in calls)
    assert all("--tenant" in args for args in calls)
    with config.scope({"cloud": {"azure_name": "OtherCloud"}, "tenant": {"id": FIRST}}):
        assert auth.token("resource") == f"token-{FIRST}"
    assert len(calls) == 3


@pytest.mark.parametrize("tenant", [None, SECOND])
def test_cli_token_must_identify_the_requested_tenant(monkeypatch, tenant):
    monkeypatch.setattr(auth.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(_token_result(tenant))))
    with config.scope({"tenant": {"id": FIRST}}), pytest.raises(AuthError, match="different or unidentified tenant"):
        auth.token("resource")


def test_missing_cli_and_invalid_output_are_actionable_without_leaking_output(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(auth.subprocess, "run", missing)
    with config.scope({"tenant": {"id": FIRST}}), pytest.raises(AuthError, match="was not found"):
        auth.token("resource")
    monkeypatch.setattr(auth.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout="secret-output-but-not-json"))
    with config.scope({"tenant": {"id": FIRST}}), pytest.raises(AuthError, match="unreadable authentication output") as error:
        auth.token("resource")
    assert "secret-output" not in str(error.value)


def test_cached_login_uses_only_azure_cli_tokens_without_starting_login(monkeypatch):
    _azure_profile(monkeypatch)
    calls = []

    def execute(args, **kwargs):
        calls.append(args)
        assert args[1:3] == ["account", "get-access-token"]
        return SimpleNamespace(stdout=json.dumps(_token_result(FIRST)))

    monkeypatch.setattr(auth.subprocess, "run", execute)
    with config.scope({"tenant": {"id": FIRST}}):
        result = auth.login(device_code=True)
    assert result["reused_cached_sign_in"] and result["signed_in"] and result["tenant_id"] == FIRST
    assert all(value == "ok" for value in result["resources"].values())
    assert all("login" not in args for args in calls)


@pytest.mark.parametrize("configured,forced,device", [(True, False, True), (False, True, True), (False, False, False)])
def test_login_uses_the_selected_tenant_without_subscription_requirement(monkeypatch, configured, forced, device):
    ready = False
    calls = []

    def execute(args, **kwargs):
        nonlocal ready
        calls.append((args, kwargs))
        if args[1] == "login":
            assert kwargs["capture_output"] is False
            assert args[args.index("--tenant") + 1] == FIRST
            assert "--allow-no-subscriptions" in args and "--skip-subscription-discovery" in args
            assert ("--use-device-code" in args) is device
            ready = True
            _azure_profile(monkeypatch)
            return SimpleNamespace(stdout=None)
        if not ready:
            raise subprocess.CalledProcessError(1, args, stderr="sign-in required")
        return SimpleNamespace(stdout=json.dumps(_token_result(FIRST)))

    monkeypatch.setattr(auth.subprocess, "run", execute)
    with config.scope({"auth": {"device_code": configured}, "tenant": {"id": FIRST}}):
        result = auth.login(device_code=forced)
    assert result["signed_in"] and not result["reused_cached_sign_in"]
    assert len([args for args, _ in calls if args[1] == "login"]) == 1


def test_login_requires_tenant_selection_before_starting_any_process(monkeypatch):
    monkeypatch.setattr(auth.subprocess, "run", lambda *args, **kwargs: pytest.fail("unset tenant must not start sign-in"))
    with config.scope({"tenant": {"id": None}}), pytest.raises(AuthError, match="no tenant is selected"):
        auth.login(device_code=True)


def test_explicit_logout_delegates_to_azure_cli_and_does_not_edit_metadata(monkeypatch):
    profile = _azure_profile(monkeypatch)
    before = profile.read_bytes()
    calls = []
    monkeypatch.setattr(auth.subprocess, "run", lambda args, **kwargs: calls.append(args))
    with config.scope({"tenant": {"id": FIRST}}):
        assert auth.logout()["signed_out"]
    assert calls == [[config.get("auth", "azure_cli"), "logout", "--username", "selected@example.test", "--output", "none"]]
    assert profile.read_bytes() == before


def test_source_defaults_have_no_application_registration_or_auth_provider_choice():
    assert "registration" not in config.settings()
    assert "provider" not in config.settings()["auth"]
